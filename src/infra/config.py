"""One place for domain names, Namespaces, Task Queues and Nexus Endpoints.

TEMPORAL_TARGET picks where the demo runs, with no code change:

    local (default)  the dev server from scripts/dev-server.sh, one Namespace per domain
    cloud            Temporal Cloud, from the CLOUD_* settings in .env

On a shared Cloud Namespace, set NAME_PREFIX so this demo's Task Queues, Endpoints
and Workflow IDs don't collide with other apps (default "mmd-" for cloud).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Domain:
    name: str
    namespace: str
    task_queue: str
    endpoint: str  # Nexus Endpoint that routes to this domain ("" if nobody calls it)


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default).strip() or default


TARGET = _env("TEMPORAL_TARGET", "local").lower()
CLOUD = TARGET == "cloud"

if CLOUD:
    TEMPORAL_ADDRESS = _env("CLOUD_ADDRESS", "")
    TEMPORAL_API_KEY = os.environ.get("CLOUD_API_KEY", "").strip()
    TEMPORAL_UI = _env("CLOUD_UI", "https://cloud.temporal.io")
    _default_ns = _env("CLOUD_NAMESPACE", "")
    PREFIX = os.environ.get("NAME_PREFIX", "mmd-").strip()
    if not (TEMPORAL_ADDRESS and TEMPORAL_API_KEY and _default_ns):
        raise SystemExit(
            "TEMPORAL_TARGET=cloud needs CLOUD_ADDRESS, CLOUD_NAMESPACE and CLOUD_API_KEY in .env"
        )
else:
    TEMPORAL_ADDRESS = _env("TEMPORAL_ADDRESS", "localhost:7273")
    TEMPORAL_API_KEY = os.environ.get("TEMPORAL_API_KEY", "").strip()
    TEMPORAL_UI = _env("TEMPORAL_UI", "http://localhost:8273")
    _default_ns = ""
    PREFIX = os.environ.get("NAME_PREFIX", "").strip()


def _domain(name: str, called: bool) -> Domain:
    ns = _env(f"NS_{name.upper()}", _default_ns or name)
    endpoint = f"{PREFIX}{name}-endpoint" if called else ""
    return Domain(name, ns, f"{PREFIX}{name}", endpoint)


DOMAINS: dict[str, Domain] = {
    "journeys": _domain("journeys", called=False),
    "profile": _domain("profile", called=True),
    "offers": _domain("offers", called=True),
    "activation": _domain("activation", called=True),
}

# A separate Worker pool for one step (beat 9). Same Namespace as journeys.
GPU_TASK_QUEUE = f"{PREFIX}journeys-gpu"

# Beat 8 live: the activation Workflow and its Activity on a Serverless Worker (AWS Lambda).
# The Lambda function polls its own Task Queue in the activation Namespace, so the
# long-lived activation Workers keep their queue and their unversioned behavior.
ACTIVATION_LAMBDA_QUEUE = _env("ACTIVATION_LAMBDA_QUEUE", f"{PREFIX}activation-lambda")
# Set ACTIVATION_ON_LAMBDA=1 (Cloud only) once deploy/lambda/deploy.sh has run. It adds
# the beat 8 switch to the dashboard; the switch starts off.
ACTIVATION_ON_LAMBDA = CLOUD and _env("ACTIVATION_ON_LAMBDA", "0").lower() in ("1", "true", "yes")
LAMBDA_FUNCTION = _env("LAMBDA_FUNCTION", "mmd-activation-worker")

if CLOUD and not PREFIX and len({d.namespace for d in DOMAINS.values()}) == 1:
    raise SystemExit(
        "On a shared Cloud Namespace, NAME_PREFIX can't be empty: reset would match "
        "other apps' Task Queues. Keep the default mmd- or set NS_* per domain."
    )

DASHBOARD_PORT = int(_env("DASHBOARD_PORT", "8097"))
STORE_PATH = Path(_env("DEMO_STORE", str(ROOT / "run" / "demo.db")))

# Activation Task Queue rate cap, enforced by the server across all Workers.
ACTIVATION_RATE_PER_SECOND = float(_env("ACTIVATION_RATE_PER_SECOND", "2"))


def model_mode() -> str:
    """mock (default), bedrock or anthropic."""
    return _env("MODEL_MODE", "mock").lower()
