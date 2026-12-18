from __future__ import annotations

from temporalio.client import Client
from temporalio.worker import Worker

from domains.profile.activities import compute_segments, upsert_profile
from domains.profile.service import ProfileServiceHandler
from domains.profile.workflows import ProfileUpdateWorkflow
from infra import config


def build(client: Client) -> list[Worker]:
    return [
        Worker(
            client,
            task_queue=config.DOMAINS["profile"].task_queue,
            workflows=[ProfileUpdateWorkflow],
            activities=[upsert_profile, compute_segments],
            nexus_service_handlers=[ProfileServiceHandler()],
        )
    ]
