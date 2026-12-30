"""The ticket drill-down tabs: Activity, Changes, Stats and Logs."""
import os
import time

from factory.engine import EngineEvent, Usage
from tests.test_gate_review import ONE_TICKET, events
from tests.test_routing import SMALL, TWO
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, review, sh, stages, verify, wait_for,
)


def done_ticket(live, engine, tickets=SMALL, fail_gate_once=False):
    """Take ticket 1 all the way to completed, optionally with one failed gate round first."""
    if fail_gate_once:
        engine.script_command("npm test", 1, "FAIL one")
    fid = approved_feature(live, engine, tickets)
    run = next_run(engine, "developer")
    if fail_gate_once:
        play_developer(engine, run, "first.py", "first try")
        wait_for(lambda: events(live, fid, "ticket.round_failed"), "failed round")
        engine.command_script.clear()
    engine.runs[run]["usage"] = Usage(prompt_tokens=100, completion_tokens=50, cache_read_tokens=1000)
    play_developer(engine, run, "greet.py", "add greet")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid)[0] == "completed", "completed")
    return fid, run


def get(live, fid, seq, tab):
    return live.get(f"/api/features/{fid}/tickets/{seq}/{tab}")


def test_activity_tells_the_story_in_time_order(live, engine):
    fid, run = done_ticket(live, engine, fail_gate_once=True)
    items = get(live, fid, 1, "activity").json()
    titles = [i["title"] for i in items]
    for expected in ("Started on omp", "Gate: build passed", "Gate: test FAILED", "Round 1 failed (gate)",
                     "Developer finished", "Review: approve", "Verification: pass", "Completed"):
        assert expected in titles, expected
    assert titles.index("Started on omp") < titles.index("Gate: test FAILED") < titles.index("Round 1 failed (gate)") \
        < titles.index("Review: approve") < titles.index("Verification: pass") < titles.index("Completed")
    assert {"factory", "agent"} <= {i["source"] for i in items}  # factory decisions and the agents' own steps
    assert any(i["actor"].startswith("developer") for i in items if i["source"] == "agent")


def test_activity_and_logs_survive_the_agent_server_forgetting_the_run(live, engine):
    fid, run = done_ticket(live, engine)
    wait_for(lambda: all(live.app.state.store.get_run_log(r["id"]) for r in live.app.state.store.ticket_runs(1)), "all runs saved")
    engine.runs.clear()  # the agent server no longer has any of it
    items = get(live, fid, 1, "activity").json()
    assert any(i["source"] == "agent" and "DONE" in i["title"] for i in items)
    sections = get(live, fid, 1, "logs").json()
    assert any("Agent run: developer" in s["title"] and "DONE" in s["text"] for s in sections)


def test_changes_shows_only_this_tickets_commits_and_diff(live, engine):
    fid, run = done_ticket(live, engine, tickets=TWO)
    second = next_run(engine, "developer", [run])
    play_developer(engine, second, "hello.py", "add hello")
    review(engine, already=list(r for r in engine.runs if r not in (run, second) and "Reviewer" in engine.runs[r]["prompt"]))
    verify(engine, already=list(r for r in engine.runs if "Verifier" in engine.runs[r]["prompt"]))
    wait_for(lambda: stages(live, fid) == ["completed", "completed"], "both completed")
    c1 = get(live, fid, 1, "changes").json()
    c2 = get(live, fid, 2, "changes").json()
    assert [c["subject"] for c in c1["commits"]] == ["add greet"]
    assert [c["subject"] for c in c2["commits"]] == ["add hello"]  # ticket 1's work is not in ticket 2's diff
    assert c1["files"] == [{"status": "A", "path": "greet.py"}] and c2["files"] == [{"status": "A", "path": "hello.py"}]
    assert "+++ b/greet.py" in c1["diff"] and "hello.py" not in c1["diff"]
    assert "greet.py | 1 +" in c1["stat"] and c1["truncated"] is False


def test_changes_for_a_ticket_that_has_not_started_is_unavailable_not_an_error(live, engine):
    fid = approved_feature(live, engine, TWO)
    next_run(engine, "developer")
    r = get(live, fid, 2, "changes")
    assert r.status_code == 200 and r.json()["available"] is False


def test_stats_list_every_run_with_agent_model_tokens_cost_and_why(live, engine):
    fid, run = done_ticket(live, engine, fail_gate_once=True)
    live.app.state.store.db.execute("UPDATE agent_runs SET cost_usd=0.12 WHERE role='reviewer'")
    s = get(live, fid, 1, "stats").json()
    roles = [r["role"] for r in s["runs"]]
    assert roles == ["developer", "reviewer", "verifier"]
    dev = s["runs"][0]
    assert dev["agent"] == "omp" and dev["model"] == "Qwen4" and "small, clear" in dev["why"]
    assert dev["tokens"] == 100 + 50 + 1000 and dev["cache_read_tokens"] == 1000
    rev = s["runs"][1]
    assert rev["agent"] == "claude-code" and rev["model"].startswith("Claude Code") and rev["cost_usd"] == 0.12
    assert s["total"]["cost_usd"] == 0.12 and s["total"]["tokens"] >= 1150
    assert s["failed_rounds"] == 1 and s["stage"] == "completed"


def test_logs_have_agent_gate_and_preview_output_with_secrets_removed(live, engine):
    engine.script_command("npm test", 0, "all green; token ghp_abcdefghijklmnopqrstuvwxyz0123456789 in env")
    fid, run = done_ticket(live, engine)
    sections = get(live, fid, 1, "logs").json()
    titles = [s["title"] for s in sections]
    assert any(t.startswith("Agent run: developer") for t in titles)
    assert any(t.startswith("Gate test") for t in titles) and "Preview output" in titles
    text = "\n".join(s["text"] for s in sections)
    assert "server listening" in text and "all green" in text
    assert "ghp_" not in text and "[REDACTED]" in text


def test_agent_secrets_in_events_are_redacted_in_activity_and_logs(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    engine.runs[run]["events"].append(EngineEvent(
        "s1", "ActionEvent", "2026-12-30T10:00:00+00:00", "agent", "curl -H 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456'"))
    assert "abcdefghijklmnopqrstuvwxyz123456" not in get(live, fid, 1, "activity").text
    assert "abcdefghijklmnopqrstuvwxyz123456" not in get(live, fid, 1, "logs").text


def test_unknown_ticket_is_404_on_every_tab(live, engine):
    fid = approved_feature(live, engine, ONE_TICKET)
    for tab in ("activity", "changes", "stats", "logs", "proof"):
        assert get(live, fid, 9, tab).status_code == 404
