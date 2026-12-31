"""Routing looks at the real size of the Developer prompt, and a Developer that keeps overflowing is escalated."""
import os
import re
import subprocess

from tests.test_gate_review import events
from tests.test_tickets import SPEC, block
from tests.test_routing import SMALL
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, product_url, play_developer, push_remote, github,  # noqa: F401
    review, stages, verify, wait_for,
)
from factory.engine import Profile


def settings(live):
    return live.app.state.runner._settings


def test_a_ticket_whose_prompt_is_over_the_small_models_budget_goes_to_claude_code(live, engine):
    settings(live).small_model_prompt_budget_tokens = 50   # the prompt is a few hundred tokens
    fid = approved_feature(live, engine, SMALL)            # small and clear: the labels alone would pick omp
    run = next_run(engine, "developer")
    assert engine.runs[run]["profile"] is Profile.CLAUDE_CODE
    ticket = live.get(f"/api/features/{fid}/tickets").json()[0]
    assert ticket["route_profile"] == "claude-code"
    assert "over the small model's budget of 50 tokens" in ticket["route_reason"]


def test_the_owners_override_still_wins_over_the_budget(live, engine):
    settings(live).small_model_prompt_budget_tokens = 50
    fid = approved_feature(live, engine, SMALL)
    first = next_run(engine, "developer")
    assert engine.runs[first]["profile"] is Profile.CLAUDE_CODE
    play_developer(engine, first, "x", commit=False)       # stops the ticket, so it can be retried
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    live.put(f"/api/features/{fid}/tickets/1/route", json={"profile": "omp", "reason": "try the small one"})
    assert live.post(f"/api/features/{fid}/tickets/1/retry").status_code == 200
    second = next_run(engine, "developer", [first])
    assert engine.runs[second]["profile"] is Profile.OMP
    assert live.get(f"/api/features/{fid}/tickets").json()[0]["route_reason"] == "Owner override: try the small one"


OVERFLOW = "Error: prompt is too long: 262144 tokens > 200000 maximum context length"
MARKER = "UNIQUE-SPEC-DETAIL-4711"
BIG_SPEC = SPEC + f"\n\n## Details\n{MARKER}\n" + "More detail the Developer may need. " * 400


def approved_with_spec(live, engine, tickets, spec):
    fid = live.post("/api/features", json={"idea": "dark mode"}).json()["id"]
    wait_for(lambda: engine.runs.get("run-1"), "orchestrator run")
    engine.finish("run-1", f'ok\n<factory-action name="propose_spec" title="Dark mode">\n{spec}\n</factory-action>')
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["step"] == "spec_review", "spec proposed")
    live.post(f"/api/features/{fid}/spec/approve")
    engine.finish("run-1", block(tickets))
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["step"] == "tickets_review", "tickets proposed")
    assert live.post(f"/api/features/{fid}/ticket-set/approve").status_code == 200
    return fid


def test_a_restarted_developer_gets_the_ticket_and_a_pointer_to_the_spec_not_the_whole_spec(live, engine):
    approved_with_spec(live, engine, SMALL, BIG_SPEC)
    d1 = next_run(engine, "developer")
    first = engine.runs[d1]
    assert first["profile"] is Profile.OMP and MARKER in first["prompt"]       # within budget, so the small model
    engine.fail(d1, OVERFLOW)
    d2 = next_run(engine, "developer", [d1])
    second = engine.runs[d2]
    assert len(second["prompt"]) < len(first["prompt"]) * 0.5
    assert MARKER not in second["prompt"]
    assert "What to build" in second["prompt"] and "Acceptance criteria" in second["prompt"]
    spec_file = re.search(r"`(\S*SPEC\S*\.md)`", second["prompt"]).group(1)
    assert MARKER in open(os.path.join(second["workspace"], spec_file)).read()   # the agent can still read it
    status = subprocess.run(["git", "status", "--porcelain"], cwd=second["workspace"], capture_output=True, text=True)
    assert status.stdout == ""                                                  # and it is never committed


def test_a_ticket_that_overflowed_twice_on_the_small_model_moves_to_claude_code(live, engine):
    fid = approved_feature(live, engine, SMALL)
    d1 = next_run(engine, "developer")
    engine.fail(d1, OVERFLOW)
    d2 = next_run(engine, "developer", [d1])
    assert engine.runs[d2]["profile"] is Profile.OMP                            # one overflow: another try
    engine.fail(d2, OVERFLOW)
    d3 = next_run(engine, "developer", [d1, d2])
    assert engine.runs[d3]["profile"] is Profile.CLAUDE_CODE
    assert engine.runs[d3]["workspace"] == engine.runs[d1]["workspace"]
    ticket = live.get(f"/api/features/{fid}/tickets").json()[0]
    assert ticket["route_profile"] == "claude-code"
    assert "ran out of context twice" in ticket["route_reason"]
    assert "ran out of context twice" in events(live, fid, "ticket.escalated")[0]["data"]["reason"]
    assert live.get(f"/api/features/{fid}").json()["attention"] is None
    play_developer(engine, d3, "a.py")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")


def test_a_planted_symlink_cannot_redirect_the_spec_copy_outside_the_workspace(live, engine, tmp_path):
    import os
    from tests.test_context_and_add_ticket import OVERFLOW
    from tests.test_routing import SMALL
    from tests.test_runner import approved_feature, next_run
    approved_feature(live, engine, SMALL)
    d1 = next_run(engine, "developer")
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    os.symlink(victim, os.path.join(engine.runs[d1]["workspace"], "FEATURE_SPEC.md"))
    engine.fail(d1, OVERFLOW)
    next_run(engine, "developer", [d1])
    assert victim.read_text() == "keep me"
