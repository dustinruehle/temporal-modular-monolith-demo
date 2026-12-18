"""Kinesis-triggered Lambda: one journey per record, Workflow ID = event ID.

Kinesis delivers at least once. A redelivered record finds the Workflow ID taken and
is refused while the Namespace keeps the earlier run (its retention period), so the
batch can be retried safely with no dedupe table for redeliveries inside that window.
A record that fails to parse raises and blocks the shard; see README.md.
"""

import asyncio
import base64
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from contracts.models import CustomerEvent
from infra import clients
from infra.events import publish

_client = None


async def _handle(records: list[dict]) -> dict:
    global _client
    if _client is None:
        _client = await clients.connect("journeys", role="event-starter")
    started = refused = 0
    for rec in records:
        event = CustomerEvent(**json.loads(base64.b64decode(rec["kinesis"]["data"])))
        res = await publish(_client, event)
        started += res["started"]
        refused += not res["started"]
    return {"started": started, "duplicates_refused": refused}


def lambda_handler(event, _context):
    return _loop.run_until_complete(_handle(event["Records"]))


_loop = asyncio.new_event_loop()  # reused across warm invocations, like the client
