"""Scenario dashboard (port 8097 by default): one button per beat, live state from Temporal."""

from __future__ import annotations

import asyncio
import atexit
import time
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from temporalio.api.enums.v1 import TaskQueueKind, TaskQueueType
from temporalio.api.taskqueue.v1 import TaskQueue
from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest
from temporalio.client import Client, WorkflowExecutionStatus

from dashboard.processes import ProcessManager
from domains.journeys.agent import current_mode
from domains.journeys.workflows import CustomerEventWorkflow
from infra import clients, config, store
from infra.events import make_event, publish

STATIC = Path(__file__).parent / "static"
procs = ProcessManager()
atexit.register(procs.stop_all)


@asynccontextmanager
async def lifespan(_app):
    yield
    # Stop the Worker processes this dashboard started when it shuts down.
    await asyncio.to_thread(procs.stop_all)


app = FastAPI(lifespan=lifespan)

_clients: dict[str, Client] = {}
_closed_progress: dict[str, dict] = {}
_last_progress: dict[str, dict] = {}  # last answer per running journey, shown while no Worker
_last_event: dict = {}
# Journeys seen or published since the last reset. Temporal Cloud's list is eventually
# consistent, so a new run can drop out of one listing; describe fills it back in.
_known: set[str] = set()
_status_line = {"text": "Ready.", "at": time.time()}
_since = {"t": time.time()}  # the dashboard lists runs started after the last reset


async def client(domain: str) -> Client:
    if domain not in _clients:
        _clients[domain] = await clients.connect(domain, role="dashboard")
    return _clients[domain]


def say(text: str) -> None:
    _status_line.update(text=text, at=time.time())


# --- reads -----------------------------------------------------------------------

POLLED = [
    ("journeys", "journeys", TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW),
    ("journeys", "journeys-gpu", TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY),
    ("profile", "profile", TaskQueueType.TASK_QUEUE_TYPE_NEXUS),
    ("offers", "offers", TaskQueueType.TASK_QUEUE_TYPE_NEXUS),
    ("activation", "activation", TaskQueueType.TASK_QUEUE_TYPE_NEXUS),
]
if config.ACTIVATION_ON_LAMBDA:
    # Beat 8 live: the Lambda Worker polls this queue only while an invocation runs.
    POLLED.append(("activation", "activation-lambda", TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW))


def _tq(label: str) -> str:
    """Dashboard label (journeys, journeys-gpu, ...) to the real Task Queue name."""
    if label == "journeys-gpu":
        return config.GPU_TASK_QUEUE
    if label == "activation-lambda":
        return config.ACTIVATION_LAMBDA_QUEUE
    return config.DOMAINS[label].task_queue


def _own_queues() -> str:
    names = [d.task_queue for d in config.DOMAINS.values()] + [config.GPU_TASK_QUEUE]
    if config.ACTIVATION_ON_LAMBDA:
        names.append(config.ACTIVATION_LAMBDA_QUEUE)
    return "(" + ", ".join(f"'{n}'" for n in names) + ")"


async def pollers() -> dict[str, list[str]]:
    """Who polled each Task Queue in the last 70 seconds (a long poll can last 60)."""
    out: dict[str, list[str]] = {}
    now = time.time()
    dead = {f"(pid {pid})" for pid in procs.dead_pids()}
    for domain, tq, tq_type in POLLED:
        try:
            c = await client(domain)
            resp = await c.workflow_service.describe_task_queue(
                DescribeTaskQueueRequest(
                    namespace=config.DOMAINS[domain].namespace,
                    task_queue=TaskQueue(name=_tq(tq), kind=TaskQueueKind.TASK_QUEUE_KIND_NORMAL),
                    task_queue_type=tq_type,
                )
            )
            out[tq] = sorted(
                {
                    p.identity
                    for p in resp.pollers
                    if now - p.last_access_time.ToSeconds() < 70
                    and not any(p.identity.endswith(d) for d in dead)
                }
            )
        except Exception:
            out[tq] = []
    return out


def _runs_query() -> str:
    """This demo's journeys since the last reset. Also the Web UI list filter."""
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(_since["t"]))
    # >= because Temporal Cloud compares StartTime to the second: a run started in the
    # same second as the reset would be missed with >.
    return (
        f"WorkflowType = '{CustomerEventWorkflow.__name__}' AND StartTime >= '{since}'"
        f" AND TaskQueue = '{config.DOMAINS['journeys'].task_queue}'"
    )


def ui_list() -> str:
    """Web UI link to this demo's journeys only. On Cloud the Namespace can be shared."""
    ns = config.DOMAINS["journeys"].namespace
    q = urllib.parse.quote(_runs_query(), safe="")
    return f"{config.TEMPORAL_UI}/namespaces/{ns}/workflows?query={q}"


