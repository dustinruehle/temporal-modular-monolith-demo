"""Run every beat through the dashboard API and check the results.

Needs the dev server (scripts/dev-server.sh), the Endpoints (scripts/setup.py) and
the dashboard (scripts/dashboard.py) running. It resets the demo first.

    uv run scripts/smoke.py                 # mock model
    uv run scripts/smoke.py --model bedrock # beat 7 against Bedrock
    uv run scripts/smoke.py --lambda        # also beat 8 live on AWS Lambda (Cloud only)
    uv run scripts/smoke.py --lambda-only   # beat 8 live only, as a pre-call check
"""

from __future__ import annotations

import argparse
import os
import sys
import time

import httpx

# The dashboard to drive: DASHBOARD_URL, else DASHBOARD_PORT on localhost (default 8097).
BASE = os.environ.get("DASHBOARD_URL") or (
    f"http://127.0.0.1:{os.environ.get('DASHBOARD_PORT', '8097')}"
)
http = httpx.Client(base_url=BASE, timeout=30)


def post(path: str, body: dict | None = None) -> dict:
    r = http.post(path, json=body or {})
    r.raise_for_status()
    return r.json()


def state() -> dict:
    return http.get("/api/state").raise_for_status().json()


def run_of(event_id: str) -> dict | None:
    return next((r for r in state()["runs"] if r["id"] == event_id), None)


def step(event_id: str, key: str) -> dict:
    r = run_of(event_id)
    if not r or not r["progress"]:
        return {}
    return next(s for s in r["progress"]["steps"] if s["key"] == key)


def wait_for(cond, what: str, timeout: float = 60) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            if cond():
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise AssertionError(f"timed out waiting for: {what}")


def stores(event_id: str) -> dict:
    s = state()["stores"]
    return {k: [row for row in v if row.get("event_id") == event_id] for k, v in s.items()}


def publish(kind="order", customer="C-1001", gpu=False, wait=45) -> str:
    return post("/api/publish", {"kind": kind, "customer": customer, "gpu": gpu, "wait": wait})[
        "event"
    ]["event_id"]


def ok(msg: str) -> None:
    print(f"  ok  {msg}")


