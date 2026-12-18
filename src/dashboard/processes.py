"""Start and stop Worker processes for the demo, so every beat is one click.

Each process runs scripts/worker.py with a --domain flag, exactly what you'd type
in a terminal. "Crash" sends SIGKILL to simulate a node dying mid-step.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

from infra import config

SPLIT_ROLES = ["journeys", "profile", "offers", "activation"]
# Example grouping: three chatty domains share a process; activation runs on its own.
GROUP_ROLES = ["journeys,profile,offers", "activation"]


class ProcessManager:
    def __init__(self) -> None:
        self.procs: dict[str, subprocess.Popen] = {}
        self.started: dict[str, float] = {}
        # pids of Workers this dashboard stopped or replaced. Temporal keeps listing a
        # poller for up to a minute after its process ends; the dashboard hides these.
        self.retired: set[int] = set()

    def _alive(self, role: str) -> bool:
        p = self.procs.get(role)
        return p is not None and p.poll() is None

    def running(self, role: str) -> bool:
        return self._alive(role)

    def start(self, role: str) -> None:
        if self._alive(role):
            return
        if role in self.procs:
            self.retired.add(self.procs[role].pid)
        log = open(config.ROOT / "run" / f"worker-{role}.log", "ab")
        self.procs[role] = subprocess.Popen(
            [sys.executable, str(config.ROOT / "scripts" / "worker.py"), "--domain", role],
            cwd=config.ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        self.retired.discard(self.procs[role].pid)  # the OS can reuse a pid
        self.started[role] = time.time()

    def stop(self, role: str, crash: bool = False) -> None:
        p = self.procs.get(role)
        if p is None or p.poll() is not None:
            return
        p.send_signal(signal.SIGKILL if crash else signal.SIGTERM)
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
        self.retired.add(p.pid)

    def stop_all(self) -> None:
        for role in list(self.procs):
            self.stop(role)

    def forget_stopped(self) -> None:
        for role in [r for r, p in self.procs.items() if p.poll() is not None]:
            self.retired.add(self.procs[role].pid)
            del self.procs[role]

    def dead_pids(self) -> set[int]:
        """Every Worker pid this dashboard started that is no longer running."""
        return self.retired | {p.pid for p in self.procs.values() if p.poll() is not None}

    def monolith(self) -> None:
        self.stop_all()
        self.forget_stopped()
        self.start("all")

    def split(self) -> None:
        self.stop_all()
        self.forget_stopped()
        for role in SPLIT_ROLES:
            self.start(role)

    def group(self) -> None:
        self.stop_all()
        self.forget_stopped()
        for role in GROUP_ROLES:
            self.start(role)

    def snapshot(self) -> list[dict]:
        out = []
        for role, p in self.procs.items():
            alive = p.poll() is None
            out.append(
                {
                    "role": role,
                    "pid": p.pid,
                    "alive": alive,
                    "exit": None if alive else p.returncode,
                    "uptime": round(time.time() - self.started[role]) if alive else 0,
                }
            )
        order = ["all", *GROUP_ROLES[:1], *SPLIT_ROLES, "gpu"]
        return sorted(out, key=lambda r: order.index(r["role"]) if r["role"] in order else 99)