_lambda_proof: dict[str, dict] = {}


async def lambda_proof(event_id: str) -> dict:
    """Where the send ran, read from the send Workflow's Event History once it closes.

    Reading history needs no Worker, so it never invokes the Lambda function. A Query
    would: Temporal Cloud would start a Lambda Worker to answer it.
    """
    if event_id in _lambda_proof:
        return _lambda_proof[event_id]
    c = await client("activation")
    events = (await c.get_workflow_handle(f"send-{event_id}").fetch_history()).events
    started = events[0]
    attrs = started.workflow_execution_started_event_attributes
    proof: dict = {"on_lambda": attrs.task_queue.name == config.ACTIVATION_LAMBDA_QUEUE}
    if proof["on_lambda"]:
        t0 = started.event_time.ToDatetime().timestamp()
        for e in events:
            if e.HasField("workflow_task_started_event_attributes") and "first_task" not in proof:
                proof["first_task"] = round(e.event_time.ToDatetime().timestamp() - t0, 1)
            if e.HasField("activity_task_started_event_attributes"):
                proof["identity"] = e.activity_task_started_event_attributes.identity
            if e.HasField("workflow_task_completed_event_attributes"):
                v = e.workflow_task_completed_event_attributes.deployment_version
                if v.build_id:
                    proof["version"] = f"{v.deployment_name}/{v.build_id}"
        proof["total"] = round(events[-1].event_time.ToDatetime().timestamp() - t0, 1)
        proof["task_queue"] = attrs.task_queue.name
    if (
        events[-1].HasField("workflow_execution_completed_event_attributes")
        or not proof["on_lambda"]
    ):
        _lambda_proof[event_id] = proof
    return proof


async def runs(seen: dict[str, list[str]], limit: int = 8) -> list[dict]:
    c = await client("journeys")
    items = []
    # A Query needs a journeys Worker. With none polling it would wait for the timeout,
    # so show the last answer instead and keep the page refreshing fast.
    can_query = bool(seen.get("journeys"))
    async for wf in c.list_workflows(_runs_query(), limit=limit):
        items.append(wf)
    if _last_event.get("event_id"):
        _known.add(_last_event["event_id"])
    listed = {wf.id for wf in items}
    for wid in _known - listed:
        try:
            items.append(await c.get_workflow_handle(wid).describe())
        except Exception:
            pass
    _known.update(wf.id for wf in items)
    items.sort(key=lambda w: w.start_time.timestamp() if w.start_time else 0, reverse=True)
    items = items[:limit]
    out = []
    for wf in items:
        running = wf.status == WorkflowExecutionStatus.RUNNING
        prog = _closed_progress.get(wf.id)
        stale = False
        if prog is None and can_query:
            try:
                prog = await asyncio.wait_for(
                    c.get_workflow_handle(wf.id, run_id=wf.run_id).query(
                        CustomerEventWorkflow.progress
                    ),
                    timeout=1.5,
                )
                _last_progress[wf.id] = prog
                if not running:
                    _closed_progress[wf.id] = prog
            except Exception:
                prog = None
        if prog is None and wf.id in _last_progress:
            prog, stale = _last_progress[wf.id], True
        proof = None
        if config.ACTIVATION_ON_LAMBDA and prog:
            send = next((x for x in prog["steps"] if x["key"] == "send"), {})
            if send.get("status") in ("done", "failed"):
                try:
                    proof = await lambda_proof(wf.id)
                except Exception:
                    proof = None
        out.append(
            {
                "lambda": proof,
                "id": wf.id,
                "stale": stale,
                "status": wf.status.name if wf.status else "UNKNOWN",
                "start": wf.start_time.timestamp() if wf.start_time else 0,
                "progress": prog,
                "ui": f"{config.TEMPORAL_UI}/namespaces/{config.DOMAINS['journeys'].namespace}"
                f"/workflows/{wf.id}",
            }
        )
    return out


