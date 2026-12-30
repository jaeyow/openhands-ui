import pytest

from factory.tickets_plan import PlanError, parse_ticket_set

SPEC = "## Problem Statement\nx\n## Solution\ny"

GOOD = """### Ticket 1: Walking skeleton
Blocked by: none
Kind: code
Risk: none
What to build: A page that loads and a test that proves it.
Acceptance criteria:
- The page loads
- A test covers it

### Ticket 2: Settings toggle
Blocked by: 1
Kind: code
Risk: data
What to build: A toggle on the settings page that remembers the choice.
Acceptance criteria:
- [ ] Choice survives reload

### Ticket 3: Write the docs
Blocked by: 1, 2
Kind: writing
Risk: none
What to build: A short how-to.
Acceptance criteria:
- Reads clearly
"""


def block(body):
    return f'Here are the tickets.\n<factory-action name="propose_tickets">\n{body}\n</factory-action>'


def to_ticket_drafting(client, engine):
    fid = client.post("/api/features", json={"idea": "dark mode"}).json()["id"]
    engine.finish("run-1", f'ok\n<factory-action name="propose_spec" title="Dark mode">\n{SPEC}\n</factory-action>')
    client.get(f"/api/features/{fid}/chat")
    assert client.post(f"/api/features/{fid}/spec/approve").status_code == 200
    return fid


def orch_says(client, engine, fid, reply):
    engine.finish("run-1", reply)
    return client.get(f"/api/features/{fid}/chat").json()


def feature(client, fid):
    return client.get(f"/api/features/{fid}").json()


# --- parsing and validation -------------------------------------------------------------------
def test_a_good_set_parses_with_blockers_kind_risk_and_criteria():
    ts = parse_ticket_set(GOOD)
    assert [t.title for t in ts] == ["Walking skeleton", "Settings toggle", "Write the docs"]
    assert [t.blocked_by for t in ts] == [[], [1], [1, 2]]
    assert [(t.kind, t.risk) for t in ts] == [("code", "none"), ("code", "data"), ("writing", "none")]
    assert ts[1].acceptance == ["Choice survives reload"]


@pytest.mark.parametrize("body,expected", [
    ("no tickets here", "No tickets found"),
    (GOOD.replace("### Ticket 2:", "### Ticket 3:"), "numbered 1, 2, 3"),
    (GOOD.replace("Blocked by: 1\n", "Blocked by: 3\n", 1), "earlier tickets"),
    (GOOD.replace("Blocked by: 1, 2", "Blocked by: 7"), "earlier tickets"),
    (GOOD.replace("Kind: writing", "Kind: poetry"), "Kind must be"),
    (GOOD.replace("Risk: data", "Risk: lava"), "Risk must be"),
    (GOOD.replace("- Reads clearly", ""), "acceptance criterion"),
    (GOOD.replace("What to build: A short how-to.", ""), "What to build"),
])
def test_invalid_sets_are_rejected_with_a_reason(body, expected):
    with pytest.raises(PlanError) as e:
        parse_ticket_set(body)
    assert expected in str(e.value)


# --- the flow through the HTTP API -----------------------------------------------------------
def test_approving_the_spec_asks_the_orchestrator_for_tickets(client, engine):
    fid = to_ticket_drafting(client, engine)
    told = engine.runs["run-1"]["events"][-1].summary
    assert "approved the Spec" in told and "Ticket set" in told
    chat = client.get(f"/api/features/{fid}/chat").json()
    assert chat["messages"][-1]["text"] == "Approved the Spec. Planning the tickets…"
    assert client.get(f"/api/features/{fid}/tickets").json() == []


def test_a_valid_set_waits_for_the_owner_and_creates_no_tickets_yet(client, engine):
    fid = to_ticket_drafting(client, engine)
    chat = orch_says(client, engine, fid, block(GOOD))
    f = feature(client, fid)
    assert (f["step"], f["status"]) == ("tickets_review", "waiting_on_me")
    assert client.get("/api/needs-you").json()[0]["kind"] == "tickets"
    assert chat["messages"][-1]["text"] == "Here are the tickets."
    ts = client.get(f"/api/features/{fid}/ticket-set").json()
    assert ts["status"] == "pending" and len(ts["tickets"]) == 3
    assert client.get(f"/api/features/{fid}/tickets").json() == []  # gate: nothing exists before approval


