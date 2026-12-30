"""Off-server backup, restore and the nightly schedule.

A backup is a consistent database snapshot plus the proof files (text proof redacted again), pushed with rsync over SSH
(or copied to a local folder) into `<target>/snapshots/<timestamp>/`, which is renamed into place only when complete.
Restore: `python -m factory.backup restore <target> --db /data/factory.db --workspaces /workspaces`.
"""
import argparse
import asyncio
import hashlib
import json
import os
import shlex
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Settings
from .redact import Redactor
from .store import Store

TEXT_PROOF = (".md", ".txt", ".log")


class BackupError(Exception):
    pass


def _is_remote(target: str) -> bool:
    # "user@host:/path" (but not a Windows drive or a plain local path)
    return ":" in target.split("/", 1)[0] and not target.startswith("/")


class Transport:
    """rsync over SSH to a remote target, or plain copies to a local folder."""

    def __init__(self, target: str, key: str = "", port: int = 22, options: str = ""):
        self.target, self.remote = target.rstrip("/"), _is_remote(target)
        if self.remote:
            self.host, self.path = self.target.split(":", 1)
        else:
            self.host, self.path = "", self.target
        ssh = ["ssh", "-o", "BatchMode=yes", "-p", str(port)] + shlex.split(options)
        if key:
            ssh += ["-i", key]
        self._ssh = ssh

    def _rsync_target(self, sub: str) -> str:
        return f"{self.host}:{self.path}/{sub}" if self.remote else f"{self.path}/{sub}"

    async def _run(self, *cmd: str) -> str:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await proc.communicate()
        if proc.returncode != 0:
            raise BackupError(f"{os.path.basename(cmd[0])} failed ({proc.returncode}): {err.decode().strip()[:400]}")
        return out.decode()

    async def shell(self, command: str) -> str:
        """Run a shell command on the target machine (or here, for a local target)."""
        if self.remote:
            return await self._run(*self._ssh, self.host, command)
        return await self._run("sh", "-c", command)

    async def push(self, local_dir: str, sub: str, delete: bool = False) -> None:
        if not self.remote:
            os.makedirs(os.path.join(self.path, sub), exist_ok=True)
        args = ["rsync", "-a", "--no-owner", "--no-group"] + (["--delete"] if delete else [])
        if self.remote:
            args += ["-e", " ".join(shlex.quote(a) for a in self._ssh)]
            await self.shell(f"mkdir -p {shlex.quote(self.path + '/' + sub)}")
        await self._run(*args, local_dir.rstrip("/") + "/", self._rsync_target(sub) + "/")

    async def pull(self, sub: str, local_dir: str) -> None:
        os.makedirs(local_dir, exist_ok=True)
        args = ["rsync", "-a"]
        if self.remote:
            args += ["-e", " ".join(shlex.quote(a) for a in self._ssh)]
        await self._run(*args, self._rsync_target(sub) + "/", local_dir.rstrip("/") + "/")

    async def listdir(self, sub: str) -> list[str]:
        out = await self.shell(f"ls -1 {shlex.quote(self.path + '/' + sub)} 2>/dev/null || true")
        return sorted(x for x in out.splitlines() if x)


