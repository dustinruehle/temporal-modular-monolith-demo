"""The journey for one customer event. It reads like monolith code: calls in order.

Each Nexus call runs in another domain's Namespace and Worker, with its own retries
and history. The Workflow ID is the event ID, so a redelivered event can't start a
second journey.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

from contracts.models import (
    AgentInput,
    CustomerEvent,
    JourneyResult,
    MessageChoice,
    ProfileUpdate,
    ReserveRequest,
    SendRequest,
    SettleRequest,
)

with workflow.unsafe.imports_passed_through():
    from contracts.catalog import CHANNELS, OFFERS
    from contracts.services import ActivationService, OffersService, ProfileService
    from domains.journeys.agent import choose_next_message
    from domains.journeys.gpu import rerank_offers
    from infra.config import DOMAINS, GPU_TASK_QUEUE

STEPS = [
    ("event", "journeys", "Event in from the stream"),
    ("profile", "profile", "Profile and segments"),
    ("rerank", "journeys-gpu", "Re-rank offers on the GPU pool"),
    ("agent", "journeys", "Agent picks the next message"),
    ("reserve", "offers", "Reserve an offer code"),
    ("send", "activation", "Send email or SMS"),
    ("wait", "journeys", "Wait for a click or the timer"),
    ("settle", "offers", "Redeem or release the code"),
]
NEXUS_TIMEOUT = timedelta(minutes=10)


def _unsubscribed(err: BaseException) -> bool:
    cur: BaseException | None = err
    while cur is not None:
        if isinstance(cur, ApplicationError) and cur.type == "Unsubscribed":
            return True
        cur = cur.__cause__ or getattr(cur, "cause", None)
    return False


@workflow.defn
class CustomerEventWorkflow:
    def __init__(self) -> None:
        self.steps = {
            key: {"key": key, "domain": d, "label": label, "status": "pending", "detail": ""}
            for key, d, label in STEPS
        }
        self.clicked = False
        self.outcome = ""
        self.wait_until = ""
        self.customer_id = ""

    def _mark(self, key: str, status: str, detail: str = "") -> None:
        self.steps[key]["status"] = status
        if detail:
            self.steps[key]["detail"] = detail

    @workflow.query
    def progress(self) -> dict:
        return {
            "steps": list(self.steps.values()),
            "customer_id": self.customer_id,
            "outcome": self.outcome,
            "wait_until": self.wait_until,
        }

    @workflow.signal
    def clicked_link(self) -> None:
        self.clicked = True

    @workflow.run
    async def run(self, event: CustomerEvent) -> JourneyResult:
        profile_svc = workflow.create_nexus_client(
            service=ProfileService, endpoint=DOMAINS["profile"].endpoint
        )
        offers_svc = workflow.create_nexus_client(
            service=OffersService, endpoint=DOMAINS["offers"].endpoint
        )
        activation_svc = workflow.create_nexus_client(
            service=ActivationService, endpoint=DOMAINS["activation"].endpoint
        )

        # 1. Event in.
        self.customer_id = event.customer_id
        self._mark("event", "done", f"{event.kind.replace('_', ' ')}, {event.customer_id}")

        # 2. Profile and segments (profile domain, over Nexus).
        self._mark("profile", "running")
        profile = await profile_svc.execute_operation(
            ProfileService.update_profile,
            ProfileUpdate(event=event),
            schedule_to_close_timeout=NEXUS_TIMEOUT,
        )
        self._mark(
            "profile", "done", ", ".join(x.replace("_", " ") for x in profile.segments) or "none"
        )

        # Optional: re-rank on a separate Worker pool.
        channels = [c for c in CHANNELS if c != "sms" or event.sms_opt_in]
        agent_input = AgentInput(event=event, profile=profile, offers=OFFERS, channels=channels)
        if event.rerank_on_gpu:
            self._mark("rerank", "running", "waiting for a GPU Worker")
            agent_input.offers = await workflow.execute_activity(
                rerank_offers,
                agent_input,
                task_queue=GPU_TASK_QUEUE,
                schedule_to_close_timeout=timedelta(minutes=10),
                start_to_close_timeout=timedelta(seconds=30),
            )
            self._mark("rerank", "done", "top: " + agent_input.offers[0].offer_id)
        else:
            self._mark("rerank", "skipped")

        # 3. Agent picks the next message (this domain, one Activity).
        self._mark("agent", "running")
        try:
            choice = await workflow.execute_activity(
                choose_next_message,
                agent_input,
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
        except ActivityError:
            # The guardrail is code: after three rejected answers, use a safe default.
            choice = MessageChoice(
                offer_id=agent_input.offers[0].offer_id,
                channel="email",
                subject="A little something for you",
                body="Use {code} on your next order.",
                chosen_by="fallback",
            )
        self._mark("agent", "done", f"{choice.offer_id} by {choice.channel} ({choice.chosen_by})")

        # 4. Reserve an offer code (offers domain, over Nexus).
        self._mark("reserve", "running")
        reservation = await offers_svc.execute_operation(
            OffersService.reserve_code,
            ReserveRequest(event.event_id, event.customer_id, choice.offer_id),
            schedule_to_close_timeout=NEXUS_TIMEOUT,
        )
        self._mark("reserve", "done", reservation.code)

        # 5. Send (activation domain, over Nexus). Unsubscribe undoes step 4.
        self._mark("send", "running")
        to = event.phone if choice.channel == "sms" else event.email
        try:
            sent = await activation_svc.execute_operation(
                ActivationService.send_message,
                SendRequest(
                    event_id=event.event_id,
                    customer_id=event.customer_id,
                    channel=choice.channel,
                    to=to,
                    subject=choice.subject,
                    body=choice.body.replace("{code}", reservation.code),
                    code=reservation.code,
                ),
                schedule_to_close_timeout=NEXUS_TIMEOUT,
            )
        except Exception as err:
            if not _unsubscribed(err):
                raise
            self._mark("send", "failed", "recipient unsubscribed")
            self._mark("wait", "skipped")
            await self._settle(offers_svc, event, reservation.code, "released", "unsubscribed")
            return self._finish(event, "unsubscribed", reservation.code, choice)
        ran_on = f", {sent.ran_on}" if sent.ran_on else ""
        self._mark("send", "done", f"{sent.channel}, attempt {sent.attempts}{ran_on}")

        # 6. Wait for a click, or let the durable timer run out.
        wait = timedelta(seconds=event.wait_seconds)
        self.wait_until = (workflow.now() + wait).isoformat()
        self._mark("wait", "running", f"up to {event.wait_seconds} s")
        try:
            await workflow.wait_condition(lambda: self.clicked, timeout=wait)
            self._mark("wait", "done", "clicked")
            await self._settle(offers_svc, event, reservation.code, "redeemed", "clicked")
            return self._finish(event, "redeemed", reservation.code, choice)
        except TimeoutError:
            self._mark("wait", "done", "timer fired, no click")
            await self._settle(offers_svc, event, reservation.code, "released", "expired")
            return self._finish(event, "expired", reservation.code, choice)

    async def _settle(self, offers_svc, event, code: str, outcome: str, reason: str) -> None:
        self._mark("settle", "running")
        await offers_svc.execute_operation(
            OffersService.settle_code,
            SettleRequest(event.event_id, code, outcome, reason),
            schedule_to_close_timeout=NEXUS_TIMEOUT,
        )
        label = "released (compensation)" if reason == "unsubscribed" else f"{outcome} ({reason})"
        self._mark("settle", "done", f"{code} {label}")

    def _finish(self, event, outcome: str, code: str, choice: MessageChoice) -> JourneyResult:
        self.outcome = outcome
        return JourneyResult(event.event_id, outcome, code, choice.offer_id, choice.channel)
