"""The event starter: what a Kinesis consumer (a Lambda function) does per record.

It starts one journey per event, with the event ID as the Workflow ID. Kinesis
delivers at least once; a redelivered record finds the Workflow ID taken and is
refused while the Namespace still keeps the earlier run (its retention period), so
there's no dedupe table to build for redeliveries inside that window.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict

from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from contracts.models import CustomerEvent
from domains.journeys.workflows import CustomerEventWorkflow
from infra import config

CUSTOMERS = {
    "C-1001": {"email": "maya@example.com", "phone": "+1-555-0101", "sms_opt_in": True},
    "C-1002": {"email": "jordan@example.com", "phone": "+1-555-0102", "sms_opt_in": False},
    "C-1003": {"email": "sam@example.com", "phone": "+1-555-0103", "sms_opt_in": True},
}


def make_event(
    kind: str = "order",
    customer_id: str = "C-1001",
    amount: float | None = None,
    rerank_on_gpu: bool = False,
    wait_seconds: int = 45,
) -> CustomerEvent:
    c = CUSTOMERS[customer_id]
    if amount is None:
        amount = 128.0 if kind == "order" else 0.0
    items = ["leggings", "tank"] if kind == "order" else ["jacket"]
    return CustomerEvent(
        event_id=f"{config.PREFIX}evt-{uuid.uuid4().hex[:8]}",
        kind=kind,
        customer_id=customer_id,
        email=c["email"],
        phone=c["phone"],
        sms_opt_in=c["sms_opt_in"],
        amount=amount,
        items=items,
        rerank_on_gpu=rerank_on_gpu,
        wait_seconds=wait_seconds,
    )


def workflow_id(event_id: str) -> str:
    return event_id


async def publish(client: Client, event: CustomerEvent) -> dict:
    """Start the journey. Returns {"started": bool, ...}."""
    try:
        await client.start_workflow(
            CustomerEventWorkflow.run,
            event,
            id=workflow_id(event.event_id),
            task_queue=config.DOMAINS["journeys"].task_queue,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
        )
        return {"started": True, "event": asdict(event)}
    except WorkflowAlreadyStartedError:
        return {"started": False, "event": asdict(event), "reason": "duplicate event refused"}
