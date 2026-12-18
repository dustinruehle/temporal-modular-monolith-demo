"""Step through a finished or running Workflow in your debugger, with no server timeouts.

Fetches the Workflow's Event History from Temporal and replays it in this process.
Set a breakpoint in the Workflow code (for example src/domains/journeys/workflows.py),
then run this script under the debugger:

    uv run scripts/replay.py <workflow-id>                    # a journey
    uv run scripts/replay.py <workflow-id> --domain profile   # a handler Workflow

Replay runs the Workflow code against the recorded results. Activities and Nexus
Operations don't run again, so nothing is written twice.
"""

import argparse
import asyncio

import _path  # noqa: F401
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner

from domains.activation.workflows import SendMessageWorkflow
from domains.journeys.workflows import CustomerEventWorkflow
from domains.offers.workflows import ReserveCodeWorkflow, SettleCodeWorkflow
from domains.profile.workflows import ProfileUpdateWorkflow
from infra import clients, config

WORKFLOWS = [
    CustomerEventWorkflow,
    ProfileUpdateWorkflow,
    ReserveCodeWorkflow,
    SettleCodeWorkflow,
    SendMessageWorkflow,
]


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workflow_id")
    parser.add_argument("--domain", default="journeys", choices=sorted(config.DOMAINS))
    args = parser.parse_args()

    client = await clients.connect(args.domain, role="replay")
    history = await client.get_workflow_handle(args.workflow_id).fetch_history()
    replayer = Replayer(
        workflows=WORKFLOWS,
        # No sandbox and no deadlock detector, so IDE breakpoints stop in Workflow code.
        workflow_runner=UnsandboxedWorkflowRunner(),
        debug_mode=True,
    )
    await replayer.replay_workflow(history)
    print(f"Replayed {args.workflow_id}: {len(history.events)} events, no non-determinism.")


if __name__ == "__main__":
    asyncio.run(main())
