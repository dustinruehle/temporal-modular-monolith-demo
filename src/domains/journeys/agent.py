"""The agent step: pick the next message for one customer.

It runs as one Activity, so the model's answer is recorded in Workflow history. If
the Worker crashes after the model answers, the Workflow replays from history and
the model is not called again. Code checks the output against the catalog; the
model can only choose from what the offers domain publishes.

MODEL_MODE picks the model: mock (default, no network), bedrock (Strands with
Amazon Bedrock) or anthropic (Strands with the Anthropic API).
"""

from __future__ import annotations

import json
import os
import re

from temporalio import activity
from temporalio.exceptions import ApplicationError

from contracts.models import AgentInput, MessageChoice
from infra import config, store

SYSTEM_PROMPT = (
    "You choose the next marketing message for one retail customer. "
    "Reply with one JSON object and nothing else, with keys offer_id, channel, subject "
    "and body. offer_id must be one of the listed offer IDs. channel must be one of the "
    "allowed channels. subject: at most 60 characters. body: at most 200 characters, "
    "friendly, and it must contain the literal placeholder {code}."
)


def build_prompt(inp: AgentInput) -> str:
    offers = "\n".join(f"- {o.offer_id}: {o.title}" for o in inp.offers)
    return (
        f"Event: {inp.event.kind}, amount {inp.event.amount:.2f}, items {inp.event.items}\n"
        f"Customer: {inp.profile.order_count} orders, lifetime value "
        f"{inp.profile.lifetime_value:.2f}, segments {inp.profile.segments}\n"
        f"Offers, best first:\n{offers}\n"
        f"Allowed channels: {inp.channels}"
    )


def mock_choice(inp: AgentInput) -> dict:
    seg = set(inp.profile.segments)
    if "cart_abandoner" in seg:
        offer = "FREESHIP"
    elif "high_value" in seg:
        offer = "EARLYDROP"
    elif "first_order" in seg:
        offer = "TENOFF"
    else:
        offer = "BUNDLE15"
    if offer not in {o.offer_id for o in inp.offers}:
        offer = inp.offers[0].offer_id
    channel = "sms" if "sms" in inp.channels and "cart_abandoner" in seg else "email"
    subject = {
        "FREESHIP": "Still thinking it over?",
        "EARLYDROP": "You're on the early list",
        "TENOFF": "Thanks for your first order",
        "BUNDLE15": "Good to see you again",
    }[offer]
    return {
        "offer_id": offer,
        "channel": channel,
        "subject": subject,
        "body": "Here's a little something for next time. Use {code} at checkout.",
    }


def _model():
    mode = current_mode()
    if mode == "bedrock":
        from botocore.config import Config as BotocoreConfig
        from strands.models.bedrock import BedrockModel

        kwargs: dict = {
            # Temporal owns retries, so the provider client doesn't retry on its own.
            "boto_client_config": BotocoreConfig(retries={"max_attempts": 0}),
            "region_name": os.environ.get("AWS_REGION", "us-east-1"),
        }
        if os.environ.get("BEDROCK_MODEL_ID"):
            kwargs["model_id"] = os.environ["BEDROCK_MODEL_ID"]
        return BedrockModel(**kwargs)
    if mode == "anthropic":
        from strands.models.anthropic import AnthropicModel

        return AnthropicModel(
            client_args={"api_key": os.environ["ANTHROPIC_API_KEY"], "max_retries": 0},
            model_id=os.environ.get("ANTHROPIC_MODEL_ID", "claude-haiku-5-5"),
            max_tokens=400,
        )
    raise ValueError(f"unknown MODEL_MODE {mode}")


async def model_choice(inp: AgentInput) -> dict:
    from strands import Agent

    agent = Agent(model=_model(), system_prompt=SYSTEM_PROMPT, callback_handler=None)
    result = await agent.invoke_async(build_prompt(inp))
    text = str(result)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError(f"no JSON in model output: {text[:120]}")
    return json.loads(match.group(0))


def check(raw: dict, inp: AgentInput) -> list[str]:
    """Code, not the model, decides what is allowed."""
    problems = []
    if raw.get("offer_id") not in {o.offer_id for o in inp.offers}:
        problems.append(f"offer {raw.get('offer_id')!r} is not in the catalog")
    if raw.get("channel") not in inp.channels:
        problems.append(f"channel {raw.get('channel')!r} is not allowed")
    if not raw.get("subject") or len(raw["subject"]) > 60:
        problems.append("subject missing or over 60 characters")
    if "{code}" not in str(raw.get("body", "")) or len(raw["body"]) > 200:
        problems.append("body missing the {code} placeholder or over 200 characters")
    return problems


def current_mode() -> str:
    """The dashboard can switch the model live (store toggle); env is the default."""
    return (store.get_toggle("model_mode") or config.model_mode()).lower()


@activity.defn
async def choose_next_message(inp: AgentInput) -> MessageChoice:
    mode = current_mode()
    try:
        raw = mock_choice(inp) if mode == "mock" else await model_choice(inp)
    except (ValueError, json.JSONDecodeError) as err:
        raw, problems = {}, [str(err)]
    else:
        problems = check(raw, inp)
    store.execute(
        "INSERT INTO agent_calls(event_id, mode, offer_id, channel, accepted, worker, at) "
        "VALUES(?,?,?,?,?,?,?)",
        (
            inp.event.event_id,
            mode,
            raw.get("offer_id"),
            raw.get("channel"),
            0 if problems else 1,
            store.worker_tag(),
            store.now(),
        ),
    )
    if problems:
        # Retryable: the next attempt asks the model again.
        raise ApplicationError("model output rejected: " + "; ".join(problems))
    return MessageChoice(
        offer_id=raw["offer_id"],
        channel=raw["channel"],
        subject=raw["subject"],
        body=raw["body"],
        chosen_by=mode,
    )
