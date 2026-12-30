"""Whole-feature check and the draft pull request: real git pushes to a local 'remote', a fake GitHub API."""
import os
import time

from tests.test_gate_review import events
from tests.test_routing import SMALL, TWO
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, push_remote, github, review,
    runs_of, sh, stages, verify, wait_for,
)
from tests.test_tickets import block


def feature(live, fid):
    return live.get(f"/api/features/{fid}").json()


def build_all(live, engine, tickets=TWO, n=2, check="pass", notes="all good"):
    """Take a feature through every ticket and its whole-feature check."""
    fid = approved_feature(live, engine, tickets)
    seen_r, seen_v = [], []
    for i in range(n):
        dev = next_run(engine, "developer", [r for r in runs_of(engine, "developer") if i == 0 or True][:i])
        play_developer(engine, dev, f"f{len(runs_of(engine, 'developer'))}-{i}.py", f"work {i + 1}")
        seen_r.append(review(engine, already=seen_r))
        seen_v.append(verify(engine, already=seen_v))
        wait_for(lambda: stages(live, fid)[i] == "completed", f"ticket {i + 1} completed")
    seen_v.append(verify(engine, check, notes, already=seen_v))  # the whole-feature check
    return fid


def pr_screen(live, fid):
    return live.get(f"/api/features/{fid}/pr").json()


def test_nothing_is_pushed_or_opened_until_the_whole_feature_check_passes(live, engine, push_remote):
    fid = build_all(live, engine, check="fail", notes="- the home page link is missing")
    wait_for(lambda: feature(live, fid)["status"] == "waiting_on_me", "check failed")
    att = feature(live, fid)["attention"]
    assert att["kind"] == "feature_check_failed" and att["options"] == ["replan", "retry", "abandon"]
    assert "home page link is missing" in att["message"]
    time.sleep(0.3)
    assert live.github.calls == [] and live.github.prs == {}              # no pull request
    assert sh("git", "branch", "--list", cwd=push_remote) == ""            # nothing pushed
    assert feature(live, fid)["step"] == "building"


def test_a_passing_check_pushes_the_branch_and_opens_one_draft_pull_request(live, engine, push_remote, live_settings):
    fid = build_all(live, engine)
    f = wait_for(lambda: (x := feature(live, fid))["step"] == "pr_review" and x, "pr review")
    assert f["status"] == "waiting_on_me"
    # the branch is on the remote with both tickets' work
    log = sh("git", "log", "--format=%s", "factory/feature-1", cwd=push_remote).splitlines()
    assert log[:2] == ["work 2", "work 1"]
    # exactly one pull request, as a draft, against the product branch
    assert len(live.github.prs) == 1
    pr = live.github.prs[1]
    assert pr["draft"] is True and pr["head"] == "factory/feature-1" and pr["base"] == live_settings.product_branch
    assert "## Problem Statement" in pr["body"] and "#1 " in pr["body"] and "The factory never merges" in pr["body"]
    assert [c[0] for c in live.github.calls].count("create_draft") == 1
    assert "pr.opened" in [e["kind"] for e in live.get(f"/api/features/{fid}/events").json()]
    assert live.get("/api/needs-you").json()[0]["kind"] == "pr"


def test_the_review_screen_has_everything_including_a_running_preview(live, engine):
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "pr review")
    s = pr_screen(live, fid)
    assert s["pr"]["number"] == 1 and s["pr"]["status"] == "draft" and s["pr"]["url"].endswith("/pull/1")
    assert s["spec"]["markdown"].startswith("## Problem Statement")
    assert [(t["seq"], t["stage"]) for t in s["tickets"]] == [(1, "completed"), (2, "completed")]
    assert "work 1" in "\n".join(s["commits"]) and "work 2" in "\n".join(s["commits"])
    assert s["verification"]["verdict"] == "pass"
    assert s["preview"]["status"] in ("running", "ready") and s["preview"]["url"].startswith("http://localhost:38")
    assert sum(1 for b in engine.background.values() if b["running"]) == 1  # the Owner can try the app


