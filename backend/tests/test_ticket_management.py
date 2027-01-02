"""The Owner can change tickets that have not started: edit, delete, reorder (ticket 18)."""
from tests.test_gate_review import events
from tests.test_routing import SMALL
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, push_remote, github, review,
    stages, verify, wait_for,
)


def tickets(live, fid):
    return live.get(f"/api/features/{fid}/tickets").json()


def started_feature(live, engine):
    """Three tickets; ticket 1 is in progress, 2 and 3 are still To do."""
    fid = approved_feature(live, engine)
    next_run(engine, "developer")
    return fid


def test_a_todo_ticket_can_be_edited(live, engine):
    fid = started_feature(live, engine)
    r = live.put(f"/api/features/{fid}/tickets/2", json={
        "title": "Settings switch", "what_to_build": "A switch, not a toggle.", "acceptance": ["Survives reload", " "]})
    assert r.status_code == 200
    t = tickets(live, fid)[1]
    assert (t["title"], t["body"], t["acceptance"]) == ("Settings switch", "A switch, not a toggle.", ["Survives reload"])
    assert t["risk"] == "data" and t["blocked_by"] == [1]                 # fields not sent are kept
    assert events(live, fid, "ticket.edited")[0]["data"]["seq"] == 2


def test_a_started_ticket_cannot_be_edited(live, engine):
    fid = started_feature(live, engine)
    r = live.put(f"/api/features/{fid}/tickets/1", json={"title": "x"})
    assert r.status_code == 409 and "already started" in r.json()["detail"]
    assert tickets(live, fid)[0]["title"] == "Walking skeleton"


def test_a_todo_ticket_can_be_deleted_and_numbers_are_never_reused(live, engine):
    fid = started_feature(live, engine)
    assert live.delete(f"/api/features/{fid}/tickets/3").status_code == 200
    assert [t["seq"] for t in tickets(live, fid)] == [1, 2]
    assert events(live, fid, "ticket.deleted")[0]["data"]["seq"] == 3
    added = live.post(f"/api/features/{fid}/tickets", json={"title": "New", "what_to_build": "x"}).json()
    assert added["seq"] == 4                                              # 3 is not handed out again


def test_a_started_ticket_cannot_be_deleted(live, engine):
    fid = started_feature(live, engine)
    assert live.delete(f"/api/features/{fid}/tickets/1").status_code == 409
    assert live.delete(f"/api/features/{fid}/tickets/99").status_code == 404
    assert len(tickets(live, fid)) == 3


INDEPENDENT = """### Ticket 1: One
Blocked by: none
Kind: code
Risk: none
What to build: First.
Acceptance criteria:
- works

### Ticket 2: Two
Blocked by: none
Kind: code
Risk: none
What to build: Second.
Acceptance criteria:
- works

### Ticket 3: Write the docs
Blocked by: none
Kind: writing
Risk: none
What to build: Third.
Acceptance criteria:
- works
"""


def test_todo_tickets_can_be_reordered_and_the_runner_follows_the_new_order(live, engine):
    fid = approved_feature(live, engine, INDEPENDENT)
    next_run(engine, "developer")
    r = live.post(f"/api/features/{fid}/tickets/reorder", json={"order": [3, 2]})
    assert r.status_code == 200
    assert [t["seq"] for t in tickets(live, fid)] == [1, 3, 2]            # the started ticket stays first
    assert events(live, fid, "tickets.reordered")[0]["data"]["order"] == [3, 2]
    d1 = next_run(engine, "developer")
    play_developer(engine, d1, "a.py")
    review(engine)
    verify(engine)
    d2 = next_run(engine, "developer", [d1])
    assert "Write the docs" in engine.runs[d2]["prompt"]                  # ticket 3 now runs second


def test_a_reorder_must_list_exactly_the_todo_tickets(live, engine):
    fid = started_feature(live, engine)
    for order in ([2], [2, 3, 3], [1, 2, 3], [2, 4], []):
        assert live.post(f"/api/features/{fid}/tickets/reorder", json={"order": order}).status_code == 409, order
    assert [t["seq"] for t in tickets(live, fid)] == [1, 2, 3]


def test_an_imported_feature_with_every_ticket_deleted_cannot_be_started(settings, tmp_path):
    from fastapi.testclient import TestClient
    from factory.app import create_app
    from tests.fake_engine import FakeEngine
    root = tmp_path / "root"
    (root / "tickets").mkdir(parents=True)
    (root / "tickets" / "01-t.md").write_text("# 1: One\n\n**What to build:** Do it.\n\n**Blocked by:** None\n\n- [ ] works\n")
    settings.import_root = str(root)
    c = TestClient(create_app(settings, FakeEngine()))
    fid = c.post("/api/import/tickets", json={"folder": "tickets"}).json()["feature_id"]
    assert c.delete(f"/api/features/{fid}/tickets/1").status_code == 200
    assert c.post(f"/api/features/{fid}/start").status_code == 409


def test_a_ticket_cannot_be_added_once_the_whole_feature_check_has_started(live, engine):
    fid = approved_feature(live, engine, SMALL)
    play_developer(engine, next_run(engine, "developer"), "a.py")
    review(engine)
    verify(engine)
    wait_for(lambda: live.get(f"/api/features/{fid}/tickets?system=true").json()[-1]["system"], "check started")
    r = live.post(f"/api/features/{fid}/tickets", json={"title": "Late", "what_to_build": "x"})
    assert r.status_code == 409 and "whole-feature check" in r.json()["detail"]
