"""Create the three Nexus Endpoints for the current target. Safe to run twice.

An Endpoint maps a name to a target Namespace and Task Queue. Callers use the name
only.

    uv run scripts/setup.py                         # local dev server
    TEMPORAL_TARGET=cloud uv run scripts/setup.py   # Temporal Cloud, with tcld
    TEMPORAL_TARGET=cloud uv run scripts/setup.py --delete

On Temporal Cloud, Endpoints belong to the account, so creating them needs an
account-level identity. A Namespace API key gets PermissionDenied. Run `tcld login`
first and pass --login, or put a key with Endpoint rights in CLOUD_API_KEY. Each
Endpoint name carries NAME_PREFIX and allows only the journeys Namespace to call it.

    TEMPORAL_TARGET=cloud uv run scripts/setup.py --login
"""

import argparse
import json
import os
import subprocess

import _path  # noqa: F401

from infra import config, store

USE_LOGIN = False  # set by --login: use your `tcld login` session instead of the API key


def _tcld(*args: str) -> str:
    env = dict(os.environ)
    env.pop("TEMPORAL_CLOUD_API_KEY", None)
    if not USE_LOGIN:
        env["TEMPORAL_CLOUD_API_KEY"] = config.TEMPORAL_API_KEY  # read by tcld; not in argv
    out = subprocess.run(
        ["tcld", *args],
        env=env,
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        raise SystemExit(f"tcld {' '.join(args[:3])} failed: {out.stderr.strip()[:300]}")
    return out.stdout


def existing() -> set[str]:
    if config.CLOUD:
        data = json.loads(_tcld("nexus", "endpoint", "list") or "{}")
        eps = data.get("endpoints", []) if isinstance(data, dict) else data
        return {e["spec"]["name"] for e in eps}
    out = subprocess.run(
        [
            "temporal",
            "operator",
            "nexus",
            "endpoint",
            "list",
            "--address",
            config.TEMPORAL_ADDRESS,
            "-o",
            "json",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return {e["spec"]["name"] for e in (json.loads(out) if out.strip() else [])}


def create(d: config.Domain) -> None:
    caller = config.DOMAINS["journeys"].namespace
    if config.CLOUD:
        _tcld(
            "nexus",
            "endpoint",
            "create",
            "--name",
            d.endpoint,
            "--target-namespace",
            d.namespace,
            "--target-task-queue",
            d.task_queue,
            "--allow-namespace",
            caller,
            "--description",
            "Modular monolith demo",
        )
    else:
        subprocess.run(
            [
                "temporal",
                "operator",
                "nexus",
                "endpoint",
                "create",
                "--address",
                config.TEMPORAL_ADDRESS,
                "--name",
                d.endpoint,
                "--target-namespace",
                d.namespace,
                "--target-task-queue",
                d.task_queue,
            ],
            check=True,
            capture_output=True,
        )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--delete", action="store_true", help="delete this demo's Endpoints")
    p.add_argument(
        "--login",
        action="store_true",
        help="cloud: use your `tcld login` session (Endpoints need account-level access)",
    )
    a = p.parse_args()
    global USE_LOGIN
    USE_LOGIN = a.login
    store.init()
    have = existing()
    print(f"Target: {config.TARGET}")
    for d in config.DOMAINS.values():
        if not d.endpoint:
            continue
        if a.delete:
            if d.endpoint in have:
                if config.CLOUD:
                    _tcld("nexus", "endpoint", "delete", "--name", d.endpoint)
                else:
                    subprocess.run(
                        [
                            "temporal",
                            "operator",
                            "nexus",
                            "endpoint",
                            "delete",
                            "--address",
                            config.TEMPORAL_ADDRESS,
                            "--name",
                            d.endpoint,
                            "--yes",
                        ],
                        check=True,
                        capture_output=True,
                    )
                print(f"endpoint {d.endpoint}: deleted")
            continue
        if d.endpoint in have:
            print(f"endpoint {d.endpoint}: exists")
            continue
        create(d)
        print(f"endpoint {d.endpoint}: created, routes to {d.namespace} / {d.task_queue}")


if __name__ == "__main__":
    main()
