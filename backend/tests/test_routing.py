import pytest

from factory.engine import Profile
from factory.routing import route_ticket
from factory.tickets_plan import PlanError, parse_ticket_set
from tests.test_gate_review import ONE_TICKET, events, start
from tests.test_runner import (
    approved_feature, dev_runs, live, live_settings, next_run, play_developer, product_url, review,
    runs_of, sh, stages, verify, wait_for,
)

CLAUDE, OMP = Profile.CLAUDE_CODE, Profile.OMP


def t(**kw):
    return {"kind": "code", "risk": "none", "size": "medium", "clarity": "unclear", **kw}


@pytest.mark.parametrize("ticket,profile,why", [
    (t(kind="writing"), OMP, "writing"),
    (t(kind="writing", clarity="unclear", size="large"), OMP, "writing"),            # unsure writing -> Qwen4
    (t(size="small", clarity="clear"), OMP, "small, clear"),
    (t(size="small", clarity="unclear"), CLAUDE, "unsure"),                           # unsure code -> Claude Code
    (t(size="medium", clarity="clear"), CLAUDE, "unsure (not small)"),
    (t(size="large", clarity="clear"), CLAUDE, "large change"),
    (t(), CLAUDE, "unsure"),
    (t(risk="login", size="small", clarity="clear"), CLAUDE, "risky change (login)"),  # risk beats everything
    (t(risk="data", kind="writing"), CLAUDE, "risky change (data)"),
    (t(risk="security", kind="writing", size="small", clarity="clear"), CLAUDE, "risky change (security)"),
])
def test_routing_rules(ticket, profile, why):
    r = route_ticket(ticket)
    assert r.profile is profile and why in r.reason


def test_size_and_clarity_are_parsed_defaulted_and_validated():
    body = ONE_TICKET.replace("Risk: none\n", "Risk: none\nSize: small\nClarity: clear\n")
    ticket = parse_ticket_set(body)[0]
    assert (ticket.size, ticket.clarity) == ("small", "clear")
    ticket = parse_ticket_set(ONE_TICKET)[0]  # fields are optional: the cautious defaults apply
    assert (ticket.size, ticket.clarity) == ("medium", "unclear")
    with pytest.raises(PlanError, match="Size must be"):
        parse_ticket_set(body.replace("Size: small", "Size: huge"))
    with pytest.raises(PlanError, match="Clarity must be"):
        parse_ticket_set(body.replace("Clarity: clear", "Clarity: murky"))


SMALL = ONE_TICKET.replace("Kind: code\nRisk: none\n", "Kind: code\nRisk: none\nSize: small\nClarity: clear\n")


