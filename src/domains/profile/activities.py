"""Profile domain (Customer 360): the profile record and its segments."""

from __future__ import annotations

import asyncio
import json

from temporalio import activity

from contracts.models import CustomerEvent, ProfileUpdate
from infra import store

_WRITE_SQL = "INSERT INTO profile_writes(event_id, step, attempt, worker, at) VALUES(?,?,?,?,?)"


def _write_row(event_id: str, step: str) -> tuple:
    return (event_id, step, activity.info().attempt, store.worker_tag(), store.now())


def _log_write(event_id: str, step: str) -> None:
    store.execute(_WRITE_SQL, _write_row(event_id, step))


@activity.defn
async def upsert_profile(update: ProfileUpdate) -> dict:
    """Apply the event to the customer profile. Idempotent per event ID."""
    e = update.event
    done = store.query(
        "SELECT 1 FROM profile_writes WHERE event_id=? AND step='upsert'", (e.event_id,)
    )
    rows = store.query("SELECT * FROM profiles WHERE customer_id=?", (e.customer_id,))
    p = rows[0] if rows else {"order_count": 0, "lifetime_value": 0.0, "segments": "[]"}
    order_count, ltv = p["order_count"], p["lifetime_value"]
    if not done and e.kind == "order":
        order_count += 1
        ltv = round(ltv + e.amount, 2)
    # The profile and its write marker commit together, so a crash between them can't
    # make the retry count the order twice.
    store.execute_all(
        [
            (
                "INSERT INTO profiles(customer_id, email, order_count, lifetime_value, "
                "segments, updated_at) VALUES(?,?,?,?,?,?) ON CONFLICT(customer_id) DO UPDATE "
                "SET email=excluded.email, order_count=excluded.order_count, "
                "lifetime_value=excluded.lifetime_value, updated_at=excluded.updated_at",
                (e.customer_id, e.email, order_count, ltv, p["segments"], store.now()),
            ),
            (_WRITE_SQL, _write_row(e.event_id, "upsert")),
        ]
    )
    return {"order_count": order_count, "lifetime_value": ltv}


def segments_for(event: CustomerEvent, order_count: int, ltv: float) -> list[str]:
    seg = []
    if event.kind == "abandoned_cart":
        seg.append("cart_abandoner")
    if order_count == 1:
        seg.append("first_order")
    elif order_count > 1:
        seg.append("repeat_buyer")
    if ltv >= 200:
        seg.append("high_value")
    if event.sms_opt_in:
        seg.append("sms_opt_in")
    return seg


@activity.defn
async def compute_segments(update: ProfileUpdate, order_count: int, ltv: float) -> list[str]:
    """Recompute segments. Slow on purpose when the demo toggle is set (beat 4).

    Progress goes into heartbeat details, so a retry on another Worker resumes
    where the last attempt stopped instead of starting over.
    """
    slow = int(store.get_toggle("profile_slow_seconds") or 0)
    details = activity.info().heartbeat_details
    done = int(details[0]) if details else 0
    for second in range(done, slow):
        activity.heartbeat(second)
        await asyncio.sleep(1)
    seg = segments_for(update.event, order_count, ltv)
    store.execute(
        "UPDATE profiles SET segments=?, updated_at=? WHERE customer_id=?",
        (json.dumps(seg), store.now(), update.event.customer_id),
    )
    _log_write(update.event.event_id, "segments")
    return seg
