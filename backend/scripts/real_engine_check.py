"""Opt-in check of the real agent server through the factory's own HTTP API.

Usage: FACTORY_ENABLE_DIAGNOSTICS=true on the factory, then
       FACTORY_URL=http://localhost:8710 python scripts/real_engine_check.py   (the /api/engine/* endpoints are off by default)
Starts a tiny run on each profile, waits for it, then exercises pause, interrupt and resume.
"""
import os
import subprocess
import sys
import time

import httpx

BASE = os.environ.get("FACTORY_URL", "http://localhost:8710")
c = httpx.Client(base_url=BASE, timeout=60)


def workspace(name: str) -> str:
    path = f"/tmp/factory-check/{name}"
    subprocess.run(["rm", "-rf", path], check=True)
    os.makedirs(path, exist_ok=True)
    subprocess.run(["git", "init", "-q", path], check=True)
    return path


def wait(run_id: str, until=("finished", "error", "paused", "stuck"), timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        r = c.get(f"/api/engine/runs/{run_id}").json()
        if r["status"] in until:
            return r
        time.sleep(3)
    raise SystemExit(f"timeout waiting for {run_id}")


ok = True
for profile in (() if os.environ.get("ONLY_PAUSE") else ("default", "claude-code", "omp")):
    t0 = time.time()
    run_id = c.post("/api/engine/runs", json={
        "profile": profile, "workspace_dir": workspace(profile),
        "prompt": f"Create a file named {profile}.txt containing the word {profile}, then reply DONE.",
    }).json()["run_id"]
    r = wait(run_id)
    events = c.get(f"/api/engine/runs/{run_id}/events").json()
    kinds = sorted({e["kind"] for e in events})
    print(f"[{profile}] status={r['status']} final={r['final_response']!r} secs={time.time()-t0:.0f}")
    print(f"    usage={r['usage']}")
    print(f"    events={len(events)} kinds={kinds}")
    ok &= r["status"] == "finished" and r["final_response"] is not None and len(events) > 2

# pause / interrupt / resume on omp with a slow task
ws = workspace("omp-pause")
run_id = c.post("/api/engine/runs", json={
    "profile": "omp", "workspace_dir": ws,
    "prompt": "Create files g1.txt to g8.txt. Use a separate shell command for each file, run one after another, never in parallel, and start each command with 'sleep 20'. Then reply DONE.",
}).json()["run_id"]
time.sleep(25)
start_status = c.get(f"/api/engine/runs/{run_id}").json()["status"]
print("[pause] before:", start_status)
ok &= start_status == "running"
print("[pause] pause ->", c.post(f"/api/engine/runs/{run_id}/pause").status_code)
print("[pause] status:", c.get(f"/api/engine/runs/{run_id}").json()["status"])
def event_count():
    return len(c.get(f"/api/engine/runs/{run_id}/events").json())


t_pause = time.time()
last, stable_since = event_count(), time.time()
while time.time() - stable_since < 12 and time.time() - t_pause < 180:
    time.sleep(3)
    n = event_count()
    if n != last:
        last, stable_since = n, time.time()
print(f"[pause] agent activity stopped {stable_since - t_pause:.0f}s after pause (soft pause)")
first = c.post(f"/api/engine/runs/{run_id}/resume").status_code
print("[pause] resume after it settled ->", first, "(adapter interrupts once on a conflict)")
code = first
time.sleep(25)
print("[interrupt] interrupt ->", c.post(f"/api/engine/runs/{run_id}/interrupt").status_code)
time.sleep(6)
before = sorted(os.listdir(ws))
time.sleep(12)
after = sorted(os.listdir(ws))
status = c.get(f"/api/engine/runs/{run_id}").json()["status"]
print(f"[interrupt] status={status} files stable after interrupt: {before == after} ({len(after)-1} files)")
ok &= status == "paused" and before == after and code == 202
print("RESULT:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
