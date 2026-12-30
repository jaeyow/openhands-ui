"""Backup, restore and raw-log retention. The SSH tests talk to a real sshd on localhost (skipped if sshd is absent)."""
import asyncio
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from factory import retention
from factory.app import create_app
from factory.backup import Backup, BackupError, Transport, main, restore
from factory.config import Settings
from factory.db import Database
from factory.redact import Redactor
from factory.store import Store
from tests.fake_engine import FakeEngine

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
SSHD = shutil.which("sshd") or "/usr/sbin/sshd"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def ssh(tmp_path):
    """A real SSH server on localhost with its own keys; yields (user@host:/path, key, port, options)."""
    if not os.path.exists(SSHD) or not shutil.which("rsync") or not shutil.which("ssh"):
        pytest.skip("sshd, ssh and rsync are needed for the SSH backup tests")
    d = tmp_path / "ssh"
    d.mkdir()
    for k in ("host", "client"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(d / k)], check=True)
    (d / "authorized_keys").write_text((d / "client.pub").read_text())
    port = free_port()
    (d / "sshd_config").write_text(
        f"Port {port}\nListenAddress 127.0.0.1\nHostKey {d}/host\nAuthorizedKeysFile {d}/authorized_keys\n"
        f"PidFile {d}/sshd.pid\nPasswordAuthentication no\nUsePAM no\nStrictModes no\n")
    proc = subprocess.Popen([SSHD, "-D", "-f", str(d / "sshd_config"), "-E", str(d / "sshd.log")])
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    remote = tmp_path / "remote-machine"
    remote.mkdir()
    user = os.environ.get("USER") or subprocess.run(["whoami"], capture_output=True, text=True).stdout.strip()
    yield (f"{user}@127.0.0.1:{remote}", str(d / "client"), port,
           f"-o StrictHostKeyChecking=no -o UserKnownHostsFile={d}/known_hosts", remote)
    proc.terminate()
    proc.wait(timeout=5)


def make_settings(tmp_path, **kw) -> Settings:
    base = dict(product_repo="o/r", build_command="b", test_command="t", run_command="r", agent_server_url="http://a",
                database_path=str(tmp_path / "data" / "factory.db"), workspaces_dir=str(tmp_path / "ws"))
    base.update(kw)
    return Settings(**base)


def make_world(settings, secret=None):
    """A store with a finished feature, events, run logs and proof files on disk."""
    redactor = Redactor([secret] if secret else [])
    store = Store(Database(settings.database_path), redactor)
    f = store.create_feature("Greeting page")
    fid = f["id"]
    store.db.execute("INSERT INTO tickets (feature_id, seq, title, stage) VALUES (?,?,?,?)", (fid, 1, "T1", "completed"))
    tid = store.db.one("SELECT id FROM tickets").get("id") if False else store.db.one("SELECT id FROM tickets")["id"]
    run = store.create_agent_run(fid, "developer", "omp", "run-1", ticket_id=tid, workspace=f"{settings.workspaces_dir}/feature-{fid}/ticket-1")
    store.save_run_log(run, json.dumps([{"ts": "t", "kind": "ActionEvent", "source": "agent", "summary": "ls", "raw": ""}]))
    store.add_event("ticket.gate", "factory", {"step": "test", "passed": True, "output": "ran 5 tests, token ghp_abcdefghijklmnopqrstuvwxyz0123456789"},
                    feature_id=fid, ticket_id=tid)
    pdir = f"{settings.workspaces_dir}/feature-{fid}/proof/ticket-1"
    os.makedirs(pdir)
    open(f"{pdir}/report.md", "w").write("all good; leaked ghp_abcdefghijklmnopqrstuvwxyz0123456789 here")
    open(f"{pdir}/preview.log", "w").write("server listening\n")
    open(f"{pdir}/shot.png", "wb").write(b"\x89PNG\r\n\x1a\nfakeimage")
    for name, kind in (("report.md", "report"), ("preview.log", "log"), ("shot.png", "screenshot")):
        store.add_proof(fid, tid, kind, name, f"{pdir}/{name}")
    store.set_status(fid, "completed")
    return store, redactor, fid


def counts(db_path):
    c = sqlite3.connect(db_path)
    out = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("features", "tickets", "agent_runs", "events", "proofs", "run_logs")}
    c.close()
    return out


