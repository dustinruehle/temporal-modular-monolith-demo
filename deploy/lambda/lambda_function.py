"""The activation domain's send Workflow and Activity as a Serverless Worker on AWS
Lambda (Public Preview).

Same package, same Workflow and Activity as `scripts/worker.py --domain activation`:
the handler reuses activation.lambda_worker_options(). Temporal Cloud invokes this
function when the Lambda Task Queue has work and no Worker is polling. Each
invocation connects, polls until shortly before the function timeout, then shuts down.

Settings (Lambda environment variables):
    TEMPORAL_ADDRESS, TEMPORAL_NAMESPACE   the activation Namespace
    TEMPORAL_EXT_AWS_SECRETS_MANAGER_API_KEY_ID   the Secrets Manager secret with the API key
    TEMPORAL_DEPLOYMENT_NAME, TEMPORAL_BUILD_ID   must match the Worker Deployment Version
    NAME_PREFIX                            same prefix as the other Workers (mmd- on Cloud)
    DEMO_STORE=/tmp/demo.db                only /tmp is writable on Lambda
"""

import logging
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from temporalio.common import VersioningBehavior, WorkerDeploymentVersion
from temporalio.contrib.aws.lambda_worker import LambdaWorkerConfig, run_worker
from temporalio.worker import WorkerDeploymentConfig

from domains.activation.worker import lambda_worker_options

logging.getLogger().setLevel(logging.INFO)
log = logging.getLogger("activation-lambda")

VERSION = WorkerDeploymentVersion(
    deployment_name=os.environ.get("TEMPORAL_DEPLOYMENT_NAME", "mmd-activation"),
    build_id=os.environ.get("TEMPORAL_BUILD_ID", "v1"),
)


def configure(config: LambdaWorkerConfig) -> None:
    config.worker_config.update(lambda_worker_options())
    # Serverless Workers require Worker Versioning, so every Workflow needs a behavior.
    config.worker_config["deployment_config"] = WorkerDeploymentConfig(
        version=VERSION,
        use_worker_versioning=True,
        default_versioning_behavior=VersioningBehavior.PINNED,
    )


_run = run_worker(VERSION, configure)
_cold = True


def lambda_handler(event, context):
    global _cold
    start, cold, _cold = time.time(), _cold, False
    request = context.aws_request_id[:8]
    # Shown in the journey's send step, so the dashboard can show where the send ran.
    os.environ["DEMO_RAN_ON"] = f"AWS Lambda {context.function_name} (request {request})"
    os.environ["DEMO_WORKER_TAG"] = f"lambda {context.function_name}, request {request}"
    log.info(
        "invocation %s: %s start, polling %s as %s/%s",
        request,
        "cold" if cold else "warm",
        lambda_worker_options()["task_queue"],
        VERSION.deployment_name,
        VERSION.build_id,
    )
    try:
        return _run(event, context)
    finally:
        log.info("invocation %s: Worker stopped after %.1f s", request, time.time() - start)
