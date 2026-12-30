"""Test gate and review, with real git and the real worker; only the agents and the sandbox are faked."""
import os
import time

from tests.test_runner import (
    approved_feature, dev_runs, live, live_settings, next_run, play_developer, product_url,
    review, runs_of, sh, stages, verify, wait_for,
)

ONE_TICKET = """### Ticket 1: Greeting
Blocked by: none
Kind: code
Risk: none
What to build: A greet function.
Acceptance criteria:
- greet("x") returns "Hello, x!"
- Has a unit test
"""


def events(live, fid, kind):
    return [e for e in live.get(f"/api/features/{fid}/events").json() if e["kind"] == kind]


def start(live, engine):
    fid = approved_feature(live, engine, ONE_TICKET)
    return fid, next_run(engine, "developer")


def test_failing_tests_block_reviewing_and_the_developer_gets_the_output(live, engine):
    engine.script_command("npm test", 1, "FAIL test_greet: expected Hello, x!")
    fid, run = start(live, engine)
    play_developer(engine, run, "greet.py", "first try")
    wait_for(lambda: events(live, fid, "ticket.round_failed"), "failed round")
    assert stages(live, fid) == ["in_progress"]  # blocked from Reviewing
    assert not runs_of(engine, "reviewer")
    gate = events(live, fid, "ticket.gate")
    assert [(g["data"]["step"], g["data"]["passed"]) for g in gate] == [("build", True), ("test", False)]
    assert "FAIL test_greet" in gate[-1]["data"]["output"]
    told = engine.runs[run]["events"][-1].summary
    assert "FAIL test_greet" in told and "commit again" in told  # the Developer is told exactly what failed
    assert events(live, fid, "ticket.round_failed")[0]["data"]["round"] == 1


def test_fixing_the_problem_passes_the_gate_and_moves_to_reviewing(live, engine):
    engine.script_command("npm test", 1, "FAIL")
    fid, run = start(live, engine)
    play_developer(engine, run, "greet.py", "first try")
    wait_for(lambda: events(live, fid, "ticket.round_failed"), "failed round")
    engine.command_script.clear()  # the tests now pass
    play_developer(engine, run, "greet2.py", "fix")
    wait_for(lambda: stages(live, fid) == ["reviewing"], "reviewing")
    assert [(g["data"]["step"], g["data"]["passed"]) for g in events(live, fid, "ticket.gate")][-2:] == [
        ("build", True), ("test", True)]
    assert len(dev_runs(engine)) == 1  # the same Developer fixed it


def test_the_gate_runs_in_the_sandbox_workspace_build_first_and_stops_at_the_first_failure(live, engine):
    engine.script_command("npm run build", 2, "build broke")
    fid, run = start(live, engine)
    play_developer(engine, run, "a.py")
    wait_for(lambda: events(live, fid, "ticket.round_failed"), "failed round")
    ws = engine.runs[run]["workspace"]
    assert engine.commands[:1] == [(ws, "export FACTORY_GATE=1; npm run build")]
    assert all(cwd == ws for cwd, _ in engine.commands)
    assert not any("npm test" in c for _, c in engine.commands)  # tests are not run on a broken build


def test_a_timed_out_command_fails_the_gate_and_says_so(live, engine):
    engine.script_command("npm test", -1, "", timed_out=True)
    fid, run = start(live, engine)
    play_developer(engine, run, "a.py")
    wait_for(lambda: events(live, fid, "ticket.round_failed"), "failed round")
    assert "timed out" in engine.runs[run]["events"][-1].summary


def test_the_reviewer_is_a_separate_agent_with_a_read_only_brief(live, engine):
    fid, dev = start(live, engine)
    play_developer(engine, dev, "greet.py", "add greet")
    rev = next_run(engine, "reviewer")
    assert rev != dev and engine.runs[rev]["profile"].value == "claude-code"
    prompt = engine.runs[rev]["prompt"]
    assert "You did not write this code" in prompt and "Do NOT modify" in prompt
    assert 'greet("x") returns "Hello, x!"' in prompt
    assert engine.runs[rev]["workspace"] == engine.runs[dev]["workspace"]
    review(engine)
    wait_for(lambda: stages(live, fid) == ["verifying"], "verifying")
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    roles = [r["role"] for r in live.get(f"/api/features/{fid}/runs").json()]
    assert roles.count("developer") == 1 and roles.count("reviewer") == 1 and roles.count("verifier") == 1


