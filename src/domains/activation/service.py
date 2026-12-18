"""ActivationService handler: the activation domain's side of the Nexus contract."""

from __future__ import annotations

import nexusrpc
from temporalio import nexus

from contracts.models import SendRequest, SendResult
from contracts.services import ActivationService
from domains.activation.workflows import SendMessageWorkflow
from infra import config, store


def send_task_queue() -> str | None:
    """None keeps the send on this Worker's Task Queue. With beat 8 live switched on,
    the send Workflow goes to the Task Queue that Temporal Cloud serves with Lambda."""
    if config.ACTIVATION_ON_LAMBDA and store.get_toggle("activation_on_lambda"):
        return config.ACTIVATION_LAMBDA_QUEUE
    return None


@nexusrpc.handler.service_handler(service=ActivationService)
class ActivationServiceHandler:
    @nexus.workflow_run_operation
    async def send_message(
        self, ctx: nexus.WorkflowRunOperationContext, req: SendRequest
    ) -> nexus.WorkflowHandle[SendResult]:
        return await ctx.start_workflow(
            SendMessageWorkflow.run, req, id=f"send-{req.event_id}", task_queue=send_task_queue()
        )
