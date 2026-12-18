"""Connect to one domain's Namespace."""

from __future__ import annotations

import os

from temporalio.client import Client

from infra import config


def identity(role: str) -> str:
    return f"{role} (pid {os.getpid()})"


async def connect(domain: str, role: str = "client") -> Client:
    ns = config.DOMAINS[domain].namespace
    kwargs: dict = {"namespace": ns, "identity": identity(role)}
    if config.TEMPORAL_API_KEY:
        kwargs.update(api_key=config.TEMPORAL_API_KEY, tls=True)
    return await Client.connect(config.TEMPORAL_ADDRESS, **kwargs)
