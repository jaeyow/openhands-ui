"""Recovery details beyond the crash matrix: feedback in flight, stalled agents, half-made clones, orphaned previews."""
import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest

from factory import git
from factory.engine import Profile, RunStatus
from tests.crash_harness import Harness
from tests.test_crash_recovery import check_invariants, run_feature
from tests.test_gate_review import events
from tests.test_routing import SMALL
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, stages, wait_for,
)


# --- feedback that was in flight when the factory died ----------------------------------------------
@pytest.mark.parametrize("when", ["before", "after"])
def test_feedback_is_delivered_exactly_once_even_if_the_factory_dies_while_sending_it(live_settings, when):
    h = Harness(live_settings, [("send_message", when, 2)])  # #1 is the Spec-approved message, #2 the feedback
    h.fake.script_command("npm test", 1, "FAIL one")           # the first attempt fails the gate
    try:
        fid = run_feature(h)
        assert h.restarts == 1
        dev = next(r for r in h.fake.runs.values() if r["prompt"].startswith("You are the Developer")
                   and r["workspace"].endswith("ticket-1"))
        users = [e.summary for e in dev["events"] if e.summary.startswith("user:")]
        assert len(users) == 2 and "factory ran the checks and they failed" in users[1]  # prompt + ONE feedback
        failed = [e for e in h.client.get(f"/api/features/{fid}/events").json() if e["kind"] == "ticket.round_failed"]
        assert len(failed) == 1 and failed[0]["data"]["round"] == 1
        assert [t["stage"] for t in h.client.get(f"/api/features/{fid}/tickets").json()] == ["completed", "completed"]
    finally:
        h.close()


# --- a run the engine never heard of (crash before it was started) ----------------------------------
def test_a_run_missing_from_the_engine_is_started_again_with_the_same_id_and_prompt(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    stored = live.app.state.store.ticket_runs(1, "developer")[0]
    prompt = engine.runs[run]["prompt"]
    engine.runs.pop(run)  # as if the start never reached the engine
    wait_for(lambda: run in engine.runs, "the run to be started again")
    assert engine.runs[run]["prompt"] == prompt == stored["prompt"]
    assert len(live.app.state.store.ticket_runs(1, "developer")) == 1  # still one run in our records


# --- stalled agents (for example after a reboot of the agent server) ------------------------------
def clock_at(live, seconds):
    base = datetime.now(timezone.utc)
    live.app.state.runner.clock = lambda: base + timedelta(seconds=seconds)


def test_an_idle_agent_on_an_active_feature_is_nudged(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    engine.runs[run]["status"] = RunStatus.IDLE  # the agent server came back and is not working on it
    clock_at(live, 0)
    import time
    time.sleep(0.2)
    assert ("resume", run) not in engine.calls  # not yet: give it a moment
    clock_at(live, 90)
    wait_for(lambda: ("resume", run) in engine.calls, "nudge")
    ev = events(live, fid, "run.nudged")[0]["data"]
    assert ev["role"] == "developer" and "idle" in ev["why"]


def test_a_running_agent_that_has_gone_silent_is_interrupted_and_resumed(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    clock_at(live, 0)
    import time
    time.sleep(0.2)
    clock_at(live, 16 * 60)  # fifteen quiet minutes later
    wait_for(lambda: ("resume", run) in engine.calls, "silent agent nudged")
    assert ("interrupt", run) in engine.calls
    assert "no activity" in events(live, fid, "run.nudged")[0]["data"]["why"]


def test_an_agent_that_is_making_progress_is_left_alone(live, engine):
    from factory.engine import EngineEvent
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    import time
    for minute in range(0, 40, 5):
        clock_at(live, minute * 60)
        engine.runs[run]["events"].append(EngineEvent(f"p{minute}", "ActionEvent", "t", "agent", "working"))
        time.sleep(0.1)
    assert ("resume", run) not in engine.calls and not events(live, fid, "run.nudged")


# --- half-made clones ----------------------------------------------------------------------------
def test_a_leftover_partial_clone_is_discarded_and_the_final_directory_is_only_ever_complete(live_settings, product_url, tmp_path):
    feature_repo, dest = str(tmp_path / "repo"), str(tmp_path / "ticket")
    os.makedirs(dest + ".partial")
    open(os.path.join(dest + ".partial", "junk"), "w").write("from a crash")

    async def go():
        await git.prepare_feature_repo(product_url, "", feature_repo, "main", "factory/feature-1")
        await git.clone_for_ticket(feature_repo, dest, "factory/feature-1", "ticket-1")

    asyncio.run(go())
    assert os.path.isdir(os.path.join(dest, ".git")) and not os.path.exists(dest + ".partial")
    assert not os.path.exists(os.path.join(dest, "junk"))


def test_a_failed_clone_leaves_no_final_directory(tmp_path):
    dest = str(tmp_path / "ticket")

    async def go():
        await git.clone_for_ticket(str(tmp_path / "does-not-exist"), dest, "factory/feature-1", "ticket-1")

    with pytest.raises(git.GitError):
        asyncio.run(go())
    assert not os.path.exists(dest)  # a later pass will not mistake a half clone for a real one


# --- tidying sandbox processes after a restart --------------------------------------------------------
def test_recover_stops_a_preview_process_whose_record_never_got_its_handle(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    store, runner = live.app.state.store, live.app.state.runner
    ticket = store.list_tickets(fid)[0]
    store.create_preview(ticket["id"], 3801)  # intent recorded, then "crash": no handle stored
    orphan = asyncio.run(engine.start_background("/w", "PORT=3801 npm run dev"))
    live.portal.call(runner.recover)
    assert engine.background[orphan]["running"] is False
    assert store.active_preview(ticket["id"]) is None


def test_recover_forgets_a_preview_whose_process_died_in_a_reboot(live, engine):
    fid = approved_feature(live, engine, SMALL)
    next_run(engine, "developer")
    store, runner = live.app.state.store, live.app.state.runner
    ticket = store.list_tickets(fid)[0]
    pid = store.create_preview(ticket["id"], 3802)
    store.update_preview(pid, "ready", handle="gone")
    engine.script_command("curl", 0, "000")  # nothing answers on that port any more
    live.portal.call(runner.recover)
    assert store.active_preview(ticket["id"]) is None
    assert events(live, fid, "preview.lost")
