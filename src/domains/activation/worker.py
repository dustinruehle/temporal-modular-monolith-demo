from __future__ import annotations

from temporalio.client import Client
from temporalio.worker import Worker

from domains.activation.activities import send_message
from domains.activation.service import ActivationServiceHandler
from domains.activation.workflows import SendMessageWorkflow
from infra import config


def worker_options() -> dict:
    """Everything the long-lived activation Worker registers."""
    return dict(
        task_queue=config.DOMAINS["activation"].task_queue,
        workflows=[SendMessageWorkflow],
        activities=[send_message],
        nexus_service_handlers=[ActivationServiceHandler()],
        # Server-side cap for this Task Queue, shared by every activation Worker.
        max_task_queue_activities_per_second=config.ACTIVATION_RATE_PER_SECOND,
    )


def lambda_worker_options() -> dict:
    """What the Lambda function registers: the same send Workflow and Activity, on the
    Lambda Task Queue. The Nexus handler stays with the long-lived Worker."""
    return dict(
        task_queue=config.ACTIVATION_LAMBDA_QUEUE,
        workflows=[SendMessageWorkflow],
        activities=[send_message],
    )


def build(client: Client) -> list[Worker]:
    return [Worker(client, **worker_options())]
