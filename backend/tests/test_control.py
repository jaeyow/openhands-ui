"""Caps, pause, cancel, abandon and Needs You, with the real worker and a controllable clock."""
from datetime import datetime, timedelta, timezone

from factory.engine import Profile, Usage
from tests.test_gate_review import ONE_TICKET, events
from tests.test_routing import SMALL, TWO
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, review, runs_of,
    stages, verify, wait_for,
)


def now_plus(minutes):
    return lambda: datetime.now(timezone.utc) + timedelta(minutes=minutes)


def work(live, run_minutes=None, ticket_minutes=None):
    """Pretend the agent has been working this long (active time, as accounted by the worker)."""
    db = live.app.state.store.db
    if run_minutes is not None:
        db.execute("UPDATE agent_runs SET active_seconds=? WHERE status='running'", (run_minutes * 60,))
    if ticket_minutes is not None:
        db.execute("UPDATE tickets SET active_seconds=? WHERE stage!='completed'", (ticket_minutes * 60,))


def feature(live, fid):
    return live.get(f"/api/features/{fid}").json()


def stopped(live, fid):
    return wait_for(lambda: (f := feature(live, fid))["status"] == "waiting_on_me" and f, "stopped")


def needs(live):
    return live.get("/api/needs-you").json()


# --- caps -------------------------------------------------------------------------------------------
def test_a_run_that_takes_too_long_is_interrupted_and_the_owner_is_asked(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    work(live, run_minutes=21)  # the default run cap is 20 minutes of working time
    f = stopped(live, fid)
    att = f["attention"]
    assert att["kind"] == "cap" and att["cap"] == "run_minutes" and att["options"] == ["raise", "retry", "abandon"]
    assert "Cap reached on ticket 1" in att["message"] and "minutes for one agent run" in att["message"]
    assert ("interrupt", run) in engine.calls  # the agent was stopped, not left running up the bill
    item = needs(live)[0]
    assert item["kind"] == "attention" and item["attention"] == "cap" and "Cap reached" in item["summary"]
    assert stages(live, fid) == ["in_progress"] and events(live, fid, "cap.hit")


def test_raising_the_cap_resumes_the_same_run_and_the_ticket_finishes(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    work(live, run_minutes=21)
    stopped(live, fid)
    assert live.post(f"/api/features/{fid}/caps/raise").status_code == 200
    f = feature(live, fid)
    assert f["status"] == "active" and f["attention"] is None and needs(live) == []
    assert ("resume", run) in engine.calls and len(runs_of(engine, "developer")) == 1
    ev = events(live, fid, "cap.raised")[0]["data"]
    assert ev["cap"] == "run_minutes" and ev["extra"] == 20 and ev["new_limit"] == 40
    play_developer(engine, run, "a.py")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")


def test_a_raised_cap_is_a_real_new_limit_not_a_one_off(live, engine):
    fid = approved_feature(live, engine, SMALL)
    next_run(engine, "developer")
    work(live, run_minutes=21)
    stopped(live, fid)
    live.post(f"/api/features/{fid}/caps/raise")
    work(live, run_minutes=30)  # within the new 40 minute limit: no new stop
    import time
    time.sleep(0.3)
    assert feature(live, fid)["status"] == "active"
    work(live, run_minutes=41)  # over it
    assert stopped(live, fid)["attention"]["limit"] == 40


def test_the_ticket_time_cap(live, engine):
    fid = approved_feature(live, engine, SMALL)
    next_run(engine, "developer")
    work(live, run_minutes=1, ticket_minutes=46)  # the default ticket cap is 45 minutes of working time
    assert stopped(live, fid)["attention"]["cap"] == "ticket_minutes"


def test_the_worker_counts_only_active_time_between_passes(live, engine, live_settings):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    runner = live.app.state.runner
    import time
    time.sleep(0.3)  # real passes happen every 20 ms with the test settings
    secs = live.app.state.store.get_agent_run(live.app.state.store.ticket_runs(1)[0]["id"])["active_seconds"]
    assert 0.1 < secs < 3  # about the real elapsed time, not more


def test_waiting_for_the_owner_never_uses_up_a_time_cap(live, engine, live_settings):
    """Paused for three hours, or waiting overnight at a prompt: on resume the run is not 'over its cap'."""
    live_settings.pause_settle_seconds = 0.05
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    live.post(f"/api/features/{fid}/pause")
    wait_for(lambda: feature(live, fid)["pause_state"] == "paused", "paused")
    live.app.state.runner.clock = now_plus(180)  # three hours pass while paused
    live.post(f"/api/features/{fid}/resume")
    import time
    time.sleep(0.5)
    f = feature(live, fid)
    assert f["status"] == "active" and f["attention"] is None  # no cap hit
    secs = live.app.state.store.ticket_runs(1)[0]["active_seconds"]
    assert secs < 5  # the three hours were not counted at all


def test_qwen_tokens_are_capped_but_claude_tokens_are_not(live, engine, live_settings):
    live_settings.ticket_token_cap_qwen = 1000
    fid = approved_feature(live, engine, SMALL)  # small and clear -> omp
    run = next_run(engine, "developer")
    assert engine.runs[run]["profile"] is Profile.OMP
    engine.runs[run]["usage"] = Usage(prompt_tokens=900, completion_tokens=200)
    att = stopped(live, fid)["attention"]
    assert att["cap"] == "ticket_tokens_qwen" and att["used"] == 1100 and att["limit"] == 1000


def test_claude_tokens_do_not_count_against_the_qwen_cap(live, engine, live_settings):
    live_settings.ticket_token_cap_qwen = 1000
    fid, run = approved_feature(live, engine, ONE_TICKET), None  # unsure code -> Claude Code
    run = next_run(engine, "developer")
    assert engine.runs[run]["profile"] is Profile.CLAUDE_CODE
    engine.runs[run]["usage"] = Usage(prompt_tokens=5_000_000)
    import time
    time.sleep(0.3)
    assert feature(live, fid)["status"] == "active"


def test_the_money_cap_per_ticket(live, engine):
    fid = approved_feature(live, engine, ONE_TICKET)  # Claude Code
    run = next_run(engine, "developer")
    engine.runs[run]["usage"] = Usage(cost_usd=5.5)
    att = stopped(live, fid)["attention"]
    assert att["cap"] == "ticket_cost_usd" and att["used"] == 5.5 and att["limit"] == 5.0
    live.post(f"/api/features/{fid}/caps/raise")
    engine.runs[run]["usage"] = Usage(cost_usd=9.0)  # under the raised 10.0
    import time
    time.sleep(0.3)
    assert feature(live, fid)["status"] == "active"


def test_the_money_cap_per_feature_counts_every_agent_including_the_orchestrator(live, engine, live_settings):
    live_settings.feature_cost_cap_usd = 1.0
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    engine.runs["run-1"]["usage"] = Usage(cost_usd=0.6)  # the Orchestrator's own spend
    engine.runs[run]["usage"] = Usage(cost_usd=0.0)
    live.app.state.store.db.execute("UPDATE agent_runs SET cost_usd=0.6 WHERE role='orchestrator'")
    live.app.state.store.db.execute("UPDATE agent_runs SET cost_usd=0.5 WHERE role='developer'")
    att = stopped(live, fid)["attention"]
    assert att["cap"] == "feature_cost_usd" and att["scope"] is None and att["limit"] == 1.0


def test_retry_is_the_other_way_out_of_a_cap_and_clears_the_attention(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    work(live, run_minutes=21)
    stopped(live, fid)
    assert live.post(f"/api/features/{fid}/tickets/1/retry").status_code == 200
    assert feature(live, fid)["attention"] is None and needs(live) == []
    assert next_run(engine, "developer", [run])


def test_raising_a_cap_when_none_is_waiting_is_refused(live, engine):
    fid = approved_feature(live, engine, SMALL)
    assert live.post(f"/api/features/{fid}/caps/raise").status_code == 409


# --- pause and resume -----------------------------------------------------------------------------
def test_pause_shows_pausing_until_the_agent_goes_quiet_then_paused(live, engine, live_settings):
    live_settings.pause_settle_seconds = 0.3
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    assert live.post(f"/api/features/{fid}/pause").status_code == 200
    f = feature(live, fid)
    assert (f["status"], f["pause_state"]) == ("paused", "pausing")
    assert ("pause", run) in engine.calls
    # the soft pause: the agent keeps working for a moment, so it is not "paused" yet
    import time
    from factory.engine import EngineEvent
    for i in range(5):
        engine.runs[run]["events"].append(EngineEvent(f"x{i}", "ActionEvent", "t", "agent", "still going"))
        time.sleep(0.1)
        assert feature(live, fid)["pause_state"] == "pausing"
    wait_for(lambda: feature(live, fid)["pause_state"] == "paused", "settled", timeout=5)
    assert events(live, fid, "feature.paused")


def test_nothing_progresses_while_paused_and_resume_continues(live, engine, live_settings):
    live_settings.pause_settle_seconds = 0.05
    fid = approved_feature(live, engine, TWO)
    run = next_run(engine, "developer")
    live.post(f"/api/features/{fid}/pause")
    wait_for(lambda: feature(live, fid)["pause_state"] == "paused", "paused")
    play_developer(engine, run, "a.py")  # the agent finished while we were paused
    import time
    time.sleep(0.4)
    assert stages(live, fid) == ["in_progress", "todo"] and not runs_of(engine, "reviewer")  # the worker waits
    assert live.post(f"/api/features/{fid}/resume").status_code == 200
    assert feature(live, fid)["status"] == "active" and feature(live, fid)["pause_state"] is None
    wait_for(lambda: stages(live, fid) == ["reviewing", "todo"], "the finished work was collected")
    assert events(live, fid, "feature.resumed")


def test_resuming_a_held_agent_continues_it(live, engine, live_settings):
    live_settings.pause_settle_seconds = 0.05
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    live.post(f"/api/features/{fid}/pause")
    wait_for(lambda: feature(live, fid)["pause_state"] == "paused", "paused")
    live.post(f"/api/features/{fid}/resume")
    assert ("resume", run) in engine.calls and engine.runs[run]["status"].value == "running"


def test_pausing_between_tickets_is_immediate_and_bad_states_are_refused(live, engine):
    fid = approved_feature(live, engine, TWO)
    assert live.post(f"/api/features/{fid}/resume").status_code == 409  # not paused
    spec_only = live.post("/api/features", json={"idea": "y"}).json()["id"]
    assert live.post(f"/api/features/{spec_only}/pause").status_code == 409  # not building
    assert live.post("/api/features/99/pause").status_code == 404


# --- cancel and abandon -----------------------------------------------------------------------------
def test_cancel_stops_the_agent_at_once_and_asks_what_next(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    assert live.post(f"/api/features/{fid}/tickets/1/cancel").status_code == 200
    assert ("interrupt", run) in engine.calls
    f = feature(live, fid)
    assert f["status"] == "waiting_on_me" and f["attention"]["kind"] == "cancelled"
    assert f["attention"]["options"] == ["retry", "abandon"]
    assert [r["status"] for r in live.get(f"/api/features/{fid}/runs").json() if r["role"] == "developer"] == ["cancelled"]
    import time
    time.sleep(0.3)
    assert len(runs_of(engine, "developer")) == 1  # nothing restarts by itself
    assert live.post(f"/api/features/{fid}/tickets/1/retry").status_code == 200
    next_run(engine, "developer", [run])


def test_cancelling_during_verification_also_shuts_down_the_preview(live, engine):
    fid = approved_feature(live, engine, SMALL)
    play_developer(engine, next_run(engine, "developer"), "a.py")
    review(engine)
    wait_for(lambda: any(b["running"] for b in engine.background.values()), "preview running")
    assert live.post(f"/api/features/{fid}/tickets/1/cancel").status_code == 200
    assert not any(b["running"] for b in engine.background.values())


def test_cancelling_a_ticket_that_is_not_running_is_refused(live, engine):
    fid = approved_feature(live, engine, TWO)
    next_run(engine, "developer")
    assert live.post(f"/api/features/{fid}/tickets/2/cancel").status_code == 409  # still in To do
    assert live.post(f"/api/features/{fid}/tickets/7/cancel").status_code == 409


def test_abandon_keeps_the_history_and_the_branch_and_nothing_runs_again(live, engine, live_settings):
    import os
    fid = approved_feature(live, engine, TWO)
    run = next_run(engine, "developer")
    play_developer(engine, run, "a.py", "kept work")
    wait_for(lambda: stages(live, fid)[0] == "reviewing", "reviewing")
    assert live.post(f"/api/features/{fid}/abandon", json={"reason": "wrong direction"}).status_code == 200
    f = feature(live, fid)
    assert f["status"] == "abandoned" and f["attention"] is None
    assert needs(live) == []
    assert events(live, fid, "feature.abandoned")[0]["data"]["reason"] == "wrong direction"
    # history and the work are still there
    assert live.get(f"/api/features/{fid}/tickets").json() and live.get(f"/api/features/{fid}/events").json()
    repo = os.path.join(live_settings.workspaces_dir, f"feature-{fid}", "repo")
    assert os.path.isdir(os.path.join(repo, ".git"))
    import time
    before = len(engine.runs)
    time.sleep(0.4)
    assert len(engine.runs) == before  # no agent is ever started for an abandoned feature
    assert live.post(f"/api/features/{fid}/abandon", json={}).status_code == 409


def test_a_stopped_ticket_shows_needs_you_with_the_reason_and_options(live, engine):
    engine.script_command("npm test", 1, "boom")
    fid = approved_feature(live, engine, ONE_TICKET)  # Claude: stops after 2 failed rounds
    run = next_run(engine, "developer")
    play_developer(engine, run, "a.py")
    wait_for(lambda: len(events(live, fid, "ticket.round_failed")) == 1, "r1")
    play_developer(engine, run, "b.py")
    f = stopped(live, fid)
    assert f["attention"]["kind"] == "stopped" and f["attention"]["options"] == ["retry", "abandon"]
    assert needs(live)[0]["summary"].startswith("2 failed rounds on claude-code")
