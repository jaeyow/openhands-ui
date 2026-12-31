"""A ticket does not start until the tickets it is blocked by are completed (ticket 19)."""
from fastapi.testclient import TestClient

from factory.app import create_app
from tests.fake_engine import FakeEngine
from tests.test_gate_review import events
from tests.test_runner import (
    approved_feature, live, live_settings, next_run, play_developer, product_url, push_remote, github, review,
    verify, wait_for,
)


def tickets(live, fid):
    return live.get(f"/api/features/{fid}/tickets").json()


def test_a_ticket_moved_ahead_of_its_blocker_waits_for_it(live, engine):
    fid = approved_feature(live, engine)                       # 2 is blocked by 1; 3 by 1 and 2
    d1 = next_run(engine, "developer")
    live.post(f"/api/features/{fid}/tickets/reorder", json={"order": [3, 2]})   # 3 first, but it needs 2
    play_developer(engine, d1, "a.py")
    review(engine)
    verify(engine)
    d2 = next_run(engine, "developer", [d1])
    assert "Settings toggle" in engine.runs[d2]["prompt"]       # ticket 2 runs, not ticket 3


def test_a_deleted_blocker_no_longer_blocks(live, engine):
    fid = approved_feature(live, engine)
    d1 = next_run(engine, "developer")
    assert live.delete(f"/api/features/{fid}/tickets/2").status_code == 200   # ticket 3 was blocked by 1 and 2
    play_developer(engine, d1, "a.py")
    review(engine)
    verify(engine)
    d2 = next_run(engine, "developer", [d1])
    assert "Write the docs" in engine.runs[d2]["prompt"]


def test_tickets_blocked_by_each_other_stop_with_a_message_naming_them(live_settings, tmp_path):
    root = tmp_path / "root"
    (root / "tickets").mkdir(parents=True)
    for n, other in ((1, 2), (2, 1)):
        (root / "tickets" / f"0{n}-t.md").write_text(
            f"# {n}: Ticket {n}\n\n**What to build:** Do {n}.\n\n**Blocked by:** {other}\n\n- [ ] works\n")
    live_settings.import_root = str(root)
    with TestClient(create_app(live_settings, FakeEngine())) as c:
        _check_cycle(c)


def _check_cycle(c):
    fid = c.post("/api/import/tickets", json={"folder": "tickets"}).json()["feature_id"]
    assert c.post(f"/api/features/{fid}/start").status_code == 200
    f = wait_for(lambda: (x := c.get(f"/api/features/{fid}").json())["status"] == "waiting_on_me" and x, "stopped")
    msg = f["attention"]["message"]
    assert "ticket 1" in msg and "ticket 2" in msg and "waiting" in msg


def test_a_new_ticket_can_name_the_tickets_it_waits_for(live, engine):
    fid = approved_feature(live, engine)
    ok = live.post(f"/api/features/{fid}/tickets", json={"title": "Late", "what_to_build": "x", "blocked_by": [3]})
    assert ok.status_code == 201 and ok.json()["blocked_by"] == [3]
    bad = live.post(f"/api/features/{fid}/tickets", json={"title": "Bad", "what_to_build": "x", "blocked_by": [42]})
    assert bad.status_code == 422


def test_a_blocked_stop_can_be_fixed_by_editing_the_blockers(live_settings, tmp_path):
    root = tmp_path / "root"
    (root / "tickets").mkdir(parents=True)
    for n, other in ((1, 2), (2, 1)):
        (root / "tickets" / f"0{n}-t.md").write_text(
            f"# {n}: Ticket {n}\n\n**What to build:** Do {n}.\n\n**Blocked by:** {other}\n\n- [ ] works\n")
    live_settings.import_root = str(root)
    engine = FakeEngine()
    with TestClient(create_app(live_settings, engine)) as c:
        fid = c.post("/api/import/tickets", json={"folder": "tickets"}).json()["feature_id"]
        c.post(f"/api/features/{fid}/start")
        wait_for(lambda: c.get(f"/api/features/{fid}").json()["status"] == "waiting_on_me", "stopped")
        assert c.put(f"/api/features/{fid}/tickets/1", json={"blocked_by": [1]}).status_code == 422   # not itself
        assert c.put(f"/api/features/{fid}/tickets/1", json={"blocked_by": [99]}).status_code == 422
        assert c.put(f"/api/features/{fid}/tickets/1", json={"blocked_by": []}).status_code == 200
        wait_for(lambda: c.get(f"/api/features/{fid}").json()["status"] == "active", "building again")
        wait_for(lambda: any(r["prompt"].startswith("You are the Developer") for r in engine.runs.values()),
                 "a developer starts")
