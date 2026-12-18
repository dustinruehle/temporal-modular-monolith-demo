"""Activation domain: send email or SMS through a third-party provider.

The provider here is a local mock with two demo switches: throttle the next N
sends, and report the recipient as unsubscribed.
"""

from __future__ import annotations

import os
import uuid

from temporalio import activity
from temporalio.exceptions import ApplicationError

from contracts.models import SendRequest, SendResult
from infra import store


def _record(req: SendRequest, status: str) -> None:
    store.execute(
        "INSERT INTO messages(event_id, channel, recipient, subject, body, code, status, "
        "attempt, worker, at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            req.event_id,
            req.channel,
            req.to,
            req.subject,
            req.body,
            req.code,
            status,
            activity.info().attempt,
            store.worker_tag(),
            store.now(),
        ),
    )


@activity.defn
async def send_message(req: SendRequest) -> SendResult:
    throttle = int(store.get_toggle("provider_throttle") or 0)
    if throttle > 0:
        store.set_toggle("provider_throttle", throttle - 1)
        _record(req, "throttled (429)")
        raise ApplicationError("provider returned 429 Too Many Requests", type="Throttled")
    if store.get_toggle("provider_unsubscribe"):
        _record(req, "unsubscribed")
        raise ApplicationError(f"{req.to} is unsubscribed", type="Unsubscribed", non_retryable=True)
    _record(req, "sent")
    return SendResult(
        message_id=f"msg-{uuid.uuid4().hex[:8]}",
        channel=req.channel,
        attempts=activity.info().attempt,
        ran_on=os.environ.get("DEMO_RAN_ON", ""),
    )
