"""ProfileService handler: the profile domain's side of the Nexus contract."""

from __future__ import annotations

import nexusrpc
from temporalio import nexus

from contracts.models import ProfileResult, ProfileUpdate
from contracts.services import ProfileService
from domains.profile.workflows import ProfileUpdateWorkflow


@nexusrpc.handler.service_handler(service=ProfileService)
class ProfileServiceHandler:
    @nexus.workflow_run_operation
    async def update_profile(
        self, ctx: nexus.WorkflowRunOperationContext, update: ProfileUpdate
    ) -> nexus.WorkflowHandle[ProfileResult]:
        return await ctx.start_workflow(
            ProfileUpdateWorkflow.run, update, id=f"profile-{update.event.event_id}"
        )