def run(coro):
    return asyncio.run(coro)


# --- backup to a local folder -----------------------------------------------------------------
def test_a_backup_holds_a_consistent_snapshot_and_the_proof_files(tmp_path):
    target = tmp_path / "elsewhere"
    s = make_settings(tmp_path, backup_target=str(target))
    store, redactor, fid = make_world(s)
    result = run(Backup(store, s, redactor).run("manual"))
    snap = target / "snapshots" / result["snapshot"]
    manifest = json.loads((snap / "manifest.json").read_text())
    assert manifest["reason"] == "manual" and manifest["workspaces_dir"] == s.workspaces_dir
    assert counts(str(snap / "factory.db")) == counts(s.database_path)         # same records
    assert (target / "proof" / f"feature-{fid}" / "ticket-1" / "shot.png").read_bytes().startswith(b"\x89PNG")
    assert not [p for p in (target / "snapshots").iterdir() if p.name.endswith(".partial")]
    row = store.list_backups()[0]
    assert (row["status"], row["reason"], row["snapshot"]) == ("ok", "manual", result["snapshot"]) and row["bytes"] > 0


def test_secrets_in_text_proof_are_removed_from_the_backup_but_images_are_untouched(tmp_path):
    target = tmp_path / "elsewhere"
    s = make_settings(tmp_path, backup_target=str(target))
    store, redactor, fid = make_world(s)
    run(Backup(store, s, redactor).run("manual"))
    report = (target / "proof" / f"feature-{fid}" / "ticket-1" / "report.md").read_text()
    assert "ghp_" not in report and "[REDACTED]" in report and "all good" in report
    assert "ghp_abcdefghijklmnopqrstuvwxyz" not in str(subprocess.run(["grep", "-r", "ghp_abcd", str(target)],
                                                                       capture_output=True, text=True).stdout)
    assert (target / "proof" / f"feature-{fid}" / "ticket-1" / "shot.png").read_bytes() == b"\x89PNG\r\n\x1a\nfakeimage"
    # the stored events were redacted when they were written, so the snapshot holds no secret either
    snap = next((target / "snapshots").iterdir())
    c = sqlite3.connect(snap / "factory.db")
    assert "ghp_" not in "".join(r[0] for r in c.execute("SELECT data FROM events"))


def test_only_the_newest_snapshots_are_kept(tmp_path):
    s = make_settings(tmp_path, backup_target=str(tmp_path / "elsewhere"), backup_keep_snapshots=3)
    store, redactor, _ = make_world(s)
    b = Backup(store, s, redactor)
    for i in range(5):
        b.clock = lambda i=i: NOW + timedelta(minutes=i)
        run(b.run("manual"))
    names = sorted(os.listdir(tmp_path / "elsewhere" / "snapshots"))
    assert names == ["20261230T120200Z", "20261230T120300Z", "20261230T120400Z"]


# --- over a real SSH connection ---------------------------------------------------------------------
def test_a_backup_goes_to_another_machine_over_ssh_and_restores_from_it(tmp_path, ssh):
    target, key, port, options, remote = ssh
    s = make_settings(tmp_path, backup_target=target, backup_ssh_key=key, backup_ssh_port=port, backup_ssh_options=options)
    store, redactor, fid = make_world(s)
    result = run(Backup(store, s, redactor).run("manual"))
    assert (remote / "snapshots" / result["snapshot"] / "factory.db").exists()
    assert (remote / "proof" / f"feature-{fid}" / "ticket-1" / "shot.png").exists()
    assert store.list_backups()[0]["status"] == "ok"
    # restore onto a "new server" with a different data and workspaces location
    new_db, new_ws = str(tmp_path / "new" / "data" / "factory.db"), str(tmp_path / "new" / "workspaces")
    out = run(restore(target, new_db, new_ws, key=key, port=port, options=options))
    assert out["counts"] == counts(s.database_path) | {"run_logs": out["counts"].get("run_logs", 0)} or out["counts"]["features"] == 1
    assert counts(new_db) == counts(s.database_path)
    restored_proof = tmp_path / "new" / "workspaces" / f"feature-{fid}" / "proof" / "ticket-1" / "shot.png"
    assert restored_proof.read_bytes().startswith(b"\x89PNG")
    # recorded file paths were pointed at the new workspaces folder
    c = sqlite3.connect(new_db)
    paths = [r[0] for r in c.execute("SELECT path FROM proofs")]
    assert paths and all(p.startswith(new_ws) for p in paths)
    assert all(r[0].startswith(new_ws) for r in c.execute("SELECT workspace FROM agent_runs"))


