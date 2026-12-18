# Companion guide

A walkthrough of the demo in three steps, for running it alone. Lines marked **Different here** call out where a run path, the target or the demo works differently.

Start the demo first: see [Run it](../README.md#run-it) in the README. Keep two browser tabs open: the dashboard (http://localhost:8097) and the Temporal Web UI (http://localhost:8273, or the Temporal Cloud UI).

![What's running on the laptop: the dashboard and Worker processes on the left, the Temporal dev server on the right.](whats-running.svg)

> **Different here:** the picture shows a local run, with four Namespaces on the dev server. For Temporal Cloud, see the table in the README's [path 2](../README.md#2-temporal-cloud-with-a-live-model).

## The idea

A plain monolith is easy to read, but the hard parts are hand-built: retry loops, a state table per journey, a scheduler for timers, compensation when a step fails, a dedupe table for redelivered events and recovery after a crash. Split into microservices, each service rebuilds those parts and the flow disappears into events.

This demo keeps the flow readable in one repo and moves the hard parts to Temporal. Boundaries between domains are explicit, and the deployment is a choice you can change later.

![A plain modular monolith next to the same domain folders as Workers on Temporal.](monolith-vs-temporal.svg)

## Step 1: Draw the boundaries

**Do this:** open the repo in an editor. Open `src/domains/` and `src/contracts/services.py`.

**What to look for:**

- Four folders under `src/domains/`: journeys, profile, offers and activation. Each holds its own Workflows and Activities. Profile, offers and activation also hold the Nexus handler that serves their contract.
- `src/contracts/services.py` defines one Nexus Service per called domain: `ProfileService`, `OffersService` and `ActivationService`.
- `src/domains/journeys/workflows.py` reaches other domains only through `contracts`, never through another domain's folder.

**Why it matters:** the contract is the boundary. A domain can change its code, its process or its Namespace without the caller changing, as long as the contract holds.

**Code to read:** `src/contracts/services.py`, then the `CustomerEventWorkflow.run` method in `src/domains/journeys/workflows.py`.

**Try this:** add an import from `domains.profile` into the journey and notice what it couples: the journey would then ship profile's code. The contract keeps that out.

![Boundaries: the journeys folder, and three domain folders that each expose a Nexus Service as a port.](boundaries.svg)

**Docs:** [Nexus: when to use it](https://docs.temporal.io/evaluate/features/nexus), [Nexus concepts](https://docs.temporal.io/nexus)

## Step 2: Keep remote calls visible

**Do this:**

1. On the dashboard, card 2: click **Start one process**.
1. Click **Publish order**.
1. Watch the Current journey panel. In a few seconds every step through **Send email or SMS** is done or skipped, and **Wait for a click or the timer** is running.
1. Click **Customer clicks** in the Current journey header to redeem the code. Or wait 45 seconds and let the timer release it.
1. Click **Open in Web UI**.

**What to look for:**

- The four store panels fill in for this one event: Customer 360 (profile), Agent calls (journeys), Code ledger (offers) and Provider calls (activation). Each domain writes only its own store.
- The steps marked **via Nexus** ran in another domain.
- In the Web UI, the journey's Event History shows each call to another domain as a Nexus Operation, with its own scheduled, started and completed events.

**Why it matters:** a call to another domain is a different kind of call, and the code shows it. It has its own timeout and its own history, so it can be retried, waited on and traced.

![One journey, in order: Nexus Operations to other domains, an Activity inside journeys.](sequence-one-journey.svg)

**Code to read:** in `src/domains/journeys/workflows.py`, compare the two kinds of call:

```python
# Another domain: a Nexus Operation
profile = await profile_svc.execute_operation(
    ProfileService.update_profile,
    ProfileUpdate(event=event),
    schedule_to_close_timeout=NEXUS_TIMEOUT,
)

# Inside the journeys domain: an Activity
choice = await workflow.execute_activity(choose_next_message, ...)
```

> **Different here:** one process still makes remote calls. With every domain in one process, each call to another domain still goes through Temporal as a Nexus Operation.

**Try this:** click **Stop all Workers** while a journey waits for the click, wait a few seconds, then click **Start one process**. The timer kept running on the Temporal Service, and the journey finishes.

![One Nexus call, end to end.](nexus-call.svg)

**Docs:** [Python Nexus guide](https://docs.temporal.io/develop/python/nexus/feature-guide), [Activities](https://docs.temporal.io/activities)

## Step 3: Choose the deployment

**Do this:**

1. Card 3: click **Split into four**, then **Publish order**.
1. Card 4, with the split layout still running: turn on **Slow profile step**, click **Publish order**, and while **Profile and segments** runs, click **Kill profile**. Then click **Restart profile**, and turn **Slow profile step** off.
1. Card 3: click **Group three + one**, then **Publish order** again.

**What to look for:**

- The Worker processes panel: one process, then four, then two. The same journey runs every time.

![Three ways to deploy the same code: one process, grouped, split into four.](deployment-shapes.svg)

The same code in one process and split, shown with Temporal Cloud names (the `mmd-` prefix):

![Why one code base can run distributed.](why-distributed.svg)

- After **Kill profile**, the profile step waits; nothing fails. After **Restart profile**, Customer 360 shows **Profile writes for this event: 1** and **Segment attempts: 2**: the write that finished didn't run again.

![A Worker dies mid-step: the step retries on a new Worker, and finished steps don't rerun.](sequence-worker-dies.svg)

> **Different here:** **Kill profile** needs the split layout. In one process or the grouped layout, profile shares a process with other domains, and the dashboard refuses the kill.

**Why it matters:** where code runs is a deployment choice, not a code change. When a process dies mid-step, Temporal keeps the journey's state and retries the step on the next Worker, so there's no recovery code to write.

**Code to read:** `src/infra/workers.py` (the `--domain` flag), `src/domains/profile/activities.py` (`compute_segments` heartbeats its progress), `deploy/k8s/workers.yaml` (a Deployment per domain, a GPU pool Deployment and a commented grouped Deployment).

**Try this:** run the layouts by hand instead of from the dashboard: stop the dashboard's Workers with **Stop all Workers**, then start `uv run scripts/worker.py --domain journeys,profile,offers` in one terminal and `uv run scripts/worker.py --domain activation` in another.

Process count and Namespace count are separate choices:

![The dial: process count and Namespace count are separate choices.](the-dial.svg)

In production, the same Workers run in the company's AWS account:

![Where it runs on AWS.](on-aws.svg)

**Docs:** [Workers](https://docs.temporal.io/workers), [Task Queues](https://docs.temporal.io/task-queue)

Before moving a domain into its own process, read [Before you split](../README.md#before-you-split).

## More to try

Each card leaves its switch on. Click **Reset demo** between cards.

**Same event twice (card 5).** Click **Publish order** on card 2, then **Redeliver last event**. The second start is refused because the Workflow ID is the event ID. Code to read: `src/infra/events.py`.

> **Different here:** dedupe holds while the Namespace keeps the earlier run, which is its retention period. See [Workflow Id Reuse Policy](https://docs.temporal.io/workflow-execution/workflowid-runid#workflow-id-reuse-policy).

**Throttle, then unsubscribe (card 6).** Turn on **Throttle next 3 sends** and click **Publish cart**: the provider returns 429s and the send retries with backoff. Then turn on **Unsubscribe** and click **Publish cart**: the send fails for good and the journey releases the reserved code. Code to read: `src/domains/activation/activities.py` and the release path in `src/domains/journeys/workflows.py`.

**An agent step (card 7).** Click **Split into four** first; **Kill journeys** needs journeys in its own process. Click **Publish cart**. After **Agent picks the next message** is done, click **Kill journeys**, then **Restart**. The agent's answer is in the Event History, so the model isn't called again. Code to read: `src/domains/journeys/agent.py`.

If the model fails three times (a rejected answer or a model error), the journey uses a safe default and the step reads `(fallback)`.

> **Different here:** with `MODEL_MODE=mock` (the mocked path) the answers are fixed rules, not a model. Pick `bedrock` or `anthropic` with the selector on card 7.

**A step on its own pool (card 9).** Click **Publish with GPU step**: **Re-rank offers on the GPU pool** waits for a Worker on its own Task Queue. Click **Start GPU pool** and the step runs. Code to read: `src/domains/journeys/gpu.py`, a stand-in for a ranking model.

![Inside the journey.](inside-the-journey.svg)

## Step through the code

1. In PyCharm, set the interpreter to the repo's `.venv/bin/python3` (Settings, Python Interpreter, Add Local Interpreter) and mark `src` as a Sources Root, so imports resolve in the editor.
1. For a live Worker, click **Stop all Workers** on the dashboard first, so its Workers don't take the task. Then debug `scripts/worker.py` with the parameters `--domain all` and the environment variable `TEMPORAL_DEBUG=1`, set a breakpoint in `src/domains/journeys/workflows.py`, and publish an event.
1. To step through a finished run with no server timeouts, copy its event ID from Recent events and debug `scripts/replay.py <event-id>` with the same breakpoint. For a handler Workflow, pass its ID and domain, for example `profile-<event-id> --domain profile`.

> **Different here:** a live breakpoint still runs into the Workflow Task timeout (about 10 seconds by default). Replay has no such limit, and Activities and Nexus Operations don't run again.

**Docs:** [Debugging](https://docs.temporal.io/develop/python/best-practices/debugging), [Replay](https://docs.temporal.io/develop/python/best-practices/testing-suite#replay)
