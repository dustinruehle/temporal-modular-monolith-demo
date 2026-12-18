"""OffersService handler: the offers domain's side of the Nexus contract."""

from __future__ import annotations

import nexusrpc
from temporalio import nexus

from contracts.models import Reservation, ReserveRequest, Settlement, SettleRequest
from contracts.services import OffersService
from domains.offers.workflows import ReserveCodeWorkflow, SettleCodeWorkflow


@nexusrpc.handler.service_handler(service=OffersService)
class OffersServiceHandler:
    @nexus.workflow_run_operation
    async def reserve_code(
        self, ctx: nexus.WorkflowRunOperationContext, req: ReserveRequest
    ) -> nexus.WorkflowHandle[Reservation]:
        return await ctx.start_workflow(ReserveCodeWorkflow.run, req, id=f"reserve-{req.event_id}")

    @nexus.workflow_run_operation
    async def settle_code(
        self, ctx: nexus.WorkflowRunOperationContext, req: SettleRequest
    ) -> nexus.WorkflowHandle[Settlement]:
        return await ctx.start_workflow(SettleCodeWorkflow.run, req, id=f"settle-{req.event_id}")