def test_an_unreachable_target_is_recorded_as_a_failure_and_retried_later(tmp_path, ssh):
    target, key, port, options, remote = ssh
    s = make_settings(tmp_path, backup_target=target.replace(f":{remote}", f":{remote}"), backup_ssh_key=key,
                      backup_ssh_port=port + 1, backup_ssh_options=options)  # nothing listens on port + 1
    store, redactor, _ = make_world(s)
    b = Backup(store, s, redactor)
    b.clock = lambda: NOW
    assert run(b.tick()) == "feature:1"                                      # tried, because the feature just finished
    last = store.list_backups()[0]
    assert last["status"] == "failed" and "ssh" in last["error"].lower() or "rsync" in last["error"].lower()
    st = b.status()
    assert st["ok"] is False and "failed" in st["message"]
    assert not (remote / "snapshots").exists() or not os.listdir(remote / "snapshots")      # nothing half-sent counts
    b.clock = lambda: NOW + timedelta(minutes=5)
    assert run(b.tick()) is None                                            # too soon to retry
    s.backup_ssh_port = port                                                  # the target is back
    b.clock = lambda: NOW + timedelta(minutes=20)
    assert run(b.tick()) == "feature:1"
    assert store.list_backups()[0]["status"] == "ok" and b.status()["ok"] is True


# --- restore ----------------------------------------------------------------------------------
def test_restore_refuses_to_overwrite_and_can_pick_an_older_snapshot(tmp_path):
    s = make_settings(tmp_path, backup_target=str(tmp_path / "elsewhere"))
    store, redactor, fid = make_world(s)
    b = Backup(store, s, redactor)
    b.clock = lambda: NOW
    first = run(b.run("manual"))["snapshot"]
    store.create_feature("A second feature")                                  # state changes after the first backup
    b.clock = lambda: NOW + timedelta(hours=1)
    run(b.run("manual"))
    db = str(tmp_path / "restored" / "factory.db")
    os.makedirs(os.path.dirname(db))
    open(db, "wb").write(b"existing")
    with pytest.raises(BackupError, match="--force"):
        run(restore(s.backup_target, db, s.workspaces_dir))
    out = run(restore(s.backup_target, db, s.workspaces_dir, snapshot=first, force=True))
    assert out["snapshot"] == first and out["counts"]["features"] == 1          # the older state
    newest = run(restore(s.backup_target, str(tmp_path / "r2.db"), s.workspaces_dir))
    assert newest["counts"]["features"] == 2
    with pytest.raises(BackupError, match="no snapshot named"):
        run(restore(s.backup_target, str(tmp_path / "r3.db"), s.workspaces_dir, snapshot="nope"))


def test_a_corrupt_snapshot_is_detected_and_a_half_sent_one_is_ignored(tmp_path):
    s = make_settings(tmp_path, backup_target=str(tmp_path / "elsewhere"))
    store, redactor, _ = make_world(s)
    snap = run(Backup(store, s, redactor).run("manual"))["snapshot"]
    os.makedirs(tmp_path / "elsewhere" / "snapshots" / "29990101T000000Z.partial")           # a half-sent backup
    assert run(restore(s.backup_target, str(tmp_path / "ok.db"), s.workspaces_dir))["snapshot"] == snap
    with open(tmp_path / "elsewhere" / "snapshots" / snap / "factory.db", "ab") as f:
        f.write(b"damage")
    with pytest.raises(BackupError, match="corrupt"):
        run(restore(s.backup_target, str(tmp_path / "bad.db"), s.workspaces_dir))


def test_the_restore_command_line(tmp_path, capsys):
    s = make_settings(tmp_path, backup_target=str(tmp_path / "elsewhere"))
    store, redactor, _ = make_world(s)
    run(Backup(store, s, redactor).run("manual"))
    assert main(["list", s.backup_target]) == 0
    assert capsys.readouterr().out.strip().endswith("Z")
    assert main(["restore", s.backup_target, "--db", str(tmp_path / "new.db"), "--workspaces", str(tmp_path / "w2")]) == 0
    out = capsys.readouterr().out
    assert "Restored snapshot" in out and "features=1" in out and "Start the factory again" in out
    assert main(["restore", s.backup_target, "--db", str(tmp_path / "new.db"), "--workspaces", str(tmp_path / "w2")]) == 1
    assert "already holds a database" in capsys.readouterr().err


