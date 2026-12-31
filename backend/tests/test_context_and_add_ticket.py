"""Running out of context starts a fresh run automatically; the Owner can add tickets while building."""
import pytest

from factory.limits import context_exceeded
from tests.test_gate_review import events
from tests.test_routing import SMALL
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, push_remote, github, review,
    stages, verify, wait_for,
)

OVERFLOW = "Error: prompt is too long: 262144 tokens > 200000 maximum context length"


@pytest.mark.parametrize("text", [
    OVERFLOW, "ContextWindowExceededError", "context_length_exceeded", "exceeds the context window",
    "maximum context length is 32768 tokens",
])
def test_context_overflow_messages_are_recognised(text):
    assert context_exceeded(text)


@pytest.mark.parametrize("text", ["", "Internal error: model crashed", "all tests passed"])
def test_other_errors_are_not_context_overflow(text):
    assert not context_exceeded(text)


def feature(live, fid):
    return live.get(f"/api/features/{fid}").json()


def test_a_developer_out_of_context_carries_on_in_a_fresh_run_without_asking(live, engine):
    fid = approved_feature(live, engine, SMALL)
    d1 = next_run(engine, "developer")
    engine.fail(d1, OVERFLOW)
    d2 = next_run(engine, "developer", [d1])
    prompt = engine.runs[d2]["prompt"]
    assert "You are continuing" in prompt and "ran out of context" in prompt
    assert engine.runs[d2]["workspace"] == engine.runs[d1]["workspace"]
    assert feature(live, fid)["attention"] is None
    play_developer(engine, d2, "a.py")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert events(live, fid, "run.context_restarted")[0]["data"]["role"] == "developer"


def test_a_reviewer_out_of_context_gets_a_fresh_reviewer(live, engine):
    fid = approved_feature(live, engine, SMALL)
    play_developer(engine, next_run(engine, "developer"), "a.py")
    r1 = next_run(engine, "reviewer")
    engine.fail(r1, OVERFLOW)
    review(engine, already=[r1])
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")


def test_repeated_overflow_eventually_asks_the_owner(live, engine):
    live.app.state.runner._settings.max_context_restarts = 1
    fid = approved_feature(live, engine, SMALL)
    d1 = next_run(engine, "developer")
    engine.fail(d1, OVERFLOW)
    d2 = next_run(engine, "developer", [d1])
    engine.fail(d2, OVERFLOW)
    f = wait_for(lambda: (x := feature(live, fid))["status"] == "waiting_on_me" and x, "stopped")
    assert "ended with status error" in f["attention"]["message"]


NEW = {"title": "Remembered feature", "what_to_build": "Add the thing I forgot.", "acceptance": ["It works", " "]}


def test_a_ticket_can_be_added_while_building_and_is_built_last(live, engine):
    fid = approved_feature(live, engine, SMALL)
    r = live.post(f"/api/features/{fid}/tickets", json=NEW)
    assert r.status_code == 201
    assert r.json()["seq"] == 2 and r.json()["acceptance"] == ["It works"]
    assert [t["seq"] for t in live.get(f"/api/features/{fid}/tickets").json()] == [1, 2]
    assert events(live, fid, "ticket.added")[0]["data"]["seq"] == 2
    d1 = next_run(engine, "developer")
    play_developer(engine, d1, "a.py")
    review(engine)
    verify(engine)
    d2 = next_run(engine, "developer", [d1])
    assert "Remembered feature" in engine.runs[d2]["prompt"]


def test_adding_a_ticket_is_refused_when_the_feature_is_not_being_built(live, engine):
    fid = live.post("/api/features", json={"idea": "dark mode"}).json()["id"]
    assert live.post(f"/api/features/{fid}/tickets", json=NEW).status_code == 409


def test_a_bad_ticket_is_refused(live, engine):
    fid = approved_feature(live, engine, SMALL)
    assert live.post(f"/api/features/{fid}/tickets", json={**NEW, "kind": "poem"}).status_code == 422
    assert live.post(f"/api/features/{fid}/tickets", json={**NEW, "title": ""}).status_code == 422


def test_the_restart_limit_is_counted_per_role(live, engine):
    live.app.state.runner._settings.max_context_restarts = 1
    fid = approved_feature(live, engine, SMALL)
    d1 = next_run(engine, "developer")
    engine.fail(d1, OVERFLOW)
    d2 = next_run(engine, "developer", [d1])
    play_developer(engine, d2, "a.py")
    r1 = next_run(engine, "reviewer")
    engine.fail(r1, OVERFLOW)                       # the Developer used its one restart; the Reviewer still has its own
    review(engine, already=[r1])
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
