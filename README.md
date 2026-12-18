# One repo, explicit boundaries, your choice of deployment

A Temporal demo in Python. One code base holds four business domains of a marketing platform: journeys, profile, offers and activation. The domains call each other only through typed [Nexus](https://docs.temporal.io/nexus) contracts, so the same code runs as one process, as a few grouped processes, or as one process per domain. Only a flag changes.

**Where it runs:** Python Worker processes on a laptop, started by a local dashboard, connected to a local Temporal dev server or to Temporal Cloud. The agent step calls a live model (Amazon Bedrock or Anthropic) or a mock. [deploy/](deploy/) holds Kubernetes and AWS Lambda files for the same Workers.

![Three steps: draw the boundaries, keep remote calls visible, choose the deployment. Under all three, Temporal keeps the state, retries, timers and recovery.](docs/three-steps.svg)

The demo has three steps:

1. [Draw the boundaries](#step-1-draw-the-boundaries): one repo, four domain folders, one contract per domain.
1. [Keep remote calls visible](#step-2-keep-remote-calls-visible): a call to another domain looks different in code from a call inside a domain.
1. [Choose the deployment](#step-3-choose-the-deployment): one process, grouped, or split, changed later without changing the code.

Lines marked **Different here** call out where a run path, the target or the demo itself works differently. The [companion guide](docs/guide.md) goes deeper, with sequence and component diagrams.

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

## The journey

A customer event, an order or an abandoned cart, starts one journey: `CustomerEventWorkflow` in `src/domains/journeys/workflows.py`. The dashboard shows its eight steps.

![The journey: eight steps across four domains. Steps 2, 5, 6 and 8 are Nexus calls to another domain.](docs/journey-flow.svg)

## Step 1: Draw the boundaries

**Open:** `src/contracts/services.py` (one Nexus Service per domain) and `src/domains/` (one folder per domain).

```
src/
  contracts/        data types, the offer catalog, the Nexus Service definitions
  domains/
    journeys/       CustomerEventWorkflow, the agent step, the GPU step
    profile/        profile and segments, the ProfileService handler
    offers/         the promo code ledger, the OffersService handler
    activation/     provider calls, the ActivationService handler
  infra/            settings, connections, the Worker runner (--domain), the demo store
  dashboard/        the scenario dashboard
```

**Look for:** the journey reaches other domains only through `src/contracts/`, never through another domain's code. It knows a contract and an Endpoint name, not where the other domain runs.

**Why it matters:** the contract is the boundary. A domain can change its code, its process or its Namespace, and the caller doesn't change.

![Boundaries: the journeys folder, and three domain folders that each expose a Nexus Service as a port.](docs/boundaries.svg)

**Docs:** [Nexus: when to use it](https://docs.temporal.io/evaluate/features/nexus)

## Step 2: Keep remote calls visible

**Click:** card 2, **Start one process**, then **Publish order**. In a few seconds every step through the send is done or skipped, and the wait is running. Click **Customer clicks** in the Current journey header to redeem the code, or let the 45-second timer release it.

**Look for:** the four store panels (Customer 360, Agent calls, Code ledger, Provider calls) fill in for one event. Click **Open in Web UI**: the journey's Event History shows each call to another domain as a Nexus Operation.

**Open:** `src/domains/journeys/workflows.py`. The two kinds of call look different:

```python
# Another domain: a Nexus Operation, with its own timeout and its own history
profile = await profile_svc.execute_operation(
    ProfileService.update_profile, ..., schedule_to_close_timeout=NEXUS_TIMEOUT
)

# Inside the journeys domain: an Activity
choice = await workflow.execute_activity(choose_next_message, ...)
```

**Why it matters:** even with every domain in one process, each call to another domain goes through Temporal as a Nexus Operation. The code never pretends a remote call is local.

**Docs:** [Python Nexus guide](https://docs.temporal.io/develop/python/nexus/feature-guide)

## Step 3: Choose the deployment

**Click:** card 3, **Split into four**, then **Publish order**. The same journey runs, now across four processes.

**Look for:** the Worker processes panel, and which process polls each Task Queue.

**Break it (card 4):** with the four processes still running, turn on **Slow profile step**, click **Publish order**, and while **Profile and segments** runs, click **Kill profile**. The step waits. Click **Restart profile**: the step resumes from its last heartbeat. Customer 360 shows **Profile writes for this event: 1** and **Segment attempts: 2**. No recovery code ran. Turn **Slow profile step** off afterward.

> **Different here:** **Kill profile** needs the split layout. In the other layouts profile shares a process, and the dashboard refuses the kill.

**Group (card 3):** click **Group three + one** and publish again. Journeys, profile and offers now share one process; activation runs alone.

| Layout | Command | Processes |
|---|---|---|
| One process | `uv run scripts/worker.py --domain all` | 1 |
| Grouped | `--domain journeys,profile,offers` and `--domain activation` | 2 |
| Split | `--domain journeys`, `--domain profile`, `--domain offers`, `--domain activation` | 4 |

> **Different here:** grouping saves processes, not calls. In all three layouts, calls between domains go through Nexus.

**Open:** `src/infra/workers.py` (the `--domain` flag) and `deploy/k8s/workers.yaml` (a Deployment per domain, a GPU pool, and a commented grouped Deployment; see [Deploy](#deploy)).

**Docs:** [Workers](https://docs.temporal.io/workers), [Task Queues](https://docs.temporal.io/task-queue)

## Before you split

Remote calls aren't local calls. Read this before moving a domain into its own process.

| Concern | What's true | What to do | Docs |
|---|---|---|---|
| Latency | Every call between domains is a round trip through Temporal, even inside one process. | For a chatty pair, merge them into one domain. | [Nexus](https://docs.temporal.io/evaluate/features/nexus) |
| Partial failure | A domain can be down while the others run. | The caller waits up to its timeout instead of failing. Pick each timeout on purpose. | [Operation timeouts](https://docs.temporal.io/nexus/operations#schedule-to-close-timeout) |
| Contract changes | Running journeys still expect the old contract. | Version the contract: keep handlers accepting the old shape until running journeys finish. Worker Versioning with the Pinned behavior keeps running journeys on the code they started with. | [Worker Versioning](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning) |

## More to try

Each card leaves its switch on. Click **Reset demo** between cards.

| Card | Click | What it shows |
|---|---|---|
| 5 | **Publish order** (card 2), then **Redeliver last event** | The second start is refused because the Workflow ID is the event ID. One event, one journey, no dedupe table. |
| 6 | **Throttle next 3 sends**, **Publish cart**; then **Unsubscribe**, **Publish cart** | The provider returns 429s and the send retries with backoff. On unsubscribe, the journey releases the reserved code (a Saga). |
| 7 | **Split into four**, **Publish cart**, **Kill journeys** after the agent answers, **Restart** | The agent's answer is in the Event History, so the model isn't called again after the crash. |
| 9 | **Publish with GPU step**, then **Start GPU pool** | One step routed to its own Task Queue waits until a Worker for that pool starts. |

> **Different here:** dedupe holds while the Namespace keeps the earlier run, its retention period. An event redelivered after that starts a new journey.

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

PyCharm setup and more detail: [Step through the code](docs/guide.md#step-through-the-code).

## Deploy

| Target | Files | Notes |
|---|---|---|
| Kubernetes | `deploy/k8s/` | One image. `DOMAIN` picks what each Deployment serves: one domain, `all`, or a group such as `journeys,profile,offers`. |
| AWS Lambda | `deploy/lambda/` | The activation send Workflow and Activity as a [Serverless Worker](https://docs.temporal.io/serverless-workers), in [Public Preview](https://docs.temporal.io/evaluate/product-release-stages#public-preview). See [deploy/lambda/README.md](deploy/lambda/README.md). |

> **Different here:** the Kubernetes files use a Namespace per domain and no name prefix, so they need their own Endpoints (`profile-endpoint` to the `profile` Namespace and Task Queue, and so on). The `mmd-` Endpoints from path 2 don't route to them.
>
> Card 8 shows the deploy files only. Running it live on Lambda needs a Temporal Cloud Namespace with the `aws-lambda` compute provider, then `./deploy/lambda/deploy.sh all` and `ACTIVATION_ON_LAMBDA=1`.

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
