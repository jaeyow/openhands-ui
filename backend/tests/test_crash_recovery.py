"""Kill the factory at every kind of engine call, restart it, and demand a correct, non-repeating finish."""
import os

import pytest
from fastapi.testclient import TestClient

from factory.config import Settings
from tests.crash_harness import Crash, Harness, sh
from tests.test_runner import live_settings, product_url  # fixtures


def run_feature(h: Harness) -> int:
    h.start()
    r = h.call("post", "/api/features", json={"idea": "dark mode"})
    fid = r.json()["id"] if r is not None else h.wait(lambda: h.client.get("/api/features").json(), "feature")[0]["id"]
    h.wait(lambda: h.client.get(f"/api/features/{fid}").json()["step"] == "spec_review", "spec proposed")
    while h.call("post", f"/api/features/{fid}/spec/approve") is None:
        pass
    h.wait(lambda: h.client.get(f"/api/features/{fid}").json()["step"] in ("tickets_review", "building"), "tickets proposed")
    if h.client.get(f"/api/features/{fid}").json()["step"] == "tickets_review":
        assert h.client.post(f"/api/features/{fid}/ticket-set/approve").status_code == 200
    h.wait(lambda: h.client.get(f"/api/features/{fid}").json()["step"] == "pr_review", "ready for review", timeout=40)
    return fid


def check_invariants(h: Harness, fid: int, settings: Settings):
    c = h.client
    f = c.get(f"/api/features/{fid}").json()
    assert (f["step"], f["status"]) == ("pr_review", "waiting_on_me") and f["attention"] is None
    tickets = c.get(f"/api/features/{fid}/tickets").json()
    assert [t["stage"] for t in tickets] == ["completed", "completed"]
    runs = c.get(f"/api/features/{fid}/runs").json()
    by_role = {}
    for r in runs:
        by_role.setdefault(r["role"], []).append(r)
    # nothing started twice, in our records or on the agent server
    # 1 Orchestrator, 2 Developers, 2 Reviewers, 2 ticket Verifiers + 1 whole-feature Verifier
    assert {k: len(v) for k, v in by_role.items()} == {"orchestrator": 1, "developer": 2, "reviewer": 2, "verifier": 3}
    server_side = {}
    for r in h.fake.runs.values():
        role = next(m for m in ("Orchestrator", "Developer", "Reviewer", "Verifier") if r["prompt"].startswith(f"You are the {m}"))
        server_side[role] = server_side.get(role, 0) + 1
    assert server_side == {"Orchestrator": 1, "Developer": 2, "Reviewer": 2, "Verifier": 3}
    # every one-time decision happened exactly once
    kinds = [e["kind"] for e in c.get(f"/api/features/{fid}/events").json()]
    for kind, n in {"feature.created": 1, "spec.approved": 1, "tickets.approved": 1, "ticket.started": 2,
                    "ticket.completed": 3, "ticket.integrated": 2, "feature.built": 1, "ticket.reviewed": 2,
                    "ticket.verified": 3, "pr.opened": 1}.items():
        assert kinds.count(kind) == n, f"{kind}: {kinds.count(kind)} != {n}"
    chat = c.get(f"/api/features/{fid}/chat").json()
    assert [m["from"] for m in chat["messages"]] == ["owner", "orchestrator", "owner", "orchestrator"], chat["messages"]
    assert chat["pending"] is False
    # the work is in git exactly once, and no half-made clones are left
    repo = os.path.join(settings.workspaces_dir, f"feature-{fid}", "repo")
    assert sh("git", "log", "--format=%s", cwd=repo).splitlines()[:2] == ["work for ticket-2", "work for ticket-1"]
    leftovers = [n for n in os.listdir(os.path.join(settings.workspaces_dir, f"feature-{fid}")) if n.endswith(".partial")]
    assert leftovers == []
    # exactly one pull request exists, a draft, and its branch is on the remote
    assert len(h.fake_github.prs) == 1 and next(iter(h.fake_github.prs.values()))["draft"] is True
    assert "factory/feature-1" in sh("git", "branch", "--list", cwd=settings.product_push_url)
    # the only Preview left running is the one kept for the Owner to try during review
    assert sum(1 for b in h.fake.background.values() if b["running"]) == 1


POINTS = (
    [("start_run", w, n) for n in range(1, 8) for w in ("before", "after")]   # orchestrator, then 3 per ticket
    + [("send_message", w, 1) for w in ("before", "after")]                    # the "Spec approved" message
    + [("start_background", w, n) for n in (1, 2) for w in ("before", "after")]  # each ticket's preview
    + [("stop_background", w, n) for n in (1, 2) for w in ("before", "after")]
    + [("execute", w, n) for n in (1, 2, 3, 5) for w in ("before", "after")]    # gate commands and preview probes
    + [("start_run", w, 8) for w in ("before", "after")]                      # the whole-feature Verifier
    + [("push", w, 1) for w in ("before", "after")]                          # git push of the feature branch
    + [("create_draft", w, 1) for w in ("before", "after")]                  # opening the pull request
    + [("find_open", w, 1) for w in ("before", "after")]
    + [("start_background", w, 3) for w in ("before", "after")]              # the Preview kept for review
)


@pytest.mark.parametrize("method,when,nth", POINTS, ids=[f"{m}-{w}-{n}" for m, w, n in POINTS])
def test_a_crash_at_any_engine_call_is_recovered_without_repeating_or_losing_work(live_settings, method, when, nth):
    h = Harness(live_settings, [(method, when, nth)])
    try:
        fid = run_feature(h)
        assert h.plan.counts.get(method, 0) >= nth, "the crash point was never reached"
        assert h.restarts >= 1, "the crash never fired"
        check_invariants(h, fid, live_settings)
    finally:
        h.close()


def test_two_crashes_in_a_row_are_also_recovered(live_settings):
    h = Harness(live_settings, [("start_run", "after", 2), ("start_run", "after", 3), ("start_background", "before", 1)])
    try:
        fid = run_feature(h)
        assert h.restarts >= 3
        check_invariants(h, fid, live_settings)
    finally:
        h.close()