def test_approving_marks_the_pull_request_ready_and_nothing_merges(live, engine):
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "pr review")
    assert live.post(f"/api/features/{fid}/pr/approve").status_code == 200
    f = feature(live, fid)
    assert (f["step"], f["status"]) == ("pr_approved", "completed")
    assert live.github.prs[1]["draft"] is False and live.github.prs[1]["state"] == "open"  # ready, still open: never merged
    assert [c[0] for c in live.github.calls if c[0] not in ("find_open", "create_draft", "update", "mark_ready")] == []
    assert not any(b["running"] for b in engine.background.values())  # the review Preview is shut down
    assert live.get("/api/needs-you").json() == []
    assert live.post(f"/api/features/{fid}/pr/approve").status_code == 409
    approvals = live.app.state.store.db.query("SELECT kind, decision FROM approvals WHERE kind='pull_request'")
    assert [(a["kind"], a["decision"]) for a in approvals] == [("pull_request", "approved")]


def test_there_is_no_way_to_merge_anywhere_in_the_code():
    import pathlib
    src = pathlib.Path(__file__).parent.parent / "factory"
    hits = [p.name for p in src.rglob("*.py") if "/merge" in p.read_text() or "pulls/{number}/merge" in p.read_text()
            or "mergePullRequest" in p.read_text() or "merge-async" in p.read_text()]
    assert hits == []


def test_a_failed_mark_ready_leaves_the_review_open_and_can_be_retried(live, engine):
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "pr review")
    live.github.fail_next["mark_ready"] = 1
    assert live.post(f"/api/features/{fid}/pr/approve").status_code == 502
    assert feature(live, fid)["step"] == "pr_review" and live.github.prs[1]["draft"] is True
    assert live.post(f"/api/features/{fid}/pr/approve").status_code == 200
    assert live.github.prs[1]["draft"] is False


def test_sending_the_pr_back_makes_new_tickets_on_the_same_feature_and_branch(live, engine, push_remote):
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "pr review")
    r = live.post(f"/api/features/{fid}/pr/send-back", json={"reason": "The greeting should be shouted"})
    assert r.status_code == 200
    f = feature(live, fid)
    assert (f["step"], f["status"]) == ("tickets_drafting", "active")
    assert not any(b["running"] for b in engine.background.values())          # the review Preview is stopped
    orch = engine.runs["run-1"]["events"][-1].summary
    assert "shouted" in orch and "ONLY the additional tickets" in orch        # the Orchestrator is told why
    assert live.get("/api/needs-you").json() == []
    # the Orchestrator proposes one extra ticket, numbered from 1 in its reply
    extra = SMALL.replace("Greeting", "Shout the greeting")
    engine.finish("run-1", block(extra))
    wait_for(lambda: feature(live, fid)["step"] == "tickets_review", "extra tickets proposed")
    ts = live.get(f"/api/features/{fid}/ticket-set").json()
    assert ts["offset"] == 2 and [t["seq"] for t in ts["tickets"]] == [3]    # numbering continues: this is ticket 3
    assert live.post(f"/api/features/{fid}/ticket-set/approve").status_code == 200
    assert [t["seq"] for t in live.get(f"/api/features/{fid}/tickets").json()] == [1, 2, 3]
    # the new ticket runs through every gate, then the whole feature is checked again
    dev = next_run(engine, "developer", list(runs_of(engine, "developer"))[:2])
    play_developer(engine, dev, "shout.py", "shout it")
    review(engine, already=list(runs_of(engine, "reviewer")))
    verify(engine, already=list(runs_of(engine, "verifier")))
    wait_for(lambda: stages(live, fid)[2] == "completed", "ticket 3 completed")
    verify(engine, already=list(runs_of(engine, "verifier")))                 # second whole-feature check
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "back in review")
    # the SAME branch was updated and the SAME pull request refreshed: no second PR
    assert len(live.github.prs) == 1
    assert [c[0] for c in live.github.calls].count("create_draft") == 1 and ("update", 1) in live.github.calls
    assert sh("git", "log", "--format=%s", "factory/feature-1", cwd=push_remote).splitlines()[:3] == [
        "shout it", "work 2", "work 1"]
    reasons = live.app.state.store.db.query("SELECT decision, reason FROM approvals WHERE kind='pull_request'")
    assert [(r["decision"], r["reason"]) for r in reasons] == [("sent_back", "The greeting should be shouted")]


