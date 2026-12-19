# One repo, explicit boundaries, your choice of deployment

A Temporal demo in Python. One code base holds four business domains of a marketing platform: journeys, profile, offers and activation. The domains call each other only through typed [Nexus](https://docs.temporal.io/nexus) contracts, so the same code runs as one process, as a few grouped processes, or as one process per domain. Only a flag changes.

**Where it runs:** Python Worker processes on a laptop, started by a local dashboard, connected to a local Temporal dev server or to Temporal Cloud. The agent step calls a live model (Amazon Bedrock or Anthropic) or a mock. [deploy/](deploy/) holds Kubernetes and AWS Lambda files for the same Workers.

![Three steps: draw the boundaries, keep remote calls visible, choose the deployment. Under all three, Temporal keeps the state, retries, timers and recovery.](docs/three-steps.svg)

The demo has three steps:

1. [Draw the boundaries](#step-1-draw-the-boundaries): one repo, four domain folders, one contract per domain.
1. [Keep remote calls visible](#step-2-keep-remote-calls-visible): a call to another domain looks different in code from a call inside a domain.
1. [Choose the deployment](#step-3-choose-the-deployment): one process, grouped, or split, changed later without changing the code.

[Walk through the cards](#walk-through-the-cards) covers each of the dashboard's nine cards: what to click, what you see, what happened, and where to read more. Lines marked **Different here** call out where a run path, the target or the demo itself works differently.

## Run it

Pick a path. The code is the same on all three, and the Workers always run on the laptop.

| Path | Temporal | Agent model |
|---|---|---|
| [1. Local, live model](#1-local-dev-server-with-a-live-model) (quick start) | Dev server on the laptop | Amazon Bedrock or Anthropic |
| [2. Temporal Cloud, live model](#2-temporal-cloud-with-a-live-model) | Temporal Cloud | Amazon Bedrock or Anthropic |
| [3. Mocked](#3-mocked-no-model-credentials) | Dev server or Temporal Cloud | `mock`: no credentials |

Every path needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.12) and the [Temporal CLI](https://docs.temporal.io/cli).

### 1. Local dev server with a live model

Needs AWS credentials with access to a Claude model in Amazon Bedrock (a profile, SSO or environment variables). The region is `AWS_REGION`, default `us-east-1`. `BEDROCK_MODEL_ID` picks the model; unset, Strands uses its default Claude Sonnet model, so set it if a different Claude model is enabled in the account.

```bash
uv sync
cp .env.example .env              # then set MODEL_MODE=bedrock in .env

./scripts/dev-server.sh           # terminal 1: dev server on 7273, Web UI on 8273
uv run scripts/setup.py           # terminal 2: create the three Nexus Endpoints
uv run scripts/dashboard.py       # terminal 2: dashboard on http://localhost:8097
```

Open http://localhost:8097. The header shows **Agent model bedrock**. The dashboard starts and stops the Worker processes, the way Kubernetes would. Its cards are numbered 1 to 9.

After the first journey ([step 2](#step-2-keep-remote-calls-visible)), check the agent step: it reads `(bedrock)`. If it reads `(fallback)`, the model call failed three times and the journey used a safe default. The reason is in the Worker log, `run/worker-all.log` in the one-process layout.

To use Anthropic instead, set `MODEL_MODE=anthropic` and `ANTHROPIC_API_KEY` in `.env`.

> **Different here:** the dev server uses ports 7273 and 8273, not 7233 and 8233, so another dev server can keep running. To change them, run `TEMPORAL_PORT=<port> TEMPORAL_UI_PORT=<ui-port> ./scripts/dev-server.sh` and set `TEMPORAL_ADDRESS` and `TEMPORAL_UI` in `.env` to match.

### 2. Temporal Cloud with a live model

Needs no dev server. Needs [`tcld`](https://docs.temporal.io/cloud/tcld), a Namespace that accepts API keys, and a Temporal Cloud user who can create Nexus Endpoints: the Developer account role or higher, plus Namespace Admin on each target Namespace.

1. In `.env`, keep the model settings from path 1 and add:

    ```bash
    TEMPORAL_TARGET=cloud
    CLOUD_ADDRESS=<region>.<cloud-provider>.api.temporal.io:7233
    CLOUD_NAMESPACE=<namespace>.<account-id>
    CLOUD_API_KEY=<a Namespace API key>
    ```

    With `TEMPORAL_TARGET` in `.env`, the dashboard, `worker.py`, `publish.py` and `replay.py` all target Cloud. `smoke.py` drives whichever dashboard is running.

1. Create the Nexus Endpoints once. Endpoints are managed at the account (or Project) level, not by a Namespace, so this step signs in as you; a Namespace API key gets `PermissionDenied`.

    ```bash
    tcld login --disable-pop-up
    uv run scripts/setup.py --login
    ```

    A new Endpoint can take about a minute to reach the Namespace. Until then a journey retries with "endpoint not found".

1. Start the dashboard: `uv run scripts/dashboard.py`.

> **Different here:** local and Cloud set up Namespaces differently.
>
> | | Local dev server | Temporal Cloud |
> |---|---|---|
> | Namespaces | Four, one per domain | One (`CLOUD_NAMESPACE`) for all four, unless `NS_JOURNEYS`, `NS_PROFILE`, `NS_OFFERS` and `NS_ACTIVATION` are set |
> | Names | `journeys`, `profile-endpoint` | Task Queues, Endpoints and event IDs start with `NAME_PREFIX` (default `mmd-`), so the demo can share a Namespace |
> | Web UI | http://localhost:8273 | The Temporal Cloud UI |
>
> To use one Namespace per domain, create those Namespaces first. If the Endpoints already exist, run `setup.py --login --delete`, then `setup.py --login`, so they point at the new Namespaces.

### 3. Mocked, no model credentials

Leave `MODEL_MODE=mock`, the value `.env.example` ships with, and follow path 1 or path 2. Every card works the same way.

> **Different here:** the agent's answers come from fixed rules, with no network call. The selector on card 7 switches modes live, but `bedrock` and `anthropic` still need their credentials in `.env`, and **Reset demo** sets the mode back to `MODEL_MODE`.

## Walk through the cards

The dashboard has nine numbered cards. Each card below has the same parts:

- **Do:** what to click, in order.
- **What you see:** what the dashboard shows when it works.
- **What happened:** what Temporal did.
- **Code:** the files to open.
- **Read more:** Temporal docs and blog posts on the same idea.

Run the cards in order. Card 1 is a code tour; cards 2 to 9 run journeys. Click **Reset demo** before a card to clear the stores and switches; it ends running journeys and leaves the Worker processes running. Times are from a local dev server; on Temporal Cloud each step takes a few seconds longer.

### The journey

A customer event, an order or an abandoned cart, starts one journey: `CustomerEventWorkflow` in `src/domains/journeys/workflows.py`. The Current journey panel shows its eight steps.

![The journey: eight steps across four domains. Steps 2, 5, 6 and 8 are Nexus calls to another domain.](docs/journey-flow.svg)

The four store panels under it show what this event changed in each domain: **Customer 360** (profile), **Agent calls** (journeys), **Code ledger** (offers) and **Provider calls** (activation).

| Card | Name | What it shows | Step |
|---|---|---|---|
| [1](#card-1-the-code) | The code | Four domain folders and their contracts | 1 |
| [2](#card-2-one-process-one-event-four-places) | One process, one event, four places | Calls to other domains go through Nexus, even in one process | 2 |
| [3](#card-3-split-into-four-workers-or-group-them) | Split into four Workers, or group them | The same code as four processes, or as two | 3 |
| [4](#card-4-kill-the-profile-worker) | Kill the profile Worker | A Worker dies mid-step; finished steps don't run again | 3 |
| [5](#card-5-the-bus-delivers-it-twice) | The bus delivers it twice | One event, one journey, without a dedupe table | More |
| [6](#card-6-throttle-then-unsubscribe) | Throttle, then unsubscribe | Retries with backoff, then a Saga that releases the code | More |
| [7](#card-7-an-agent-picks-the-message) | An agent picks the message | A model call recorded once and not repeated after a crash | More |
| [8](#card-8-lambda-and-kubernetes) | Lambda and Kubernetes | The same Workers on Kubernetes or as a Serverless Worker | Deploy |
| [9](#card-9-a-gpu-worker-pool) | A GPU Worker pool | One step routed to its own pool of Workers | Deploy |

## Step 1: Draw the boundaries

### Card 1: The code

**Do:** open the repo in an editor. Read these four places in order:

1. `src/domains/`: one folder per domain. Each holds that domain's Workflows (`workflows.py`), its side effects (`activities.py`) and a Worker builder (`worker.py`). Profile, offers and activation also hold a Nexus handler (`service.py`). Journeys has none: nothing calls it.
1. `src/contracts/services.py`: one Nexus Service per called domain: `ProfileService`, `OffersService` and `ActivationService`. Contracts is the only folder that two domains share.
1. `src/domains/journeys/workflows.py`, the `CustomerEventWorkflow.run` method: the journey reads top to bottom, and each call to another domain names a contract operation, such as `ProfileService.update_profile`.
1. `src/infra/config.py`: the journey holds an Endpoint name for each domain, not a host or a Namespace.

```
src/
  contracts/        data types, the offer catalog, the Nexus Service definitions
  domains/
    journeys/       CustomerEventWorkflow, the agent step, the GPU step
    profile/        profile and segments, the ProfileService handler
    offers/         the promo code ledger, the OffersService handler
    activation/     provider calls, the ActivationService handler
  infra/            settings, connections, the Worker runner (--domain), the demo store
  dashboard/        the scenario dashboard (demo tooling, not part of the app)
```

**What you see:** the journey imports only from `contracts`, never from another domain's folder.

**What happened:** the contract is the boundary. A domain can change its code, its process or its Namespace, and the caller doesn't change as long as the contract holds.

![Boundaries: the journeys folder, and three domain folders that each expose a Nexus Service as a port.](docs/boundaries.svg)

**Read more:** [Nexus: when to use it](https://docs.temporal.io/evaluate/features/nexus), [Nexus concepts](https://docs.temporal.io/nexus), [Decoupling Temporal Services with Nexus](https://learn.temporal.io/tutorials/nexus/nexus-sync-tutorial-java/) (a tutorial that splits a monolith, in Java)

## Step 2: Keep remote calls visible

### Card 2: One process, one event, four places

**Do:**

1. Click **Start one process**.
1. Click **Publish order**.
1. Wait for the timer, or click **Customer clicks** in the Current journey header.
1. Click **Open in Web UI**.

**What you see:**

- The Worker processes panel shows one chip, **Monolith: all domains**, with its pid. Every domain Task Queue lists that one process.
- In about 2 seconds every step through **Send email or SMS** is done. **Re-rank offers on the GPU pool** is skipped; card 9 uses it. **Wait for a click or the timer** runs for up to 45 seconds.
- The four store panels fill in for this one event. Each domain wrote only its own store.
- Steps marked **via Nexus** ran in another domain.
- With no click, the timer fires and the journey ends with **Outcome: expired**, and the code is released. With a click, it ends **redeemed**.
- In the Web UI, the journey's Event History shows each call to another domain as a Nexus Operation, with its own scheduled, started and completed events.

**What happened:** the journey called three other domains through Nexus Endpoints. Each call started a handler Workflow in the domain that owns it: `profile-<event-id>`, `reserve-<event-id>`, `send-<event-id>` and `settle-<event-id>`. Retries for a call show in that handler's history, not in the journey's. The wait is a durable timer on the Temporal Service, so no table is polled and no process has to stay up for it.

> **Different here:** one process still makes remote calls. With every domain in one process, each call to another domain still goes through Temporal as a Nexus Operation. That's why the split on card 3 needs no code change.

**Code:** in `src/domains/journeys/workflows.py`, the two kinds of call look different:

```python
# Another domain: a Nexus Operation, with its own timeout and its own history
profile = await profile_svc.execute_operation(
    ProfileService.update_profile,
    ProfileUpdate(event=event),
    schedule_to_close_timeout=NEXUS_TIMEOUT,
)

# Inside the journeys domain: an Activity
choice = await workflow.execute_activity(choose_next_message, ...)
```

![One journey, in order: Nexus Operations to other domains, an Activity inside journeys.](docs/sequence-one-journey.svg)

**Read more:** [Python Nexus guide](https://docs.temporal.io/develop/python/nexus/feature-guide), [Timers](https://docs.temporal.io/workflow-execution/timers-delays), [Temporal Nexus is now generally available](https://temporal.io/blog/temporal-nexus-now-available) (blog), [How Temporal Cloud replaced cross-Namespace Activities with Nexus](https://temporal.io/blog/how-temporal-cloud-replaced-cross-namespace-activities-with-nexus) (blog)

## Step 3: Choose the deployment

### Card 3: Split into four Workers, or group them

**Do:**

1. Click **Split into four**, then **Publish order** on card 3.
1. Click **Group three + one**, then **Publish order** on card 3 again.

**What you see:**

- After the split, four chips: **journeys**, **profile**, **offers** and **activation**, each with its own pid. Each domain Task Queue lists only its own Worker. The status line reads "Four processes, one per domain. Same code, same entry point, a different flag."
- The same journey runs. The Code ledger and Customer 360 name the Worker that wrote each row, such as `offers worker, pid N`.
- After the group, two chips: **Group: journeys + profile + offers** and **activation**.

**What happened:** each process runs the same entry point with a different `--domain` flag. The flag decides which Task Queues the process polls. Temporal hands each task to whichever Worker polls that queue, so the journey doesn't know or care where a domain runs.

| Layout | Command | Processes |
|---|---|---|
| One process | `uv run scripts/worker.py --domain all` | 1 |
| Grouped | `--domain journeys,profile,offers` and `--domain activation` | 2 |
| Split | `--domain journeys`, `--domain profile`, `--domain offers`, `--domain activation` | 4 |

> **Different here:** grouping saves processes, not calls. In all three layouts, calls between domains go through Nexus.

![Three ways to deploy the same code: one process, grouped, split into four.](docs/deployment-shapes.svg)

**Code:** `src/infra/workers.py` (the `--domain` flag and the `ROLES` map), `src/dashboard/processes.py` (the commands the dashboard runs).

**Read more:** [Workers](https://docs.temporal.io/workers), [Task Queues](https://docs.temporal.io/task-queue), [Task routing](https://docs.temporal.io/task-routing)

### Card 4: Kill the profile Worker

**Start from:** the split layout. Click **Split into four** on card 3 first.

**Do:**

1. Click **Slow profile step**. The button shows **ON**, and the segment step now takes 12 seconds.
1. Click **Publish order** on card 4.
1. When **Profile and segments** shows running, wait about 6 seconds, then click **Kill profile**.
1. Click **Restart profile**.
1. Click **Slow profile step** again to turn it off.

**What you see:**

- After the kill, the profile chip turns red, **stopped (exit -9)**. The profile Task Queue shows no Worker. The step reads **waiting for a Worker**. Nothing fails.
- After the restart, the step finishes a few seconds later, and the journey goes on.
- Customer 360 shows **Profile writes for this event: 1** and **Segment attempts: 2**, the second by the new profile Worker.

**What happened:** the profile handler Workflow ran two Activities. The first, the profile write, had finished, so it didn't run again. The second, `compute_segments`, records its progress in heartbeats. When the heartbeats stopped, Temporal waited for the 3-second heartbeat timeout, then scheduled attempt 2. The new Worker read the last heartbeat and resumed from that second. No recovery code ran.

> **Different here:** **Kill profile** needs the split layout. In one process or the grouped layout, profile shares a process with other domains, and the dashboard refuses the kill. Kill about 6 seconds in so that a heartbeat has reached the server; a kill in the first 2 seconds restarts the step from the beginning.

![A Worker dies mid-step: the step retries on a new Worker, and finished steps don't rerun.](docs/sequence-worker-dies.svg)

**Code:** `src/domains/profile/activities.py` (`compute_segments` heartbeats each second), `src/domains/profile/workflows.py` (the heartbeat timeout and retry policy).

**Read more:** [Activity heartbeats](https://docs.temporal.io/encyclopedia/detecting-activity-failures#activity-heartbeat), [Retry policies](https://docs.temporal.io/encyclopedia/retry-policies), [Why Temporal replaces traditional state machines](https://temporal.io/blog/temporal-replaces-state-machines-for-distributed-applications) (blog)

### Before you split

Remote calls aren't local calls. Read this before moving a domain into its own process.

| Concern | What's true | What to do | Docs |
|---|---|---|---|
| Latency | Every call between domains is a round trip through Temporal, even inside one process. | For a chatty pair, merge them into one domain. | [Nexus](https://docs.temporal.io/evaluate/features/nexus) |
| Partial failure | A domain can be down while the others run. | The caller waits up to its timeout instead of failing. Pick each timeout on purpose. | [Operation timeouts](https://docs.temporal.io/nexus/operations#schedule-to-close-timeout) |
| Contract changes | Running journeys still expect the old contract. | Version the contract: keep handlers accepting the old shape until running journeys finish. Worker Versioning with the Pinned behavior keeps running journeys on the code they started with. | [Worker Versioning](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning) |

## More of what Temporal handles

### Card 5: The bus delivers it twice

**Start from:** a published event. After **Reset demo**, click **Publish order** on card 2 first.

**Do:** click **Redeliver last event**.

**What you see:**

- The status line reads "Redelivered evt-...: refused, the Workflow ID is taken. One journey, one message."
- Provider calls still shows one message for that event, and **Recent events** has one row for it.

**What happened:** the event ID is the Workflow ID, and the starter uses the `REJECT_DUPLICATE` reuse policy. The Temporal Service refuses a second start with the same ID, so a redelivered event can't start a second journey. Streams such as Kinesis deliver at least once, so this matters for every consumer.

> **Different here:** dedupe holds while the Namespace keeps the earlier run, its retention period. An event redelivered after that starts a new journey. Steps inside a journey still run at least once: in production, pass the event ID to the provider as its idempotency key. The demo's mock provider doesn't take one.

**Code:** `src/infra/events.py` (`id=workflow_id(event.event_id)` with `REJECT_DUPLICATE`).

**Read more:** [Workflow Id Reuse Policy](https://docs.temporal.io/workflow-execution/workflowid-runid#workflow-id-reuse-policy), [Why making every Activity idempotent doesn't make your Workflow idempotent](https://temporal.io/blog/idempotent-workflows-temporal) (blog)

### Card 6: Throttle, then unsubscribe

**Start from:** no journey running a send. Let earlier journeys reach their wait step, or click **Reset demo**; the throttle counter is shared.

**Do:**

1. Click **Throttle next 3 sends**, then **Publish cart**.
1. Click **Unsubscribe**, then **Publish cart**.
1. Click **Unsubscribe** again to turn it off.

**What you see:**

- Throttle: **Send email or SMS** stays running for about 7 seconds and reads `attempt N: provider said 429, retrying`. Then it's done on `attempt 4`. Provider calls shows three throttled calls (429) and one sent.
- Unsubscribe: the send fails with "recipient unsubscribed". The wait is skipped. **Redeem or release the code** reads `released (compensation)`, and the journey ends with **Outcome: unsubscribed**. The Code ledger shows the code released.

**What happened:**

- A 429 is a retryable error. The send Activity's retry policy retries after 1, 2 and 4 seconds, so there's no retry loop in the code. The activation Worker also sets a server-side cap of two Activity starts per second on its Task Queue, across every activation Worker.
- An unsubscribe is a business answer, so the provider raises a non-retryable error. The journey catches it and releases the code it reserved in the offers domain. That's the Saga pattern, written as an ordinary `try` and `except`.

**Code:** `src/domains/activation/activities.py` (the mock provider and its two switches), `src/domains/activation/workflows.py` (the retry policy), `src/domains/activation/worker.py` (the Task Queue cap), and the `except` around the send in `src/domains/journeys/workflows.py`.

**Read more:** [Saga pattern](https://docs.temporal.io/design-patterns/saga-pattern), [Retry policies](https://docs.temporal.io/encyclopedia/retry-policies), [Error handling in distributed systems](https://temporal.io/blog/error-handling-in-distributed-systems) (blog)

### Card 7: An agent picks the message

**Start from:** the split layout (click **Split into four** on card 3), and the model you want in the selector on card 7.

**Do:**

1. Click **Publish cart** on card 7.
1. After **Agent picks the next message** is done, click **Kill journeys**.
1. Click **Restart**, then **Customer clicks**.

**What you see:**

- The agent step reads the offer, the channel and the mode, for example `FREESHIP by sms (bedrock)`. Agent calls shows **1** model call. Provider calls shows the message the model wrote, with the real code.
- After the kill, the steps stay on screen, grayed out, under the note "The journeys Worker is down. This is the last known state; the journey waits in Temporal and nothing is lost."
- After the restart and the click, the journey ends redeemed. The click can take up to about 10 seconds to land while Temporal moves the journey off the stopped Worker. Agent calls still shows **1**.

**What happened:** the agent step is one Activity, `choose_next_message`, that runs a Strands agent. The model can choose only from the offer catalog in the shared contract, and code checks the answer; a rejected answer retries, up to three attempts. The answer is recorded in the journey's Event History. After the crash, the new Worker replays that history and reuses the answer, so the model isn't called again.

> **Different here:** kill only after the agent step is done. A kill during the model call retries the step after its 60-second timeout, and the model is called again. If all three attempts fail, the journey uses a safe default and the step reads `(fallback)`. The demo wraps the whole agent in one Activity; Temporal's Strands integration runs each model and tool call as its own Activity.

**Code:** `src/domains/journeys/agent.py` (the agent and `check()`), and the agent step in `src/domains/journeys/workflows.py`.

**Read more:** [Strands Agents integration](https://docs.temporal.io/develop/python/integrations/strands-agents), [Better together: the durability layer for your AWS agentic stack](https://temporal.io/blog/the-durability-layer-for-your-aws-agentic-stack) (blog), [AI framework integrations](https://temporal.io/blog/ai-framework-integrations) (blog)

## Deploy

### Card 8: Lambda and Kubernetes

**Do:** open the deploy files.

| Target | Files | What runs |
|---|---|---|
| Kubernetes | `deploy/k8s/Dockerfile`, `deploy/k8s/workers.yaml` | One image. A Deployment per domain, where `DOMAIN` picks what it serves: one domain, `all`, or a group such as `journeys,profile,offers`. Also a GPU pool Deployment for card 9 and a commented grouped Deployment. |
| AWS Lambda | `deploy/lambda/` | The activation send Workflow and Activity as a [Serverless Worker](https://docs.temporal.io/serverless-workers/aws-lambda), in [Public Preview](https://docs.temporal.io/evaluate/product-release-stages#public-preview). Also `event_starter.py`, which starts one journey per Kinesis record. See [deploy/lambda/README.md](deploy/lambda/README.md). |

**What you see:** the same packages and the same entry point as the dashboard's Workers. Only the deploy files differ.

**What happened:** a Worker is a process that polls Task Queues, so it runs wherever the code can reach Temporal. Kubernetes runs long-lived Workers. A Serverless Worker on Lambda is invoked by Temporal Cloud when its Task Queue has work.

> **Different here:** by default card 8 shows files only. To run the send on Lambda, use Temporal Cloud with a Namespace that has the `aws-lambda` compute provider, run `./deploy/lambda/deploy.sh all`, and set `ACTIVATION_ON_LAMBDA=1` in `.env`. Card 8 then shows **Send on Lambda** and **Publish order**, and Provider calls shows **Ran on AWS Lambda**.
>
> The Kubernetes files use a Namespace per domain and no name prefix, so they need their own Endpoints (`profile-endpoint` to the `profile` Namespace and Task Queue, and so on). The `mmd-` Endpoints from path 2 don't route to them.

![Where it runs on AWS.](docs/on-aws.svg)

**Read more:** [Worker deployments](https://docs.temporal.io/production-deployment/worker-deployments), [Serverless Workers on AWS Lambda](https://docs.temporal.io/serverless-workers/aws-lambda), [Introducing Temporal Serverless Workers](https://temporal.io/blog/introducing-temporal-serverless-workers-deploy-temporal-workers-to-aws-lambda) (blog)

### Card 9: A GPU Worker pool

**Do:**

1. Click **Publish with GPU step**.
1. Click **Start GPU pool**.
1. Click **Stop GPU pool** when done.

**What you see:**

- **Re-rank offers on the GPU pool** runs and reads "waiting for a GPU Worker". The `journeys-gpu` Task Queue has no Worker.
- After **Start GPU pool**, a **GPU pool** chip appears, and the step finishes about a second later with the top offer.

**What happened:** the journey sent one Activity to its own Task Queue, `journeys-gpu`. The task waited on the Temporal Service until a Worker for that queue started. In production, that Worker runs on GPU nodes, and only that step needs them.

> **Different here:** the re-rank is a stand-in for a ranking model: a rule and a 1-second pause, with no GPU used. In `deploy/k8s/workers.yaml`, the `journeys-gpu-worker` Deployment asks for a GPU node.

**Code:** `src/domains/journeys/gpu.py`, and the `task_queue=GPU_TASK_QUEUE` call in `src/domains/journeys/workflows.py`.

**Read more:** [Task routing](https://docs.temporal.io/task-routing), [Task Queues](https://docs.temporal.io/task-queue)

## What's different from production

The Temporal code is what you would deploy. The systems around it are stand-ins:

| In this demo | In production |
|---|---|
| A mock email and SMS provider, with switches for 429s and unsubscribes | The real provider |
| One local SQLite file; each domain writes only its own tables | A store per domain |
| The GPU re-rank step is a rule and a 1-second pause | A ranking model on GPU nodes |
| Workers are local processes the dashboard starts | Kubernetes Deployments or Serverless Workers |
| Events come from the dashboard or `scripts/publish.py` | A stream, such as Kinesis, through `deploy/lambda/event_starter.py` |

## Step through the code

**Live:** click **Stop all Workers** on the dashboard, so its Workers don't take the task. In PyCharm, debug `scripts/worker.py` with the parameters `--domain all` and the environment variable `TEMPORAL_DEBUG=1`, then publish an event.

> **Different here:** a live breakpoint still runs into the Workflow Task timeout (10 seconds by default). Pause longer and the task is retried. Replay has no such limit.

**Replay:** debug `scripts/replay.py` with an event ID from **Recent events** on the dashboard. It fetches the recorded Event History from Temporal and replays it in your process, with no Workflow Task timeout and no side effects.

```bash
uv run scripts/replay.py <event-id>                             # the journey
uv run scripts/replay.py profile-<event-id> --domain profile    # the profile handler Workflow
```

In PyCharm, set the interpreter to the repo's `.venv/bin/python3` and mark `src` as a Sources Root, so imports resolve in the editor.

## What's next

**Planned: local or remote binding per domain.** One setting would make a call to another domain either a Nexus Operation or an Activity on the caller's Worker, with no extra hop. The journey code would stay the same.

## Test

```bash
uv sync --extra dev
TEMPORAL_TARGET=local uv run pytest   # unit tests, plus end-to-end tests on a throwaway dev server
uv run scripts/smoke.py               # cards 2 to 7 and 9 through the running dashboard
```

The tests always run locally with the mock model; comment out any `NS_*` in `.env` first. `smoke.py` resets the demo and switches the model to `mock`; add `--model bedrock` to test the live model, or `--lambda` for card 8.

## License

MIT
