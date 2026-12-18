"""Run one domain, or all of them, in this process.

    --domain all                       one process serves every domain (monolith mode)
    --domain profile                   this process serves the profile domain only
    --domain journeys,profile,offers   one process serves a group of domains
    --domain gpu                       the separate GPU Worker pool (beat 9)

The code is the same in every mode. Only this flag changes.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import signal

from domains.activation import worker as activation
from domains.journeys import worker as journeys
from domains.offers import worker as offers
from domains.profile import worker as profile
from infra import clients, config, store


def clients_target() -> str:
    namespaces = sorted({config.DOMAINS[d].namespace for d, _ in ROLES["all"]})
    return f"{config.TEMPORAL_ADDRESS}, Namespace {', '.join(namespaces)}"


# role -> list of (domain whose Namespace it connects to, builder)
ROLES = {
    "journeys": [("journeys", journeys.build)],
    "profile": [("profile", profile.build)],
    "offers": [("offers", offers.build)],
    "activation": [("activation", activation.build)],
    "gpu": [("journeys", journeys.build_gpu)],
}
# The monolith serves the four domains. The GPU pool stays a separate process (beat 9).
ROLES["all"] = [e for r in ("journeys", "profile", "offers", "activation") for e in ROLES[r]]


def parse_roles(value: str) -> list[str]:
    """One role, or a comma-separated group of roles, for example journeys,profile,offers."""
    roles = [r.strip() for r in value.split(",") if r.strip()]
    unknown = [r for r in roles if r not in ROLES]
    if not roles or unknown:
        choices = ", ".join(sorted(ROLES))
        raise argparse.ArgumentTypeError(
            f"unknown domain {', '.join(unknown) or value!r}; choose from {choices}"
        )
    if len(roles) > 1 and "all" in roles:
        raise argparse.ArgumentTypeError("'all' already serves every domain; don't group it")
    return list(dict.fromkeys(roles))


def entries_for(role: str) -> list[tuple[str, object]]:
    """The (domain, builder) pairs a process runs for a role or a comma-separated group."""
    out: list[tuple[str, object]] = []
    for r in parse_roles(role):
        out += [e for e in ROLES[r] if e not in out]
    return out


def label_for(role: str) -> str:
    if role == "all":
        return "monolith"
    roles = parse_roles(role)
    return f"group {'+'.join(roles)}" if len(roles) > 1 else f"{role} worker"


async def run(role: str) -> None:
    label = label_for(role)
    os.environ["DEMO_WORKER_TAG"] = f"{label}, pid {os.getpid()}"
    store.init()
    conns: dict[str, object] = {}
    workers = []
    for domain, builder in entries_for(role):
        if domain not in conns:
            conns[domain] = await clients.connect(domain, role=label.replace(" ", "-"))
        workers.extend(builder(conns[domain]))

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    async with contextlib.AsyncExitStack() as stack:
        for w in workers:
            await stack.enter_async_context(w)
        queues = sorted({w.task_queue for w in workers})
        logging.info(
            "Connected to %s (%s target). %s serving %s",
            clients_target(),
            config.TARGET,
            os.environ["DEMO_WORKER_TAG"],
            ", ".join(queues),
        )
        await stop.wait()
    logging.info("stopped")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--domain",
        default="all",
        type=lambda v: ",".join(parse_roles(v)),
        help=f"one of {', '.join(sorted(ROLES))}, or a group such as journeys,profile,offers",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    asyncio.run(run(args.domain))


if __name__ == "__main__":
    main()