def test_requested_changes_go_back_to_the_developer_and_then_to_a_fresh_review(live, engine):
    fid, dev = start(live, engine)
    play_developer(engine, dev, "greet.py", "add greet")
    rev1 = review(engine, "changes", "- greet() does not handle empty names\n- no test for it")
    wait_for(lambda: stages(live, fid) == ["in_progress"], "back to the developer")
    told = engine.runs[dev]["events"][-1].summary
    assert "does not handle empty names" in told and "Reviewer asked for changes" in told
    failed = events(live, fid, "ticket.round_failed")
    assert failed[0]["data"]["source"] == "review" and failed[0]["data"]["round"] == 1
    play_developer(engine, dev, "greet_fix.py", "handle empty")
    wait_for(lambda: stages(live, fid) == ["reviewing"], "reviewing again")
    rev2 = review(engine, already=[rev1])
    assert rev2 != rev1  # a fresh Reviewer, not the old one
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert [e["data"]["verdict"] for e in events(live, fid, "ticket.reviewed")] == ["changes", "approve"]


def test_two_failed_rounds_stop_the_ticket_and_ask_the_owner(live, engine):
    engine.script_command("npm test", 1, "still failing")
    fid, dev = start(live, engine)
    play_developer(engine, dev, "a.py", "one")
    wait_for(lambda: len(events(live, fid, "ticket.round_failed")) == 1, "round 1")
    play_developer(engine, dev, "b.py", "two")
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert len(events(live, fid, "ticket.round_failed")) == 2
    assert "2 failed rounds" in live.get(f"/api/features/{fid}/chat").json()["messages"][-1]["text"]
    assert stages(live, fid) == ["in_progress"]


def test_an_unclear_verdict_gets_a_fresh_reviewer_and_twice_stops(live, engine):
    fid, dev = start(live, engine)
    play_developer(engine, dev, "greet.py")
    r1 = next_run(engine, "reviewer")
    engine.finish(r1, "I think it is fine.")  # no verdict block
    r2 = next_run(engine, "reviewer", [r1])
    engine.finish(r2, '<factory-action name="review_verdict" verdict="maybe">hmm</factory-action>')
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert "clear verdict twice" in live.get(f"/api/features/{fid}/chat").json()["messages"][-1]["text"]
    assert len(events(live, fid, "ticket.review_unclear")) == 2


def test_a_reviewer_that_changes_the_code_is_reverted(live, engine):
    fid, dev = start(live, engine)
    play_developer(engine, dev, "greet.py", "add greet")
    rev = next_run(engine, "reviewer")
    ws = engine.runs[rev]["workspace"]
    head = sh("git", "rev-parse", "HEAD", cwd=ws)
    open(os.path.join(ws, "sneaky.txt"), "w").write("x")  # uncommitted file
    with open(os.path.join(ws, "greet.py"), "a") as f:
        f.write("# tampered\n")
    sh("git", "commit", "-qam", "reviewer commit", cwd=ws)  # and a commit
    engine.finish(rev, '<factory-action name="review_verdict" verdict="approve">fine</factory-action>')
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert not os.path.exists(os.path.join(ws, "sneaky.txt"))
    assert sh("git", "rev-parse", "HEAD", cwd=ws) == head
    assert "tampered" not in open(os.path.join(ws, "greet.py")).read()
    assert events(live, fid, "reviewer.modified_files")


def test_gate_and_review_results_are_stored_and_visible_per_ticket(live, engine):
    fid, dev = start(live, engine)
    play_developer(engine, dev, "greet.py")
    review(engine, comments="good")
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    kinds = [e["kind"] for e in live.get(f"/api/features/{fid}/events").json()]
    for k in ("ticket.gate", "ticket.review_started", "ticket.reviewed", "ticket.integrated", "ticket.completed"):
        assert k in kinds
    tid = live.get(f"/api/features/{fid}/tickets").json()[0]["id"]
    assert all(e["ticket_id"] == tid for e in events(live, fid, "ticket.gate"))


def test_feedback_noise_is_not_mistaken_for_the_developers_new_answer(live, engine):
    engine.script_command("npm test", 1, "FAIL")
    fid, run = start(live, engine)
    engine.stale_after_message = True       # the server still says "finished" just after the feedback
    engine.noise_after_message = 3          # and has emitted bookkeeping events
    play_developer(engine, run, "a.py", "first try")
    wait_for(lambda: events(live, fid, "ticket.round_failed"), "round 1")
    time.sleep(0.3)
    assert len(events(live, fid, "ticket.round_failed")) == 1   # not judged again on the unchanged work
    assert len(events(live, fid, "ticket.gate")) == 2           # build + test once
