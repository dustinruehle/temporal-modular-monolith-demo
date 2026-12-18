from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

from contracts.models import SendRequest, SendResult

with workflow.unsafe.imports_passed_through():
    from domains.activation.activities import send_message


@workflow.defn
class SendMessageWorkflow:
    @workflow.run
    async def run(self, req: SendRequest) -> SendResult:
        try:
            return await workflow.execute_activity(
                send_message,
                req,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1),
                    backoff_coefficient=2.0,
                    maximum_interval=timedelta(seconds=8),
                    non_retryable_error_types=["Unsubscribed"],
                ),
            )
        except ActivityError as err:
            cause = err.cause
            if isinstance(cause, ApplicationError) and cause.type == "Unsubscribed":
                # Surface a typed, non-retryable failure to the caller's Workflow.
                raise ApplicationError(
                    cause.message, type="Unsubscribed", non_retryable=True
                ) from err
            raise
