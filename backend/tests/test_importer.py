"""Importing ticket files as board cards (the factory's own build tickets can be watched on its own board)."""
import pathlib
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from factory.app import create_app
from factory.importer import ImportError_, parse_ticket_file
from tests.fake_engine import FakeEngine
from tests.test_runner import live, live_settings, product_url, push_remote, github, wait_for  # noqa: F401

REPO = pathlib.Path(__file__).resolve().parents[2]
REAL = REPO / "docs" / "tickets"
COUNT = len(list(REAL.glob("*.md")))  # the real ticket files; grows as tickets are written


def client(settings, root):
    settings.import_root = str(root)
    return TestClient(create_app(settings, FakeEngine()))


def test_every_real_ticket_file_parses():
    files = sorted(REAL.glob("*.md"))
    assert len(files) == COUNT
    parsed = [parse_ticket_file(f.read_text(), f.name) for f in files]
    assert [t.seq for t in parsed] == list(range(1, COUNT + 1))
    assert all(t.title and t.body and t.acceptance for t in parsed)
    by = {t.seq: t for t in parsed}
    assert by[1].blocked_by == [] and by[2].blocked_by == [1] and by[16].blocked_by == [12, 13, 14, 15]
    assert by[17].blocked_by == [6] and by[1].title == "Walking skeleton"
    assert by[10].acceptance[0].startswith("Each Cap triggers a stop")


@pytest.mark.parametrize("text,msg", [
    ("no heading here", "no '# NN: Title' heading"),
    ("# 3: Title\n\n**Blocked by:** None\n", "What to build"),
])
def test_a_malformed_file_is_reported_by_name(text, msg):
    with pytest.raises(ImportError_, match=msg):
        parse_ticket_file(text, "docs/tickets/bad.md")


def test_importing_the_real_ticket_folder_puts_cards_on_the_board(settings):
    c = client(settings, REPO)
    r = c.post("/api/import/tickets", json={"folder": "docs/tickets", "title": "Build the software factory"})
    assert r.status_code == 200 and r.json()["created"] == COUNT and r.json()["unchanged"] == 0
    fid = r.json()["feature_id"]
    f = c.get(f"/api/features/{fid}").json()
    assert (f["title"], f["step"], f["status"]) == ("Build the software factory", "imported", "active")
    tickets = c.get(f"/api/features/{fid}/tickets").json()
    assert [t["seq"] for t in tickets] == list(range(1, COUNT + 1)) and {t["stage"] for t in tickets} == {"todo"}
    t16 = tickets[15]
    assert t16["blocked_by"] == [12, 13, 14, 15] and len(t16["acceptance"]) == 5
    assert t16["source"] == "docs/tickets/16-end-to-end-proofs-on-sandbox.md"
    assert c.get("/api/features").json()[0]["id"] == fid
    assert [e["kind"] for e in c.get(f"/api/features/{fid}/events").json()][-1] == "import.done"


def test_importing_again_is_safe_and_picks_up_edits_without_touching_progress(settings, tmp_path):
    root = tmp_path / "imports"
    shutil.copytree(REAL, root / "tickets")
    c = client(settings, root)
    first = c.post("/api/import/tickets", json={"folder": "tickets"}).json()
    fid = first["feature_id"]
    store = c.app.state.store
    store.db.execute("UPDATE tickets SET stage='completed' WHERE seq=3")        # progress made since
    again = c.post("/api/import/tickets", json={"folder": "tickets"}).json()
    assert again["feature_id"] == fid and (again["created"], again["updated"], again["unchanged"]) == (0, 0, COUNT)
    assert len(c.get("/api/features").json()) == 1                                # no second feature, no duplicates
    path = root / "tickets" / "05-ticket-set-and-approval.md"
    path.write_text(path.read_text().replace("Ticket set and approval", "Ticket set, approved").replace("- [ ] Ticket set screen lists", "- [ ] A new criterion\n- [ ] Ticket set screen lists"))
    third = c.post("/api/import/tickets", json={"folder": "tickets"}).json()
    assert (third["created"], third["updated"], third["unchanged"]) == (0, 1, COUNT - 1)
    t = {x["seq"]: x for x in c.get(f"/api/features/{fid}/tickets").json()}
    assert t[5]["title"] == "Ticket set, approved" and t[5]["acceptance"][0] == "A new criterion"
    assert t[3]["stage"] == "completed"                                           # the edit did not reset progress
    (root / "tickets" / "17-ticket-file-importer.md").unlink()
    assert c.post("/api/import/tickets", json={"folder": "tickets"}).json()["unchanged"] == COUNT - 1
    assert len(c.get(f"/api/features/{fid}/tickets").json()) == COUNT               # a removed file never deletes a card