def test_approval_creates_the_tickets_in_to_do_in_order_and_nothing_runs(client, engine):
    fid = to_ticket_drafting(client, engine)
    orch_says(client, engine, fid, block(GOOD))
    runs_before = len(engine.runs)
    assert client.post(f"/api/features/{fid}/ticket-set/approve").status_code == 200
    tickets = client.get(f"/api/features/{fid}/tickets").json()
    assert [(t["seq"], t["stage"], t["blocked_by"]) for t in tickets] == [
        (1, "todo", []), (2, "todo", [1]), (3, "todo", [1, 2])]
    assert tickets[1]["risk"] == "data" and tickets[2]["kind"] == "writing"
    assert tickets[0]["acceptance"] == ["The page loads", "A test covers it"]
    f = feature(client, fid)
    assert (f["step"], f["status"]) == ("tickets_approved", "active")
    assert len(engine.runs) == runs_before  # no agent was started for any ticket
    assert client.get("/api/needs-you").json() == []
    assert client.post(f"/api/features/{fid}/ticket-set/approve").status_code == 409


def test_tickets_cannot_be_approved_before_a_set_is_proposed_or_before_the_spec_is_approved(client, engine):
    fid = client.post("/api/features", json={"idea": "x"}).json()["id"]
    assert client.post(f"/api/features/{fid}/ticket-set/approve").status_code == 409
    assert client.get(f"/api/features/{fid}/ticket-set").status_code == 404
    # a ticket set proposed before the Spec is approved is rejected by the factory
    orch_says(client, engine, fid, block(GOOD))
    assert client.get(f"/api/features/{fid}/ticket-set").status_code == 404
    kinds = [e["kind"] for e in client.get(f"/api/features/{fid}/events").json()]
    assert "action.rejected" in kinds
    assert client.get(f"/api/features/{fid}/tickets").json() == []


def test_an_invalid_set_is_bounced_back_to_the_orchestrator_with_the_errors(client, engine):
    fid = to_ticket_drafting(client, engine)
    bad = GOOD.replace("Blocked by: 1\n", "Blocked by: 3\n", 1)
    chat = orch_says(client, engine, fid, block(bad))
    assert client.get(f"/api/features/{fid}/ticket-set").status_code == 404
    told = engine.runs["run-1"]["events"][-1].summary
    assert "rejected your Ticket set" in told and "earlier tickets" in told
    assert chat["pending"] is True  # the Orchestrator is already working on the fix
    assert all(m["kind"] != "chat.error" for m in chat["messages"])
    orch_says(client, engine, fid, block(GOOD))  # the corrected set is accepted
    assert feature(client, fid)["step"] == "tickets_review"


def test_after_three_bad_sets_the_factory_stops_and_asks_the_owner(client, engine):
    fid = to_ticket_drafting(client, engine)
    bad = block("garbage")
    for _ in range(3):
        chat = orch_says(client, engine, fid, bad)
    f = feature(client, fid)
    assert f["status"] == "waiting_on_me" and f["step"] == "tickets_drafting"
    assert chat["messages"][-1]["kind"] == "chat.error" and chat["pending"] is False
    assert client.get("/api/needs-you").json()[0]["kind"] == "attention"


def test_sending_the_set_back_makes_the_orchestrator_revise(client, engine):
    fid = to_ticket_drafting(client, engine)
    orch_says(client, engine, fid, block(GOOD))
    assert client.post(f"/api/features/{fid}/ticket-set/send-back", json={"reason": ""}).status_code == 422
    assert client.post(f"/api/features/{fid}/ticket-set/send-back", json={"reason": "Split ticket 2"}).status_code == 200
    assert (feature(client, fid)["step"], client.get(f"/api/features/{fid}/ticket-set").json()["status"]) == (
        "tickets_drafting", "sent_back")
    assert "Split ticket 2" in engine.runs["run-1"]["events"][-1].summary
    assert client.get(f"/api/features/{fid}/tickets").json() == []
    v2 = GOOD.replace("### Ticket 3: Write the docs", "### Ticket 3: Settings toggle, part two\nBlocked by: 2\nKind: code\nRisk: none\nWhat to build: z\nAcceptance criteria:\n- ok\n\n### Ticket 4: Write the docs")
    v2 = v2.replace("Blocked by: 1, 2", "Blocked by: 3")
    orch_says(client, engine, fid, block(v2))
    ts = client.get(f"/api/features/{fid}/ticket-set").json()
    assert ts["version"] == 2 and len(ts["tickets"]) == 4 and ts["status"] == "pending"
    row = client.app.state.store.db.one("SELECT reason FROM approvals WHERE kind='tickets'")
    assert row["reason"] == "Split ticket 2"


def test_sending_back_while_the_orchestrator_is_replying_is_refused(client, engine):
    fid = to_ticket_drafting(client, engine)
    orch_says(client, engine, fid, block(GOOD))
    client.post(f"/api/features/{fid}/messages", json={"text": "hold on"})
    r = client.post(f"/api/features/{fid}/ticket-set/send-back", json={"reason": "x"})
    assert r.status_code == 409 and feature(client, fid)["step"] == "tickets_review"
