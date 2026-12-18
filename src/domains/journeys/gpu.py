"""Beat 9: one step on its own Worker pool (a GPU node group in production)."""

from __future__ import annotations

import asyncio

from temporalio import activity

from contracts.models import AgentInput, Offer
from infra import store


@activity.defn
async def rerank_offers(inp: AgentInput) -> list[Offer]:
    """Stand-in for a ranking model on GPU nodes: a rule and a short pause, no GPU used.

    Replace the body with your model call; the routing (its own Task Queue) stays the same.
    """
    await asyncio.sleep(1)
    seg = set(inp.profile.segments)

    def score(o: Offer) -> int:
        return {
            "FREESHIP": 3 if "cart_abandoner" in seg else 0,
            "EARLYDROP": 3 if "high_value" in seg else 1,
            "TENOFF": 2 if "first_order" in seg else 0,
            "BUNDLE15": 2 if "repeat_buyer" in seg else 0,
        }.get(o.offer_id, 0)

    activity.logger.info("re-ranked on %s", store.worker_tag())
    return sorted(inp.offers, key=score, reverse=True)