def test_importing_runs_nothing_and_a_start_is_the_owners_decision(live, engine, tmp_path):
    root = tmp_path / "imports"
    shutil.copytree(REAL, root / "tickets")
    live.app.state.runner._settings.import_root = str(root)
    live.app.state.runner  # the worker is running
    r = live.post("/api/import/tickets", json={"folder": "tickets"})
    fid = r.json()["feature_id"]
    time.sleep(0.5)
    assert engine.runs == {} and engine.calls == []                               # nothing started by itself
    assert live.get(f"/api/features/{fid}").json()["step"] == "imported"
    assert live.post("/api/features/99/start").status_code == 404
    assert live.post(f"/api/features/{fid}/start").status_code == 200            # the Owner decides
    assert live.get(f"/api/features/{fid}").json()["step"] == "building"
    wait_for(lambda: engine.runs, "the first ticket to start")
    first = next(iter(engine.runs.values()))
    assert "Walking skeleton" in first["prompt"] and first["workspace"].endswith("ticket-1")
    assert live.post(f"/api/features/{fid}/start").status_code == 409            # already started


def test_a_normal_feature_cannot_be_started_this_way(settings, tmp_path):
    c = client(settings, tmp_path)
    fid = c.post("/api/features", json={"idea": "x"}).json()["id"]
    assert c.post(f"/api/features/{fid}/start").status_code == 409


@pytest.mark.parametrize("folder", ["../etc", "/etc", "tickets/../../..", "missing"])
def test_folders_outside_the_import_location_or_missing_are_refused(settings, tmp_path, folder):
    (tmp_path / "tickets").mkdir()
    c = client(settings, tmp_path)
    r = c.post("/api/import/tickets", json={"folder": folder})
    assert r.status_code == 400


def test_bad_folders_are_explained(settings, tmp_path):
    root = tmp_path
    (root / "empty").mkdir()
    (root / "dup").mkdir()
    (root / "dup" / "01-a.md").write_text("# 1: A\n\n**What to build:** x\n\n**Blocked by:** None\n\n- [ ] ok\n")
    (root / "dup" / "02-b.md").write_text("# 1: B\n\n**What to build:** y\n\n**Blocked by:** None\n\n- [ ] ok\n")
    (root / "unknown").mkdir()
    (root / "unknown" / "01-a.md").write_text("# 1: A\n\n**What to build:** x\n\n**Blocked by:** 9\n\n- [ ] ok\n")
    c = client(settings, root)
    assert "no ticket files" in c.post("/api/import/tickets", json={"folder": "empty"}).json()["detail"]
    assert "same ticket number" in c.post("/api/import/tickets", json={"folder": "dup"}).json()["detail"]
    assert "blocked by ticket 9" in c.post("/api/import/tickets", json={"folder": "unknown"}).json()["detail"]


def test_importing_again_does_not_bring_back_a_ticket_the_owner_deleted(settings, tmp_path):
    root = tmp_path / "root"
    (root / "tickets").mkdir(parents=True)
    for n in (1, 2):
        (root / "tickets" / f"0{n}-t.md").write_text(
            f"# {n}: Ticket {n}\n\n**What to build:** Do {n}.\n\n**Blocked by:** None\n\n- [ ] works\n")
    c = client(settings, root)
    fid = c.post("/api/import/tickets", json={"folder": "tickets"}).json()["feature_id"]
    assert c.delete(f"/api/features/{fid}/tickets/2").status_code == 200
    again = c.post("/api/import/tickets", json={"folder": "tickets"}).json()
    assert again["created"] == 0
    assert [t["seq"] for t in c.get(f"/api/features/{fid}/tickets").json()] == [1]
