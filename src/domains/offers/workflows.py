from __future__ import annotations

from datetime import timedelta

from temporalio import workflow

from contracts.models import Reservation, ReserveRequest, Settlement, SettleRequest

with workflow.unsafe.imports_passed_through():
    from domains.offers.activities import reserve_code, settle_code


@workflow.defn
class ReserveCodeWorkflow:
    @workflow.run
    async def run(self, req: ReserveRequest) -> Reservation:
        return await workflow.execute_activity(
            reserve_code, req, start_to_close_timeout=timedelta(seconds=30)
        )


@workflow.defn
class SettleCodeWorkflow:
    @workflow.run
    async def run(self, req: SettleRequest) -> Settlement:
        return await workflow.execute_activity(
            settle_code, req, start_to_close_timeout=timedelta(seconds=30)
        )