def beat8_lambda() -> None:
    print("Beat 8 live: the send runs on a Serverless Worker on AWS Lambda")
    lam = state()["lambda"]
    assert lam["available"], "start the dashboard with TEMPORAL_TARGET=cloud ACTIVATION_ON_LAMBDA=1"
    if not state()["processes"]:
        post("/api/workers", {"action": "monolith"})
    post("/api/toggle", {"name": "activation_on_lambda", "value": True})
    try:
        t0 = time.time()
        eid = publish(customer="C-1001")
        wait_for(lambda: step(eid, "send")["status"] == "done", "send runs on Lambda", 180)
        took = time.time() - t0
        detail = step(eid, "send")["detail"]
        assert "AWS Lambda" in detail, detail
        wait_for(lambda: (run_of(eid)["lambda"] or {}).get("identity"), "Event History proof", 30)
        proof = run_of(eid)["lambda"]
        assert proof["on_lambda"] and ":function:" in proof["identity"], proof
        assert proof["task_queue"] == lam["task_queue"], proof
    finally:
        post("/api/toggle", {"name": "activation_on_lambda", "value": False})
    ok(
        f"{eid}: {detail}; Worker {proof['identity']} ({proof.get('version', '?')}); "
        f"first task {proof['first_task']} s after start, send {proof['total']} s, "
        f"publish to send done {took:.1f} s"
    )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="mock", choices=["mock", "bedrock", "anthropic"])
    p.add_argument("--lambda", dest="lambda_", action="store_true", help="also run beat 8 live")
    p.add_argument("--lambda-only", action="store_true", help="run only beat 8 live")
    a = p.parse_args()

    if a.lambda_only:
        post("/api/reset")
        beat8_lambda()
        post("/api/reset")
        print("Beat 8 live passed.")
        return 0

    post("/api/reset")
    post("/api/toggle", {"name": "model_mode", "value": a.model})

    print("Beat 2: one process")
    post("/api/workers", {"action": "monolith"})
    eid = publish()
    wait_for(lambda: step(eid, "wait")["status"] == "running", "journey reaches the wait step")
    s = stores(eid)
    assert len([w for w in s["profile_writes"] if w["step"] == "upsert"]) == 1
    assert len(s["codes"]) == 1 and s["codes"][0]["status"] == "reserved"
    assert [m["status"] for m in s["messages"]] == ["sent"]
    assert all("monolith" in m["worker"] for m in s["messages"])
    post("/api/click", {"event_id": eid})
    wait_for(lambda: run_of(eid)["progress"]["outcome"] == "redeemed", "click redeems the code")
    ok(f"{eid}: profile, ledger and message written by one process; click redeemed the code")

    print("Beat 3: four Workers")
    post("/api/workers", {"action": "split"})
    eid = publish(customer="C-1002")
    wait_for(lambda: step(eid, "wait")["status"] == "running", "journey reaches the wait step")
    s = stores(eid)
    assert "activation worker" in s["messages"][0]["worker"], s["messages"]
    assert "offers worker" in s["codes"][0]["worker"], s["codes"]
    ok(f"{eid}: same steps, now written by the offers and activation Worker processes")

    print("Beat 4: kill the profile Worker mid-step")
    post("/api/toggle", {"name": "profile_slow_seconds", "value": 8})
    eid = publish(customer="C-1003")
    wait_for(lambda: step(eid, "profile")["status"] == "running", "profile step running")
    wait_for(
        lambda: any(w["step"] == "upsert" for w in stores(eid)["profile_writes"]),
        "profile upsert finished",
    )
    time.sleep(2)
    post("/api/workers", {"action": "crash", "role": "profile"})
    time.sleep(2)
    post("/api/workers", {"action": "start", "role": "profile"})
    wait_for(lambda: step(eid, "profile")["status"] == "done", "profile step resumes", 60)
    pw = stores(eid)["profile_writes"]
    upserts = [w for w in pw if w["step"] == "upsert"]
    segs = [w for w in pw if w["step"] == "segments"]
    assert len(upserts) == 1, pw
    assert segs and segs[-1]["attempt"] >= 2, pw
    post("/api/toggle", {"name": "profile_slow_seconds", "value": 0})
    wait_for(lambda: step(eid, "wait")["status"] == "running", "journey reaches the wait step", 90)
    ok(f"{eid}: profile written once; the segment step retried (attempt {segs[-1]['attempt']})")

    print("Beat 5: duplicate event")
    res = post("/api/redeliver")
    assert res["started"] is False, res
    assert len([m for m in stores(eid)["messages"] if m["status"] == "sent"]) <= 1
    ok(f"{eid}: second start refused")

    print("Beat 6: throttle, then unsubscribe")
    post("/api/toggle", {"name": "provider_throttle", "value": 2})
    eid = publish("abandoned_cart")
    wait_for(lambda: step(eid, "send")["status"] == "done", "send succeeds after retries", 90)
    statuses = [m["status"] for m in stores(eid)["messages"]]
    assert statuses.count("throttled (429)") == 2 and statuses.count("sent") == 1, statuses
    ok(f"{eid}: two 429s, then sent on attempt 3")
    post("/api/toggle", {"name": "provider_unsubscribe", "value": True})
    eid = publish("abandoned_cart", "C-1002")
    wait_for(lambda: run_of(eid)["progress"]["outcome"] == "unsubscribed", "unsubscribe outcome")
    code = stores(eid)["codes"][0]
    assert code["status"] == "released" and code["reason"] == "unsubscribed", code
    post("/api/toggle", {"name": "provider_unsubscribe", "value": False})
    ok(f"{eid}: unsubscribed; code {code['code']} released by the Saga")

    print(f"Beat 7: agent ({a.model}), journeys Worker killed after it answers")
    eid = publish("abandoned_cart", "C-1003")
    wait_for(lambda: step(eid, "wait")["status"] == "running", "journey reaches the wait step", 90)
    calls_before = len(stores(eid)["agent_calls"])
    post("/api/workers", {"action": "crash", "role": "journeys"})
    time.sleep(2)
    post("/api/workers", {"action": "start", "role": "journeys"})
    time.sleep(3)
    post("/api/click", {"event_id": eid})
    wait_for(lambda: run_of(eid)["progress"]["outcome"] == "redeemed", "journey completes", 60)
    calls_after = len(stores(eid)["agent_calls"])
    assert calls_after == calls_before, (calls_before, calls_after)
    detail = step(eid, "agent")["detail"]
    ok(f"{eid}: {detail}; model calls {calls_after}, unchanged after the crash")

    if a.lambda_:
        beat8_lambda()

    print("Beat 9: GPU pool")
    eid = publish(gpu=True)
    wait_for(lambda: step(eid, "rerank")["status"] == "running", "re-rank waits for a GPU Worker")
    time.sleep(2)
    assert step(eid, "rerank")["status"] == "running"
    post("/api/workers", {"action": "start", "role": "gpu"})
    wait_for(lambda: step(eid, "rerank")["status"] == "done", "re-rank runs on the GPU pool")
    ok(f"{eid}: waited with no GPU Worker, ran once one started ({step(eid, 'rerank')['detail']})")

    post("/api/workers", {"action": "crash", "role": "gpu"})
    post("/api/reset")
    print("All beats passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
