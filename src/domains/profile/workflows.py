from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from contracts.models import ProfileResult, ProfileUpdate

with workflow.unsafe.imports_passed_through():
    from domains.profile.activities import compute_segments, upsert_profile


@workflow.defn
class ProfileUpdateWorkflow:
    @workflow.run
    async def run(self, update: ProfileUpdate) -> ProfileResult:
        opts = dict(
            start_to_close_timeout=timedelta(seconds=120),
            heartbeat_timeout=timedelta(seconds=3),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1)),
        )
        totals = await workflow.execute_activity(upsert_profile, update, **opts)
        segments = await workflow.execute_activity(
            compute_segments,
            args=[update, totals["order_count"], totals["lifetime_value"]],
            **opts,
        )
        return ProfileResult(
            customer_id=update.event.customer_id,
            order_count=totals["order_count"],
            lifetime_value=totals["lifetime_value"],
            segments=segments,
        )
