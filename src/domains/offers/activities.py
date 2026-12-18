"""Offers domain: reserve, redeem and release promo codes."""

from __future__ import annotations

import hashlib

from temporalio import activity
from temporalio.exceptions import ApplicationError

from contracts.catalog import offer_ids
from contracts.models import Reservation, ReserveRequest, Settlement, SettleRequest
from infra import store


@activity.defn
async def reserve_code(req: ReserveRequest) -> Reservation:
    """Reserve one code for this event. Idempotent: one event, one code."""
    if req.offer_id not in offer_ids():
        raise ApplicationError(f"unknown offer {req.offer_id}", non_retryable=True)
    existing = store.query("SELECT * FROM codes WHERE event_id=?", (req.event_id,))
    if existing:
        row = existing[0]
        return Reservation(code=row["code"], offer_id=row["offer_id"], event_id=req.event_id)
    suffix = hashlib.sha1(req.event_id.encode()).hexdigest()[:6].upper()
    code = f"{req.offer_id}-{suffix}"
    store.execute(
        "INSERT INTO codes(code, event_id, customer_id, offer_id, status, reason, worker, at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (
            code,
            req.event_id,
            req.customer_id,
            req.offer_id,
            "reserved",
            "",
            store.worker_tag(),
            store.now(),
        ),
    )
    return Reservation(code=code, offer_id=req.offer_id, event_id=req.event_id)


@activity.defn
async def settle_code(req: SettleRequest) -> Settlement:
    store.execute(
        "UPDATE codes SET status=?, reason=?, worker=?, at=? WHERE code=?",
        (req.outcome, req.reason, store.worker_tag(), store.now(), req.code),
    )
    return Settlement(code=req.code, status=req.outcome)
