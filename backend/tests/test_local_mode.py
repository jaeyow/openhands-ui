"""A local trial: no GitHub. The finished feature is pushed to a branch; the Owner approves it; nothing calls GitHub."""
from tests.test_pr import build_all, feature, pr_screen
from tests.test_runner import (
    live, live_settings, product_url, push_remote, github, sh, wait_for,
)
from tests.test_routing import TWO  # noqa: F401


def local(live, live_settings):
    live.patch("/api/products/1", json={"pull_requests": "none"})  # a Product setting now (ADR 0007)
    live_settings.github_token = __import__("pydantic").SecretStr("")


def test_without_github_the_branch_is_pushed_and_the_review_screen_says_so(live, engine, push_remote, live_settings):
    local(live, live_settings)
    fid = build_all(live, engine)
    f = wait_for(lambda: (x := feature(live, fid))["step"] == "pr_review" and x, "ready for review")
    assert f["status"] == "waiting_on_me" and f["attention"] is None
    assert live.github.calls == [] and live.github.prs == {}                      # GitHub was never touched
    assert sh("git", "log", "--format=%s", "factory/feature-1", cwd=push_remote).splitlines()[:2] == ["work 2", "work 1"]
    s = pr_screen(live, fid)
    assert s["pr"] is None and s["local"]["branch"] == "factory/feature-1" and s["local"]["target"] == push_remote
    assert s["preview"]["status"] in ("running", "ready")                          # the Owner can still try the app
    kinds = [e["kind"] for e in live.get(f"/api/features/{fid}/events").json()]
    assert "pr.skipped" in kinds and "pr.opened" not in kinds
    assert live.get("/api/needs-you").json()[0]["kind"] == "pr"


def test_approving_without_github_completes_the_feature(live, engine, live_settings):
    local(live, live_settings)
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "review")
    assert live.post(f"/api/features/{fid}/pr/approve").status_code == 200
    f = feature(live, fid)
    assert (f["step"], f["status"]) == ("pr_approved", "completed")
    assert live.github.calls == []
    assert not any(b["running"] for b in engine.background.values())               # the review preview is stopped
    assert live.post(f"/api/features/{fid}/pr/approve").status_code == 409


def test_sending_back_works_the_same_without_github(live, engine, live_settings):
    local(live, live_settings)
    fid = build_all(live, engine)
    wait_for(lambda: feature(live, fid)["step"] == "pr_review", "review")
    assert live.post(f"/api/features/{fid}/pr/send-back", json={"reason": "shout it"}).status_code == 200
    assert feature(live, fid)["step"] == "tickets_drafting"
    assert "shout it" in engine.runs["run-1"]["events"][-1].summary