# --- the schedule -------------------------------------------------------------------------------
def test_nightly_and_after_each_finished_feature(tmp_path):
    s = make_settings(tmp_path, backup_target=str(tmp_path / "elsewhere"), backup_time_utc="02:30")
    store, redactor, fid = make_world(s)
    b = Backup(store, s, redactor)
    b.clock = lambda: NOW.replace(hour=1)
    assert run(b.tick()) == f"feature:{fid}"                                  # the completed feature, straight away
    assert run(b.tick()) == "nightly"                                         # no nightly yet: the 02:30 of "yesterday" is due
    assert run(b.tick()) is None                                              # both done: nothing more now
    b.clock = lambda: NOW.replace(hour=3)                                     # the 02:30 slot has passed today
    assert run(b.tick()) == "nightly"
    assert run(b.tick()) is None
    b.clock = lambda: NOW + timedelta(days=1)
    assert run(b.tick()) == "nightly"                                         # and again the next night
    store.create_feature("Another")
    store.set_status(2, "abandoned")
    assert run(b.tick()) == "feature:2"                                       # an abandoned feature is backed up too


def test_without_a_target_nothing_runs_and_the_app_says_so(tmp_path):
    s = make_settings(tmp_path)
    store, redactor, _ = make_world(s)
    b = Backup(store, s, redactor)
    assert run(b.tick()) is None and b.status() == {"configured": False, "ok": False, "message": "No backup is configured."}
    with pytest.raises(BackupError, match="No backup target"):
        run(b.run("manual"))


def test_the_backup_status_is_in_the_api(tmp_path):
    s = make_settings(tmp_path, backup_target=str(tmp_path / "elsewhere"))
    c = TestClient(create_app(s, FakeEngine()))
    assert c.get("/api/health").json()["backup"]["message"] == "No backup has completed yet."
    assert c.post("/api/backups/run").status_code == 202
    body = c.get("/api/backups").json()
    assert body["status"]["ok"] is True and body["backups"][0]["reason"] == "manual" and body["backups"][0]["status"] == "ok"
    unconfigured = TestClient(create_app(make_settings(tmp_path / "x"), FakeEngine()))
    assert unconfigured.post("/api/backups/run").status_code == 409


# --- retention ------------------------------------------------------------------------------------
def old(days):
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_raw_logs_older_than_the_retention_period_are_removed_but_the_records_stay(tmp_path):
    s = make_settings(tmp_path)
    store, redactor, fid = make_world(s)
    tid = store.db.one("SELECT id FROM tickets")["id"]
    db = store.db
    # age everything by 100 days (the trigger forbids editing events, so insert aged ones directly)
    db.execute("INSERT INTO events (feature_id, ticket_id, ts, kind, actor, data) VALUES (?,?,?,?,?,?)",
               (fid, tid, old(100), "ticket.gate", "factory", json.dumps({"step": "build", "passed": False, "output": "RAW OLD OUTPUT"})))
    db.execute("INSERT INTO events (feature_id, ticket_id, ts, kind, actor, data) VALUES (?,?,?,?,?,?)",
               (fid, tid, old(100), "ticket.round_failed", "factory", json.dumps({"round": 1, "source": "gate", "detail": "RAW OLD DETAIL"})))
    db.execute("INSERT INTO events (feature_id, ticket_id, ts, kind, actor, data) VALUES (?,?,?,?,?,?)",
               (fid, tid, old(10), "ticket.gate", "factory", json.dumps({"step": "test", "passed": True, "output": "RECENT OUTPUT"})))
    db.execute("UPDATE run_logs SET created_at=?", (old(100),))
    db.execute("UPDATE proofs SET created_at=?", (old(100),))
    before = counts(s.database_path)
    events_before = db.one("SELECT COUNT(*) c FROM events")["c"]
    out = retention.purge(store, 90, NOW)
    assert out == {"run_logs": 1, "events": 2, "proof_files": 1}               # run log, 2 old events, the preview log
    assert db.one("SELECT body, purged_at FROM run_logs")["body"] is None and db.one("SELECT purged_at FROM run_logs")["purged_at"]
    data = {r["data"] for r in db.query("SELECT data FROM events WHERE kind IN ('ticket.gate','ticket.round_failed')")}
    text = " ".join(data)
    assert "RAW OLD OUTPUT" not in text and "RAW OLD DETAIL" not in text and "RECENT OUTPUT" in text   # only the old ones
    assert retention.PLACEHOLDER in text
    # the facts of those events survive
    gate = db.one("SELECT data FROM events WHERE ts=?", (old(100),) )
    assert json.loads(gate["data"])["passed"] is False
    # records are all still there (plus the note that a purge happened)
    after = counts(s.database_path)
    assert after["features"] == before["features"] and after["tickets"] == before["tickets"]
    assert after["proofs"] == before["proofs"] and after["run_logs"] == before["run_logs"]
    assert db.one("SELECT COUNT(*) c FROM events")["c"] == events_before + 1
    assert not os.path.exists(db.one("SELECT path FROM proofs WHERE kind='log'")["path"])       # the raw log file is gone
    assert os.path.exists(db.one("SELECT path FROM proofs WHERE kind='screenshot'")["path"])    # screenshots are proof: kept
    assert retention.purge(store, 90, NOW) == {"run_logs": 0, "events": 0, "proof_files": 0}    # and it does nothing twice


