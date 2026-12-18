from __future__ import annotations

from temporalio.client import Client
from temporalio.worker import Worker

from domains.offers.activities import reserve_code, settle_code
from domains.offers.service import OffersServiceHandler
from domains.offers.workflows import ReserveCodeWorkflow, SettleCodeWorkflow
from infra import config


def build(client: Client) -> list[Worker]:
    return [
        Worker(
            client,
            task_queue=config.DOMAINS["offers"].task_queue,
            workflows=[ReserveCodeWorkflow, SettleCodeWorkflow],
            activities=[reserve_code, settle_code],
            nexus_service_handlers=[OffersServiceHandler()],
        )
    ]
