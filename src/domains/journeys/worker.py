from __future__ import annotations

from temporalio.client import Client
from temporalio.worker import Worker

from domains.journeys.agent import choose_next_message
from domains.journeys.gpu import rerank_offers
from domains.journeys.workflows import CustomerEventWorkflow
from infra import config


def build(client: Client) -> list[Worker]:
    return [
        Worker(
            client,
            task_queue=config.DOMAINS["journeys"].task_queue,
            workflows=[CustomerEventWorkflow],
            activities=[choose_next_message],
        )
    ]


def build_gpu(client: Client) -> list[Worker]:
    """The GPU pool: same Namespace, its own Task Queue, its own Workers."""
    return [Worker(client, task_queue=config.GPU_TASK_QUEUE, activities=[rerank_offers])]
