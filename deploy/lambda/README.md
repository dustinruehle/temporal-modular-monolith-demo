# Lambda deploy files

| File | What it runs | Trigger |
|---|---|---|
| `lambda_function.py` | The activation send Workflow and its Activity as a Serverless Worker | Temporal Cloud invokes it when its Task Queue has work |
| `deploy.sh` | Packages and deploys the function, and wires it to Temporal Cloud | You run it |
| `event_starter.py` | The event starter: one journey per Kinesis record | A Kinesis event source mapping |

Serverless Workers on AWS Lambda are in [Public Preview](https://docs.temporal.io/evaluate/product-release-stages#public-preview). They need Temporal Cloud with an AWS-hosted Namespace that has the `aws-lambda` compute provider enabled. The steps follow the [deployment guide](https://docs.temporal.io/production-deployment/worker-deployments/serverless-workers/aws-lambda).

## What runs where

The activation domain receives its work as a Nexus Operation. The guide describes invocation for Workflow and Activity Tasks and doesn't cover Nexus Tasks, so this demo keeps the Nexus handler on the long-lived activation Worker and moves only the durable work to Lambda:

| Piece | Runs on | Task Queue |
|---|---|---|
| `ActivationService` Nexus handler | The long-lived activation Worker (`scripts/worker.py`, or Kubernetes) | `mmd-activation` |
| `SendMessageWorkflow` and `send_message` | The Lambda function | `mmd-activation-lambda` |

With the beat 8 switch on, the handler starts `SendMessageWorkflow` on `mmd-activation-lambda` instead of its own Task Queue. The journey doesn't change: it calls the same Nexus Operation through the same Endpoint.

The Lambda Task Queue is separate because Serverless Workers require [Worker Versioning](https://docs.temporal.io/worker-versioning). Setting a current version on `mmd-activation` would route that queue's Workflows to the versioned Lambda Worker, away from the unversioned long-lived Workers that the other beats use.

## Deploy

You need the AWS CLI with credentials that can create Lambda functions, IAM roles, CloudFormation stacks and Secrets Manager secrets, the [Temporal CLI](https://docs.temporal.io/cli) 1.10 or later, and `uv`. `deploy.sh` reads `CLOUD_ADDRESS`, `CLOUD_NAMESPACE`, `CLOUD_API_KEY` and `AWS_REGION` from `.env` and never prints the key.

```bash
./deploy/lambda/deploy.sh all
```

| Step | Command | What it does |
|---|---|---|
| 1 | `deploy.sh package` | Builds `run/lambda-build/function.zip` for Lambda's Linux arm64 and Python 3.12: `temporalio`, `nexus-rpc`, `python-dotenv` and the activation package. |
| 2 | `deploy.sh secret` | Stores the API key in Secrets Manager as `mmd-demo/temporal-api-key`, and adds a random `LAMBDA_EXTERNAL_ID` to `.env`. |
| 3 | `deploy.sh exec-role` | Creates the execution role `mmd-activation-worker-exec`: CloudWatch Logs, and read access to that one secret. |
| 4 | `deploy.sh function` | Creates or updates `mmd-activation-worker` (arm64, 512 MB, timeout 300 s) and publishes a numbered Lambda version. |
| 5 | `deploy.sh invoke-role` | Creates the CloudFormation stack `temporal-lambda-invoke-mmd` from the guide's template: the role Temporal Cloud assumes, with your External ID, to invoke the function. |
| 6 | `deploy.sh wire` | Creates the Worker Deployment `mmd-activation`, version `v1`, with the `aws-lambda` compute provider pointing at the published Lambda version, then sets it current. |

The function's settings:

| Variable | Value |
|---|---|
| `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE` | From `CLOUD_ADDRESS` and `CLOUD_NAMESPACE` |
| `TEMPORAL_EXT_AWS_SECRETS_MANAGER_API_KEY_ID` | `mmd-demo/temporal-api-key`. The SDK fetches the key at startup. |
| `TEMPORAL_DEPLOYMENT_NAME`, `TEMPORAL_BUILD_ID` | `mmd-activation` and `v1`. They must match the Worker Deployment Version. |
| `NAME_PREFIX` | `mmd-`, so the Task Queue is `mmd-activation-lambda` |
| `DEMO_STORE` | `/tmp/demo.db`. Only `/tmp` is writable on Lambda. |
| `TEMPORAL_TARGET` | Not set. The SDK's Lambda integration reads the connection settings above. |

Notes from the guide that apply here:

- A version created with the CLI isn't current until you run `set-current-version`. Without it, Temporal Cloud doesn't route Tasks to the version and doesn't invoke the function. `deploy.sh wire` does both.
- Point the version at a published Lambda version (`...:function:mmd-activation-worker:1`), not `$LATEST`. To ship new code, run `deploy.sh package function` with a new `TEMPORAL_BUILD_ID`, then `deploy.sh wire`.
- Don't invoke the function yourself before `wire`. A Worker that polls first registers the version without a compute provider.
- The Lambda Task Queue has no rate cap. If you add one, set `--scale-up-dispatch-rate-epsilon` on the compute configuration, as the guide's section on rate-limited Task Queues describes.

## Run beat 8 live

```bash
TEMPORAL_TARGET=cloud ACTIVATION_ON_LAMBDA=1 uv run scripts/dashboard.py
```

`ACTIVATION_ON_LAMBDA=1` adds a **Send on Lambda** switch to beat 8. It starts off, and **Reset demo** turns it off, so beats 2 to 7 and 9 run as before. Turn it on, then publish an order:

- The **send** step waits while Temporal Cloud invokes the function, then shows `AWS Lambda mmd-activation-worker (request ...)`.
- The activation panel shows the Worker identity (`<request id>@<function ARN>`), the version `mmd-activation/v1`, and how long the first Task waited. The dashboard reads these from the send Workflow's Event History.
- The Workers panel shows `mmd-activation-lambda` with a poller only while an invocation runs.

To check it before a call, with the dashboard running:

```bash
uv run scripts/smoke.py --lambda-only     # beat 8 live only
uv run scripts/smoke.py --lambda          # every beat, plus beat 8 live
```

To watch the function's logs, run `./deploy/lambda/deploy.sh logs`.

### What to expect

- **Cold start.** The first send waits for Temporal Cloud to invoke the function, for Lambda to start the runtime, and for the Worker to fetch the key and connect: a few seconds.
- **Warm Worker.** Each invocation polls until about 7 seconds before the function timeout (300 s), then shuts down. A send in that window runs at once, on the same request ID.
- **No Queries to the send Workflow.** A Query needs a running Worker, so a Query to a Workflow whose Worker runs only on Lambda makes Temporal Cloud invoke the function again. The dashboard reads the send Workflow's Event History instead.
- **Beat 6 switches don't reach Lambda.** The throttle and unsubscribe switches live in the local demo store. Run beat 6 with **Send on Lambda** off.

## Remove it

```bash
./deploy/lambda/deploy.sh teardown
```

This sets the Worker Deployment back to unversioned, deletes the version and the deployment, the CloudFormation stack and its role, the function and its log group, the execution role, and the secret.

## Event starter

`event_starter.py` connects with the same settings as the Workers: `TEMPORAL_ADDRESS`, `TEMPORAL_API_KEY` and `NS_JOURNEYS`, or `TEMPORAL_TARGET=cloud` with the `CLOUD_*` settings and `NAME_PREFIX`. A redelivered record finds the Workflow ID taken and is refused while the Namespace keeps the earlier run (its retention period). A record that fails to parse raises, and Lambda retries the whole batch, which blocks the shard until the record expires. In production, set `BisectBatchOnFunctionError` and an on-failure destination on the event source mapping, or skip and log bad records.

The local mock provider and the SQLite store are stand-ins. In AWS, `send_message` calls your email and SMS provider and each domain uses its own store.