def _copy_redacted(src: str, dst: str, redactor: Redactor) -> int:
    """Copy a proof tree; text files go through the redactor, so a backup of logs holds no secrets."""
    count = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for name in files:
            s, d = os.path.join(root, name), os.path.join(dst, rel, name)
            if name.lower().endswith(TEXT_PROOF):
                with open(s, errors="replace") as f:
                    text = redactor.redact(f.read())
                with open(d, "w") as f:
                    f.write(text)
            else:
                shutil.copy2(s, d)
            count += 1
    return count


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Backup:
    def __init__(self, store: Store, settings: Settings, redactor: Redactor):
        self._store, self._s, self._redactor = store, settings, redactor
        self.clock = lambda: datetime.now(timezone.utc)  # replaceable in tests
        self._lock = asyncio.Lock()

    def configured(self) -> bool:
        return bool(self._s.backup_target)

    def _transport(self) -> Transport:
        return Transport(self._s.backup_target, self._s.backup_ssh_key, self._s.backup_ssh_port,
                         self._s.backup_ssh_options)

    async def run(self, reason: str) -> dict:
        """Make one backup. Always leaves a record, whether it worked or not."""
        if not self.configured():
            raise BackupError("No backup target is configured (FACTORY_BACKUP_TARGET).")
        async with self._lock:
            stamp = lambda: self.clock().astimezone(timezone.utc).isoformat()  # noqa: E731  one clock for all times
            backup_id = self._store.start_backup(reason, self._s.backup_target, stamp())
            try:
                result = await self._run(reason)
            except Exception as exc:  # recorded, never raised past the scheduler
                self._store.finish_backup(backup_id, False, stamp(), error=f"{type(exc).__name__}: {exc}")
                raise
            self._store.finish_backup(backup_id, True, stamp(), result["snapshot"], result["bytes"])
            return result

    async def _run(self, reason: str) -> dict:
        now = self.clock()
        name = now.strftime("%Y%m%dT%H%M%SZ")
        t = self._transport()
        stage = tempfile.mkdtemp(prefix="factory-backup-", dir=str(Path(self._s.database_path).parent))
        try:
            snap = os.path.join(stage, "snapshot")
            os.makedirs(snap)
            self._store.db.snapshot(os.path.join(snap, "factory.db"))
            proof = os.path.join(stage, "proof")
            os.makedirs(proof)
            files = 0
            ws = Path(self._s.workspaces_dir)
            for d in sorted(ws.glob("feature-*/proof")):
                files += _copy_redacted(str(d), os.path.join(proof, d.parent.name), self._redactor)
            conn = sqlite3.connect(os.path.join(snap, "factory.db"))
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            conn.close()
            if ok != "ok":
                raise BackupError(f"the database snapshot failed its integrity check: {ok}")
            size = os.path.getsize(os.path.join(snap, "factory.db"))
            manifest = {"format": 1, "created_at": now.isoformat(), "reason": reason, "schema_version": version,
                        "workspaces_dir": self._s.workspaces_dir, "db_sha256": _sha256(os.path.join(snap, "factory.db")),
                        "proof_files": files}
            with open(os.path.join(snap, "manifest.json"), "w") as f:
                json.dump(manifest, f, indent=2)
            # The snapshot is sent to a ".partial" name and renamed only when complete, so a half-sent backup
            # is never mistaken for a good one.
            await t.push(snap, f"snapshots/{name}.partial")
            await t.shell(f"mv {shlex.quote(t.path + f'/snapshots/{name}.partial')} {shlex.quote(t.path + f'/snapshots/{name}')}")
            await t.push(proof, "proof", delete=True)  # the proof folder mirrors the current state
            names = [n for n in await t.listdir("snapshots") if not n.endswith(".partial")]
            for old in names[: max(0, len(names) - self._s.backup_keep_snapshots)]:
                await t.shell(f"rm -rf {shlex.quote(t.path + '/snapshots/' + old)}")
            return {"snapshot": name, "bytes": size, "proof_files": files}
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    # --- the schedule ------------------------------------------------------------------------
    async def tick(self) -> str | None:
        """Called often and cheap. Starts a backup when one is due; returns the reason it ran, if any."""
        if not self.configured():
            return None
        now = self.clock()
        last_fail = self._store.last_backup("failed")
        last_any = self._store.last_backup()
        if last_any and last_any["status"] == "failed":
            when = datetime.fromisoformat(last_any["finished_at"].replace("Z", "+00:00"))
            if now - when < timedelta(minutes=self._s.backup_retry_minutes):
                return None  # wait before trying again after a failure
        reason = None
        pending = self._store.features_needing_backup()
        if pending:
            reason = f"feature:{pending[0]['id']}"
        else:
            hh, mm = (int(x) for x in self._s.backup_time_utc.split(":"))
            due = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if due > now:
                due -= timedelta(days=1)  # the most recent scheduled time
            last_ok = self._store.last_backup("ok", "nightly")
            ok_at = datetime.fromisoformat(last_ok["finished_at"].replace("Z", "+00:00")) if last_ok else None
            if ok_at is None or ok_at < due:
                reason = "nightly"
        if reason is None:
            return None
        try:
            await self.run(reason)
        except Exception:
            pass  # recorded in the backups table; retried after the retry delay
        return reason

    def status(self) -> dict:
        """For the app's health and the board: is the backup working?"""
        if not self.configured():
            return {"configured": False, "ok": False, "message": "No backup is configured."}
        ok, failed = self._store.last_backup("ok"), self._store.last_backup("failed")
        last = self._store.last_backup()
        if last and last["status"] == "failed":
            return {"configured": True, "ok": False, "last_ok": ok and ok["finished_at"],
                    "message": f"The last backup failed: {last['error']}"}
        if ok is None:
            return {"configured": True, "ok": False, "last_ok": None, "message": "No backup has completed yet."}
        age = self.clock() - datetime.fromisoformat(ok["finished_at"].replace("Z", "+00:00"))
        if age > timedelta(hours=36):
            return {"configured": True, "ok": False, "last_ok": ok["finished_at"],
                    "message": f"The last good backup is {int(age.total_seconds() // 3600)} hours old."}
        return {"configured": True, "ok": True, "last_ok": ok["finished_at"], "message": "Backups are up to date."}