def test_the_chosen_agent_and_the_reason_are_recorded_everywhere(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    assert engine.runs[run]["profile"] is OMP
    ticket = live.get(f"/api/features/{fid}/tickets").json()[0]
    assert ticket["route_profile"] == "omp" and "small, clear" in ticket["route_reason"]
    runs = [r for r in live.get(f"/api/features/{fid}/runs").json() if r["role"] == "developer"]
    assert runs[0]["profile"] == "omp" and runs[0]["route_reason"] == ticket["route_reason"]
    started = events(live, fid, "ticket.started")[0]["data"]
    assert started["profile"] == "omp" and started["reason"] == ticket["route_reason"]


TWO = SMALL + """
### Ticket 2: Hello script
Blocked by: 1
Kind: code
Risk: none
Size: small
Clarity: clear
What to build: A hello script.
Acceptance criteria:
- It prints a greeting
"""


def test_the_owner_can_override_the_route_of_a_ticket_that_has_not_started(live, engine):
    fid = approved_feature(live, engine, TWO)
    first = next_run(engine, "developer")          # ticket 1 runs; ticket 2 is still waiting in To do
    assert stages(live, fid) == ["in_progress", "todo"]
    assert live.put(f"/api/features/{fid}/tickets/1/route", json={"profile": "gpt"}).status_code == 422
    assert live.put(f"/api/features/{fid}/tickets/9/route", json={"profile": "omp"}).status_code == 404
    r = live.put(f"/api/features/{fid}/tickets/2/route",
                 json={"profile": "claude-code", "reason": "I want the best agent here"})
    assert r.status_code == 200 and r.json()["applies"] == "when the ticket starts"
    play_developer(engine, first, "a.py")
    review(engine)
    verify(engine)
    second = next_run(engine, "developer", [first])
    assert engine.runs[second]["profile"] is CLAUDE   # the rules alone would have chosen omp (small and clear)
    t2 = live.get(f"/api/features/{fid}/tickets").json()[1]
    assert t2["route_reason"] == "Owner override: I want the best agent here"
    assert "ticket.route_override" in [e["kind"] for e in live.get(f"/api/features/{fid}/events").json()]
    assert engine.runs[first]["profile"] is OMP


def test_an_override_applies_on_retry_with_its_reason(live, engine):
    fid = approved_feature(live, engine, SMALL)
    run = next_run(engine, "developer")
    assert engine.runs[run]["profile"] is OMP
    play_developer(engine, run, "x", commit=False)  # stops the ticket
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    r = live.put(f"/api/features/{fid}/tickets/1/route", json={"profile": "claude-code", "reason": "omp keeps failing"})
    assert "retried" in r.json()["applies"]
    assert live.post(f"/api/features/{fid}/tickets/1/retry").status_code == 200
    run2 = next_run(engine, "developer", [run])
    assert engine.runs[run2]["profile"] is CLAUDE
    ticket = live.get(f"/api/features/{fid}/tickets").json()[0]
    assert ticket["route_reason"] == "Owner override: omp keeps failing"
    # clearing the override returns the ticket to the rules
    live.put(f"/api/features/{fid}/tickets/1/route", json={"profile": None})
    assert live.get(f"/api/features/{fid}/tickets").json()[0]["route_override"] is None


def test_a_completed_ticket_cannot_be_overridden(live, engine):
    fid = approved_feature(live, engine, SMALL)
    play_developer(engine, next_run(engine, "developer"), "a.py")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")
    assert live.put(f"/api/features/{fid}/tickets/1/route", json={"profile": "omp"}).status_code == 409


# --- escalation ----------------------------------------------------------------------------------
def test_two_failed_rounds_on_omp_escalate_to_claude_code_with_the_history(live, engine):
    engine.script_command("npm test", 1, "FAIL test_greet: expected Hello, x!")
    fid = approved_feature(live, engine, SMALL)
    omp = next_run(engine, "developer")
    play_developer(engine, omp, "a.py", "first try")
    wait_for(lambda: len(events(live, fid, "ticket.round_failed")) == 1, "round 1")
    play_developer(engine, omp, "b.py", "second try")
    claude = next_run(engine, "developer", [omp])
    assert engine.runs[claude]["profile"] is CLAUDE
    # same workspace, so the omp commits are still there to build on
    assert engine.runs[claude]["workspace"] == engine.runs[omp]["workspace"]
    log = sh("git", "log", "--format=%s", cwd=engine.runs[claude]["workspace"])
    assert "first try" in log and "second try" in log
    prompt = engine.runs[claude]["prompt"]
    assert "You are taking over" in prompt and "FAIL test_greet" in prompt and "Round 1 failed at gate" in prompt
    esc = events(live, fid, "ticket.escalated")[0]["data"]
    assert esc["from_profile"] == "omp" and esc["to_profile"] == "claude-code" and esc["rounds"] == 2
    ticket = live.get(f"/api/features/{fid}/tickets").json()[0]
    assert ticket["route_profile"] == "claude-code" and "escalated from omp" in ticket["route_reason"]
    runs = [r for r in live.get(f"/api/features/{fid}/runs").json() if r["role"] == "developer"]
    assert [(r["profile"], r["status"]) for r in runs] == [("omp", "escalated"), ("claude-code", "running")]
    assert live.get(f"/api/features/{fid}").json()["status"] == "active"  # no need to bother the Owner yet


def test_claude_then_gets_its_own_two_rounds_and_can_finish_the_ticket(live, engine):
    engine.script_command("npm test", 1, "FAIL")
    fid = approved_feature(live, engine, SMALL)
    omp = next_run(engine, "developer")
    play_developer(engine, omp, "a.py")
    wait_for(lambda: len(events(live, fid, "ticket.round_failed")) == 1, "round 1")
    play_developer(engine, omp, "b.py")
    claude = next_run(engine, "developer", [omp])
    engine.command_script.clear()  # Claude gets it right
    play_developer(engine, claude, "fixed.py", "fixed properly")
    review(engine)
    verify(engine)
    wait_for(lambda: stages(live, fid) == ["completed"], "completed")


def test_after_claude_also_fails_twice_the_owner_is_asked(live, engine):
    engine.script_command("npm test", 1, "still failing")
    fid = approved_feature(live, engine, SMALL)
    omp = next_run(engine, "developer")
    play_developer(engine, omp, "a.py")
    wait_for(lambda: len(events(live, fid, "ticket.round_failed")) == 1, "r1")
    play_developer(engine, omp, "b.py")
    claude = next_run(engine, "developer", [omp])
    play_developer(engine, claude, "c.py")
    wait_for(lambda: len(events(live, fid, "ticket.round_failed")) == 3, "r3")
    play_developer(engine, claude, "d.py")
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert len(events(live, fid, "ticket.round_failed")) == 4
    assert len(events(live, fid, "ticket.escalated")) == 1  # escalates once, never loops
    assert "2 failed rounds on claude-code" in live.get(f"/api/features/{fid}/chat").json()["messages"][-1]["text"]


def test_a_ticket_that_starts_on_claude_is_not_escalated_and_stops_after_two_rounds(live, engine):
    engine.script_command("npm test", 1, "nope")
    fid, dev = start(live, engine)  # ONE_TICKET is unsure code -> Claude Code
    assert engine.runs[dev]["profile"] is CLAUDE
    play_developer(engine, dev, "a.py")
    wait_for(lambda: len(events(live, fid, "ticket.round_failed")) == 1, "r1")
    play_developer(engine, dev, "b.py")
    wait_for(lambda: live.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
    assert not events(live, fid, "ticket.escalated") and len(dev_runs(engine)) == 1


def test_escalation_after_review_and_verification_failures_too(live, engine):
    fid = approved_feature(live, engine, SMALL)
    omp = next_run(engine, "developer")
    play_developer(engine, omp, "a.py")
    r1 = review(engine, "changes", "- needs a test")
    wait_for(lambda: stages(live, fid) == ["in_progress"], "back")
    play_developer(engine, omp, "b.py")
    review(engine, "changes", "- still no test", already=[r1])
    claude = next_run(engine, "developer", [omp])
    prompt = engine.runs[claude]["prompt"]
    assert "needs a test" in prompt and "still no test" in prompt and "review" in prompt
    assert stages(live, fid) == ["in_progress"]