def domain_state() -> dict:
    return {
        "profiles": store.query("SELECT * FROM profiles ORDER BY updated_at DESC LIMIT 4"),
        "profile_writes": store.query(
            "SELECT event_id, step, attempt, worker FROM profile_writes ORDER BY id"
        ),
        "codes": store.query("SELECT * FROM codes ORDER BY at DESC LIMIT 6"),
        "messages": store.query("SELECT * FROM messages ORDER BY id DESC LIMIT 12"),
        "agent_calls": store.query("SELECT * FROM agent_calls ORDER BY id DESC LIMIT 12"),
    }


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/state")
async def state():
    try:
        seen = await pollers()
        recent = await runs(seen)
        conn_error = ""
    except Exception as err:  # dev server down
        recent, seen = [], {}
        conn_error = f"Can't reach Temporal at {config.TEMPORAL_ADDRESS}: {err}"
    return {
        "temporal": config.TEMPORAL_ADDRESS,
        "target": config.TARGET,
        "ui": config.TEMPORAL_UI,
        "ui_list": ui_list(),
        "dashboard_port": config.DASHBOARD_PORT,
        "conn_error": conn_error,
        "model_mode": current_mode(),
        "toggles": store.toggles(),
        "processes": procs.snapshot(),
        "pollers": seen,
        "runs": recent,
        "last_event": _last_event.get("event_id", ""),
        "stores": domain_state(),
        "status": _status_line,
        "lambda": {
            "available": config.ACTIVATION_ON_LAMBDA,
            "function": config.LAMBDA_FUNCTION,
            "task_queue": config.ACTIVATION_LAMBDA_QUEUE,
        },
    }


# --- actions ---------------------------------------------------------------------


class PublishBody(BaseModel):
    kind: str = "order"
    customer: str = "C-1001"
    gpu: bool = False
    wait: int = 45


@app.post("/api/publish")
async def do_publish(b: PublishBody):
    event = make_event(b.kind, b.customer, None, b.gpu, b.wait)
    res = await publish(await client("journeys"), event)
    _last_event.clear()
    _last_event.update(res["event"])
    say(f"Published {event.kind.replace('_', ' ')} event {event.event_id} for {event.customer_id}.")
    return res


@app.post("/api/redeliver")
async def do_redeliver():
    if not _last_event:
        raise HTTPException(400, "Publish an event first.")
    from contracts.models import CustomerEvent

    res = await publish(await client("journeys"), CustomerEvent(**_last_event))
    eid = _last_event["event_id"]
    say(
        f"Redelivered {eid}: refused, the Workflow ID is taken. One journey, one message."
        if not res["started"]
        else f"Redelivered {eid}: started (the earlier run was gone)."
    )
    return res


class ClickBody(BaseModel):
    event_id: str


@app.post("/api/click")
async def do_click(b: ClickBody):
    h = (await client("journeys")).get_workflow_handle(b.event_id)
    await h.signal(CustomerEventWorkflow.clicked_link)
    say(f"Customer clicked the link for {b.event_id}.")
    return {"ok": True}


class ToggleBody(BaseModel):
    name: str
    value: object


@app.post("/api/toggle")
async def do_toggle(b: ToggleBody):
    if b.name not in store.DEFAULT_TOGGLES:
        raise HTTPException(400, f"unknown toggle {b.name}")
    store.set_toggle(b.name, b.value)
    say(f"Set {b.name.replace('_', ' ')} to {b.value}.")
    return {"ok": True}


class WorkersBody(BaseModel):
    action: str  # monolith, split, group, stop, crash, start
    role: str = ""


@app.post("/api/workers")
async def do_workers(b: WorkersBody):
    if b.action == "monolith":
        await asyncio.to_thread(procs.monolith)
        say("One process now serves all four domains.")
    elif b.action == "split":
        await asyncio.to_thread(procs.split)
        say("Four processes, one per domain. Same code, same entry point, a different flag.")
    elif b.action == "group":
        await asyncio.to_thread(procs.group)
        say(
            "Two processes: journeys, profile and offers share one; activation runs alone. "
            "Calls between domains still go through Nexus."
        )
    elif b.action == "stop":
        await asyncio.to_thread(procs.stop_all)
        procs.forget_stopped()
        say("All Workers stopped. Running journeys wait; nothing is lost.")
    elif b.action == "crash":
        if not procs.running(b.role):
            say(f"No separate {b.role} Worker is running. Click Split into four first.")
            return {"ok": False}
        await asyncio.to_thread(procs.stop, b.role, True)
        say(f"Killed the {b.role} Worker (SIGKILL). Its step waits for a Worker to come back.")
    elif b.action == "start":
        await asyncio.to_thread(procs.start, b.role)
        say(f"Started the {b.role} Worker.")
    else:
        raise HTTPException(400, f"unknown action {b.action}")
    return {"ok": True}


@app.post("/api/reset")
async def do_reset():
    for domain in config.DOMAINS:
        c = await client(domain)
        # Only this demo's runs: the Namespace may be shared with other apps.
        query = f"ExecutionStatus = 'Running' AND TaskQueue IN {_own_queues()}"
        async for wf in c.list_workflows(query):
            try:
                await c.get_workflow_handle(wf.id).terminate("demo reset")
            except Exception:
                pass
    store.reset()
    _since["t"] = time.time()
    _closed_progress.clear()
    _last_progress.clear()
    _lambda_proof.clear()
    _last_event.clear()
    _known.clear()
    say("Demo reset: running journeys ended, domain stores and switches cleared.")
    return {"ok": True}