def test_a_failed_whole_feature_check_can_be_replanned_into_fix_tickets(live, engine):
    fid = build_all(live, engine, check="fail", notes="- the link on the home page is missing")
    wait_for(lambda: feature(live, fid)["status"] == "waiting_on_me", "check failed")
    assert live.post(f"/api/features/{fid}/replan").status_code == 200
    f = feature(live, fid)
    assert (f["step"], f["status"], f["attention"]) == ("tickets_drafting", "active", None)
    told = engine.runs["run-1"]["events"][-1].summary
    assert "link on the home page is missing" in told and "ONLY the additional tickets" in told
    assert live.post(f"/api/features/{fid}/replan").status_code == 409        # nothing left to replan


def test_a_failed_check_can_simply_be_run_again(live, engine):
    fid = build_all(live, engine, check="fail", notes="- flaky")
    wait_for(lambda: feature(live, fid)["status"] == "waiting_on_me", "check failed")
    assert live.post(f"/api/features/{fid}/tickets/-1/retry").status_code == 200
    verify(engine, already=list(runs_of(engine, "verifier")))
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "passed on the second check")
    assert len(live.github.prs) == 1
    assert os.path.isdir(os.path.join(live.app.state.runner._feature_dir(fid), "repo", ".git"))  # retry kept the repo


def test_a_github_failure_while_publishing_is_retryable_and_never_makes_two_prs(live, engine):
    live.github.fail_next["create_draft"] = 1
    fid = build_all(live, engine)
    f = wait_for(lambda: (x := feature(live, fid))["status"] == "waiting_on_me" and x, "publish failed")
    assert f["step"] == "publishing" and f["attention"]["kind"] == "publish_failed"
    assert f["attention"]["options"] == ["retry_publish", "abandon"] and live.github.prs == {}
    assert live.post(f"/api/features/{fid}/pr/retry-publish").status_code == 200
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "published")
    assert len(live.github.prs) == 1
    assert live.post(f"/api/features/{fid}/pr/retry-publish").status_code == 409


def test_a_push_that_would_overwrite_the_remote_branch_is_refused_not_forced(live, engine, push_remote):
    other = os.path.join(os.path.dirname(push_remote), "other")
    sh("git", "clone", "-q", push_remote, other)
    sh("git", "-C", other, "checkout", "-q", "-b", "factory/feature-1")
    open(os.path.join(other, "theirs.txt"), "w").write("someone else's work")
    sh("git", "-C", other, "add", ".")
    sh("git", "-C", other, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "unrelated history")
    sh("git", "-C", other, "push", "-q", "origin", "factory/feature-1")
    fid = build_all(live, engine)
    f = wait_for(lambda: (x := feature(live, fid))["status"] == "waiting_on_me" and x, "push refused")
    assert f["attention"]["kind"] == "publish_failed"
    assert sh("git", "log", "--format=%s", "factory/feature-1", cwd=push_remote) == "unrelated history"  # untouched
    assert live.github.prs == {}


def test_abandoning_during_review_shuts_the_preview_and_leaves_the_draft_alone(live, engine):
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "pr review")
    assert live.post(f"/api/features/{fid}/abandon", json={"reason": "no"}).status_code == 200
    assert not any(b["running"] for b in engine.background.values())
    assert live.github.prs[1]["draft"] is True and live.github.prs[1]["state"] == "open"
    assert live.get("/api/needs-you").json() == []


def test_the_preview_can_be_started_again_if_it_was_lost(live, engine):
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "pr review")
    store = live.app.state.store
    check = [t for t in store.list_tickets(fid, include_system=True) if t["system"]][-1]
    for p in engine.background.values():
        p["running"] = False
    store.update_preview(store.active_preview(check["id"])["id"], "stopped")
    assert pr_screen(live, fid)["preview"]["status"] == "stopped"
    r = live.post(f"/api/features/{fid}/pr/preview")
    assert r.status_code == 200 and r.json()["preview"]["status"] in ("running", "ready")
    assert sum(1 for b in engine.background.values() if b["running"]) == 1
