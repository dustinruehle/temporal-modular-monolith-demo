"""Publish one customer event, like a Kinesis record reaching the event starter.

uv run scripts/publish.py --kind order
uv run scripts/publish.py --kind abandoned_cart --customer C-1002
uv run scripts/publish.py --redeliver evt-1a2b3c4d   # the same record again
"""

import argparse
import asyncio
import json

import _path  # noqa: F401

from infra import clients
from infra.events import CUSTOMERS, make_event, publish


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--kind", default="order", choices=["order", "abandoned_cart"])
    p.add_argument("--customer", default="C-1001", choices=sorted(CUSTOMERS))
    p.add_argument("--amount", type=float)
    p.add_argument("--gpu", action="store_true", help="re-rank on the GPU pool")
    p.add_argument("--wait", type=int, default=45, help="seconds to wait for a click")
    p.add_argument("--redeliver", metavar="EVENT_ID", help="publish this event ID again")
    a = p.parse_args()
    client = await clients.connect("journeys", role="event-starter")
    event = make_event(a.kind, a.customer, a.amount, a.gpu, a.wait)
    if a.redeliver:
        event.event_id = a.redeliver
    print(json.dumps(await publish(client, event), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
