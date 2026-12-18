"""End to end on a throwaway dev server: four Namespaces, three Nexus Endpoints."""

import asyncio
import shutil

import pytest
from temporalio.api.nexus.v1 import EndpointSpec, EndpointTarget
from temporalio.api.operatorservice.v1 import CreateNexusEndpointRequest
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment

from domains.activation import worker as activation
from domains.journeys import worker as journeys
from domains.journeys.workflows import CustomerEventWorkflow
from domains.offers import worker as offers
from domains.profile import worker as profile
from infra import config, store
from infra.events import make_event, publish

CLI = shutil.which("temporal")
pytestmark = pytest.mark.skipif(CLI is None, reason="needs the temporal CLI")


@pytest.fixture
async def stack():
    extra = []
    for d in ("profile", "offers", "activation"):
        extra += ["--namespace", d]
    async with await WorkflowEnvironment.start_local(
        namespace="journeys", dev_server_existing_path=CLI, dev_server_extra_args=extra
    ) as env:
        target = env.client.service_client.config.target_host
        for d in config.DOMAINS.values():
            if d.endpoint:
                await env.client.operator_service.create_nexus_endpoint(
                    CreateNexusEndpointRequest(
                        spec=EndpointSpec(
                            name=d.endpoint,
                            target=EndpointTarget(
                                worker=EndpointTarget.Worker(
                                    namespace=d.namespace, task_queue=d.task_queue
                                )
                            ),
                        )
                    )
                )
        conns = {"journeys": env.client}
        for d in ("profile", "offers", "activation"):
            conns[d] = await Client.connect(target, namespace=d)
        workers = (
            journeys.build(conns["journeys"])
            + profile.build(conns["profile"])
            + offers.build(conns["offers"])
            + activation.build(conns["activation"])
        )
        store.reset()
        for w in workers:
            await w.__aenter__()
        try:
            yield env.client
        finally:
            for w in workers:
                await w.__aexit__(None, None, None)


async def test_journey_expires_and_releases_code(stack):
    event = make_event("order", "C-1001", wait_seconds=1)
    await publish(stack, event)
    result = await stack.get_workflow_handle_for(CustomerEventWorkflow.run, event.event_id).result()
    assert result.outcome == "expired"
    code = store.query("SELECT * FROM codes WHERE event_id=?", (event.event_id,))[0]
    assert code["status"] == "released" and code["reason"] == "expired"
    assert [
        m["status"]
        for m in store.query("SELECT status FROM messages WHERE event_id=?", (event.event_id,))
    ] == ["sent"]


async def test_click_redeems(stack):
    event = make_event("abandoned_cart", "C-1003", wait_seconds=60)
    await publish(stack, event)
    handle = stack.get_workflow_handle_for(CustomerEventWorkflow.run, event.event_id)
    for _ in range(100):
        prog = await handle.query(CustomerEventWorkflow.progress)
        if prog["wait_until"]:
            break
        await asyncio.sleep(0.1)
    await handle.signal(CustomerEventWorkflow.clicked_link)
    assert (await handle.result()).outcome == "redeemed"


async def test_unsubscribe_runs_the_compensation(stack):
    store.set_toggle("provider_unsubscribe", True)
    event = make_event("order", "C-1002", wait_seconds=1)
    await publish(stack, event)
    result = await stack.get_workflow_handle_for(CustomerEventWorkflow.run, event.event_id).result()
    store.set_toggle("provider_unsubscribe", False)
    assert result.outcome == "unsubscribed"
    code = store.query("SELECT * FROM codes WHERE event_id=?", (event.event_id,))[0]
    assert code["status"] == "released" and code["reason"] == "unsubscribed"


async def test_duplicate_event_is_refused(stack):
    event = make_event("order", "C-1001", wait_seconds=1)
    assert (await publish(stack, event))["started"] is True
    assert (await publish(stack, event))["started"] is False
    await stack.get_workflow_handle_for(CustomerEventWorkflow.run, event.event_id).result()
    # Still refused after the first journey finished (REJECT_DUPLICATE).
    assert (await publish(stack, event))["started"] is False