# --- restore (a command, not part of the running app) ------------------------------------------
async def restore(target: str, db_path: str, workspaces_dir: str, snapshot: str | None = None, force: bool = False,
                  key: str = "", port: int = 22, options: str = "") -> dict:
    t = Transport(target, key, port, options)
    snapshots = [n for n in await t.listdir("snapshots") if not n.endswith(".partial")]
    if not snapshots:
        raise BackupError(f"no snapshots found in {target}")
    name = snapshot or snapshots[-1]
    if name not in snapshots:
        raise BackupError(f"no snapshot named {name}; available: {', '.join(snapshots[-5:])}")
    if os.path.exists(db_path) and os.path.getsize(db_path) > 0 and not force:
        raise BackupError(f"{db_path} already holds a database; stop the factory and pass --force to replace it")
    work = tempfile.mkdtemp(prefix="factory-restore-")
    try:
        await t.pull(f"snapshots/{name}", os.path.join(work, "snap"))
        await t.pull("proof", os.path.join(work, "proof"))
        manifest = json.load(open(os.path.join(work, "snap", "manifest.json")))
        db_file = os.path.join(work, "snap", "factory.db")
        if _sha256(db_file) != manifest["db_sha256"]:
            raise BackupError("the snapshot is corrupt (checksum mismatch); try an older one with --snapshot")
        conn = sqlite3.connect(db_file)
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError("the snapshot failed its integrity check")
        old, new = manifest["workspaces_dir"].rstrip("/"), workspaces_dir.rstrip("/")
        if old != new:  # the data moved: point the recorded file paths at the new place
            conn.execute("UPDATE proofs SET path = ? || substr(path, ?) WHERE path LIKE ? || '%'", (new, len(old) + 1, old))
            conn.execute("UPDATE agent_runs SET workspace = ? || substr(workspace, ?) WHERE workspace LIKE ? || '%'",
                         (new, len(old) + 1, old))
            conn.commit()
        counts = {tbl: conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                  for tbl in ("features", "tickets", "agent_runs", "events", "proofs")}
        conn.close()
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(db_path + suffix):
                os.remove(db_path + suffix)
        shutil.copy2(db_file, db_path)
        restored = 0
        proof_src = os.path.join(work, "proof")
        for feat in sorted(os.listdir(proof_src)) if os.path.isdir(proof_src) else []:
            dest = os.path.join(workspaces_dir, feat, "proof")
            shutil.copytree(os.path.join(proof_src, feat), dest, dirs_exist_ok=True)
            restored += sum(len(f) for _, _, f in os.walk(dest))
        return {"snapshot": name, "created_at": manifest["created_at"], "counts": counts, "proof_files": restored}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m factory.backup", description="Back up or restore the software factory.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("restore", help="restore a snapshot into an (empty) data folder")
    r.add_argument("target", help="the backup target, e.g. user@host:/backups/factory or a folder")
    r.add_argument("--db", default="/data/factory.db")
    r.add_argument("--workspaces", default="/workspaces")
    r.add_argument("--snapshot", help="a snapshot name (default: the newest)")
    r.add_argument("--force", action="store_true", help="replace an existing database")
    r.add_argument("--key", default=os.environ.get("FACTORY_BACKUP_SSH_KEY", ""))
    r.add_argument("--port", type=int, default=int(os.environ.get("FACTORY_BACKUP_SSH_PORT", "22")))
    r.add_argument("--ssh-options", default=os.environ.get("FACTORY_BACKUP_SSH_OPTIONS", ""))
    l = sub.add_parser("list", help="list the snapshots at a target")
    l.add_argument("target")
    l.add_argument("--key", default=os.environ.get("FACTORY_BACKUP_SSH_KEY", ""))
    l.add_argument("--port", type=int, default=int(os.environ.get("FACTORY_BACKUP_SSH_PORT", "22")))
    l.add_argument("--ssh-options", default=os.environ.get("FACTORY_BACKUP_SSH_OPTIONS", ""))
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            for n in asyncio.run(Transport(a.target, a.key, a.port, a.ssh_options).listdir("snapshots")):
                print(n)
        else:
            out = asyncio.run(restore(a.target, a.db, a.workspaces, a.snapshot, a.force, a.key, a.port, a.ssh_options))
            print(f"Restored snapshot {out['snapshot']} (taken {out['created_at']}).")
            print("Records:", ", ".join(f"{k}={v}" for k, v in out["counts"].items()), f"| proof files: {out['proof_files']}")
            print("Start the factory again; unfinished work resumes from where it was.")
    except BackupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
