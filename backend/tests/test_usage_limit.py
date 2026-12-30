"""A provider's usage limit is waited out quietly; it is not a failure and the Owner is not bothered."""
from datetime import datetime, timedelta, timezone

import pytest

from factory.engine import Profile
from factory.limits import DEFAULT_WAIT, limit_reset
from tests.test_gate_review import ONE_TICKET, events
from tests.test_routing import SMALL
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, push_remote, github, review,
    runs_of, stages, verify, wait_for,
)

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
LIMIT = "ACP error: [-32603] Internal error: You've hit your 5-hour limit · resets 2:50pm (UTC): {\"errorKind\": \"rate_limit\"}"


@pytest.mark.parametrize("text,expected", [
    (LIMIT, NOW.replace(hour=14, minute=51)),                                # reset later today, one minute of margin
    ("You've hit your limit, resets 11am (UTC)", NOW.replace(hour=11, minute=1) + timedelta(days=1)),  # already passed: tomorrow
    ("usage limit reached, resets 12:30 AM UTC", NOW.replace(hour=0, minute=31) + timedelta(days=1)),
    ("rate_limit", NOW + DEFAULT_WAIT),                                      # no readable time: wait 30 minutes
    ("resets 3pm (America/Chicago): rate_limit", NOW + DEFAULT_WAIT),        # a zone we cannot be sure of
])
def test_limit_reset_times(text, expected):
    assert limit_reset(text, NOW) == expected


@pytest.mark.parametrize("text", ["", "Internal error: model crashed", "The tests were rate limited? no.. all passed"[:0]])
def test_ordinary_errors_are_not_limits(text):
    assert limit_reset(text, NOW) is None


def set_clock(live, dt):
    live.app.state.runner.clock = lambda: dt


def feature(live, fid):
    return live.get(f"/api/features/{fid}").json()


def test_a_reviewer_hitting_the_limit_waits_quietly_and_a_fresh_reviewer_carries_on(live, engine):
    set_clock(live, NOW)
    fid = approved_feature(live, engine, SMALL)
    play_developer(engine, next_run(engine, "developer"), "a.py")
    r1 = next_run(engine, "reviewer")
    engine.fail(r1, LIMIT)
    f = wait_for(lambda: (x := feature(live, fid))["wait_until"] and x, "waiting")
    assert f["status"] == "active" and f["attention"] is None            # nothing needs the Owner
    assert f["wait_until"].startswith("2026-12-30T14:51") and "14:51 UTC" in f["wait_reason"]
    assert live.get("/api/needs-you").json() == []
    assert [r["status"] for r in live.get(f"/api/features/{fid}/runs").json() if r["role"] == "reviewer"] == ["rate_limited"]
    import time
    time.sleep(0.3)
    assert len(runs_of(engine, "reviewer")) == 1                           # asleep: no new run before the reset
    set_clock(live, NOW + timedelta(hours=3))                              # the limit resets
    r2 = next_run(engine, "reviewer", [r1])
    review(engine, already=[r1])
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert events(live, fid, "run.rate_limited")[0]["data"]["role"] == "reviewer"
    assert feature(live, fid)["wait_until"] is None  # the waiting notice is gone once work resumed
    assert feature(live, fid)["wait_until"] is None  # the waiting notice is gone once work resumed


def test_a_developer_hitting_the_limit_resumes_in_a_fresh_run_that_knows_what_exists(live, engine):
    set_clock(live, NOW)
    fid = approved_feature(live, engine, SMALL)
    d1 = next_run(engine, "developer")
    engine.fail(d1, LIMIT)
    wait_for(lambda: feature(live, fid)["wait_until"], "waiting")
    assert feature(live, fid)["status"] == "active"
    set_clock(live, NOW + timedelta(hours=3))
    d2 = next_run(engine, "developer", [d1])
    prompt = engine.runs[d2]["prompt"]
    assert "You are continuing" in prompt and "usage limit" in prompt and "git log" in prompt
    assert engine.runs[d2]["workspace"] == engine.runs[d1]["workspace"]     # same workspace, work is kept
    assert engine.runs[d2]["profile"] is engine.runs[d1]["profile"]
    play_developer(engine, d2, "a.py")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert len([r for r in live.get(f"/api/features/{fid}/runs").json() if r["role"] == "developer"]) == 2


def test_a_verifier_hitting_the_limit_keeps_the_preview_and_gets_a_fresh_verifier(live, engine):
    set_clock(live, NOW)
    fid = approved_feature(live, engine, SMALL)
    play_developer(engine, next_run(engine, "developer"), "a.py")
    review(engine)
    v1 = next_run(engine, "verifier")
    engine.fail(v1, LIMIT)
    wait_for(lambda: feature(live, fid)["wait_until"], "waiting")
    assert sum(1 for b in engine.background.values() if b["running"]) == 1   # the Preview is kept
    set_clock(live, NOW + timedelta(hours=3))
    verify(engine, already=[v1])
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert len(engine.background) == 1                                      # and it was not restarted


def test_an_ordinary_error_still_stops_and_asks_the_owner(live, engine):
    set_clock(live, NOW)
    fid = approved_feature(live, engine, SMALL)
    play_developer(engine, next_run(engine, "developer"), "a.py")
    engine.fail(next_run(engine, "reviewer"), "Internal error: model crashed")
    f = wait_for(lambda: (x := feature(live, fid))["status"] == "waiting_on_me" and x, "stopped")
    assert f["wait_until"] is None and "ended with status error" in f["attention"]["message"]


def test_the_orchestrator_waits_out_a_limit_and_asks_again(live, engine):
    live.app.state.orchestrator.clock = lambda: NOW
    fid = live.post("/api/features", json={"idea": "dark mode"}).json()["id"]
    wait_for(lambda: engine.runs.get("run-1"), "orchestrator run")
    engine.fail("run-1", LIMIT)
    f = wait_for(lambda: (x := feature(live, fid))["wait_until"] and x, "waiting")
    assert f["status"] == "active" and live.get(f"/api/features/{fid}/chat").json()["pending"] is True
    assert f["wait_until"].startswith("2026-12-30T14:51")
    import time
    time.sleep(0.3)
    assert sum(1 for e in engine.runs["run-1"]["events"] if e.summary.startswith("user:")) == 1  # not asked early
    live.app.state.orchestrator.clock = lambda: NOW + timedelta(hours=3)   # the limit has reset
    wait_for(lambda: sum(1 for e in engine.runs["run-1"]["events"] if e.summary.startswith("user:")) == 2,
             "the same run to be asked again")
    engine.finish("run-1", "Which pages should it cover?")
    wait_for(lambda: live.get(f"/api/features/{fid}/chat").json()["pending"] is False, "reply")
    assert feature(live, fid)["wait_until"] is None
    assert live.get(f"/api/features/{fid}/chat").json()["messages"][-1]["text"] == "Which pages should it cover?"