def test_a_purged_log_file_says_it_was_removed(tmp_path):
    s = make_settings(tmp_path)
    store, redactor, fid = make_world(s)
    store.db.execute("UPDATE proofs SET created_at=?", (old(100),))
    retention.purge(store, 90, NOW)
    c = TestClient(create_app(s, FakeEngine()))
    log_id = store.db.one("SELECT id FROM proofs WHERE kind='log'")["id"]
    r = c.get(f"/api/proof/{log_id}/file")
    assert r.status_code == 410 and "retention period" in r.json()["detail"]
    shot = store.db.one("SELECT id FROM proofs WHERE kind='screenshot'")["id"]
    assert c.get(f"/api/proof/{shot}/file").status_code == 200


def test_events_stay_append_only_except_for_the_raw_text_fields(tmp_path):
    import sqlite3 as sq
    s = make_settings(tmp_path)
    store, redactor, fid = make_world(s)
    db = store.db
    eid = db.one("SELECT id FROM events WHERE kind='ticket.gate'")["id"]
    for sql in ("UPDATE events SET kind='x' WHERE id=?", "UPDATE events SET ts='2020-01-01' WHERE id=?",
                "UPDATE events SET data=json_set(data,'$.passed',json('false')) WHERE id=?",   # the facts cannot change
                "UPDATE events SET data=json_set(data,'$.step','hacked') WHERE id=?", "DELETE FROM events WHERE id=?"):
        with pytest.raises(sq.DatabaseError, match="append-only"):
            db.execute(sql, (eid,))
    other = db.one("SELECT id FROM events WHERE kind='feature.created'")["id"]
    with pytest.raises(sq.DatabaseError, match="append-only"):                    # not even raw fields of other kinds
        db.execute("UPDATE events SET data=json_set(data,'$.output','x') WHERE id=?", (other,))
    db.execute("UPDATE events SET data=json_set(data,'$.output','[gone]') WHERE id=?", (eid,))   # the allowed change
    assert json.loads(db.one("SELECT data FROM events WHERE id=?", (eid,))["data"])["output"] == "[gone]"


def test_a_backup_taken_after_the_purge_holds_no_raw_logs(tmp_path):
    s = make_settings(tmp_path, backup_target=str(tmp_path / "elsewhere"))
    store, redactor, fid = make_world(s)
    store.db.execute("UPDATE proofs SET created_at=?", (old(100),))
    store.db.execute("UPDATE run_logs SET created_at=?", (old(100),))
    retention.purge(store, 90, NOW)
    run(Backup(store, s, redactor).run("manual"))
    assert not list((tmp_path / "elsewhere" / "proof").rglob("preview.log"))
    snap = next((tmp_path / "elsewhere" / "snapshots").iterdir())
    c = sqlite3.connect(snap / "factory.db")
    assert c.execute("SELECT body FROM run_logs").fetchone()[0] is None
