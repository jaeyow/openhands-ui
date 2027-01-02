"""All reads and writes of factory state. Everything stored passes through the redactor."""
import json
from typing import Any

from .db import Database
from .redact import Redactor


class Store:
    def __init__(self, db: Database, redactor: Redactor):
        self.db = db
        self._redactor = redactor

    def redact(self, text: str) -> str:
        return self._redactor.redact(text)

    # --- events (append-only) -------------------------------------------------------------
    def add_event(self, kind: str, actor: str, data: dict[str, Any] | None = None,
                  feature_id: int | None = None, ticket_id: int | None = None) -> int:
        payload = self._redactor.redact(json.dumps(data or {}))
        cur = self.db.execute(
            "INSERT INTO events (feature_id, ticket_id, kind, actor, data) VALUES (?,?,?,?,?)",
            (feature_id, ticket_id, kind, actor, payload),
        )
        return cur.lastrowid

    def list_events(self, feature_id: int, kinds: tuple[str, ...] | None = None) -> list[dict]:
        sql = "SELECT * FROM events WHERE feature_id=?"
        params: list[Any] = [feature_id]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            params += list(kinds)
        rows = self.db.query(sql + " ORDER BY id", tuple(params))
        return [self._event(r) for r in rows]

    @staticmethod
    def _event(r) -> dict:
        return {"id": r["id"], "ts": r["ts"], "kind": r["kind"], "actor": r["actor"],
                "feature_id": r["feature_id"], "ticket_id": r["ticket_id"],
                "data": json.loads(r["data"])}

    # --- factory-wide settings the Owner changes in the app ---------------------------------------
    def get_setting(self, key: str) -> str | None:
        r = self.db.one("SELECT value FROM factory_settings WHERE key=?", (key,))
        return r["value"] if r else None

    def set_setting(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO factory_settings(key, value) VALUES (?,?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # --- features -------------------------------------------------------------------------
    def create_feature(self, title: str, product_id: int | None = None) -> dict:
        cur = self.db.execute("INSERT INTO features (title, product_id) VALUES (?, ?)",
                              (self._redactor.redact(title), product_id))
        fid = cur.lastrowid
        self.add_event("feature.created", "owner", {"title": title}, feature_id=fid)
        return self.get_feature(fid)

    @staticmethod
    def _feature(r) -> dict:
        d = dict(r)
        d["attention"] = json.loads(d["attention"]) if d.get("attention") else None
        for internal in ("pause_seen_events", "pause_seen_at"):
            d.pop(internal, None)
        return d

    def get_feature(self, feature_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM features WHERE id=?", (feature_id,))
        return self._feature(r) if r else None

    def list_features(self) -> list[dict]:
        return [self._feature(r) for r in self.db.query("SELECT * FROM features ORDER BY id DESC")]

    def touch_feature(self, feature_id: int) -> None:
        self.db.execute(
            "UPDATE features SET updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
            (feature_id,))

    # --- agent runs -----------------------------------------------------------------------
    def create_agent_run(self, feature_id: int, role: str, profile: str, engine_run_id: str,
                         ticket_id: int | None = None, model: str = "", route_reason: str = "",
                         prompt: str | None = None, workspace: str | None = None) -> int:
        return self.db.execute(
            "INSERT INTO agent_runs (feature_id, ticket_id, role, profile, model, engine_run_id, route_reason,"
            " prompt, workspace) VALUES (?,?,?,?,?,?,?,?,?)",
            (feature_id, ticket_id, role, profile, model, engine_run_id, route_reason,
             self._redactor.redact(prompt) if prompt else None, workspace)).lastrowid

    def get_agent_run(self, run_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM agent_runs WHERE id=?", (run_id,))
        return dict(r) if r else None

    def find_agent_run(self, feature_id: int, role: str) -> dict | None:
        r = self.db.one("SELECT * FROM agent_runs WHERE feature_id=? AND role=? ORDER BY id DESC LIMIT 1",
                        (feature_id, role))
        return dict(r) if r else None

    def update_agent_run(self, run_id: int, *, usage, status: str | None = None, ended: bool = False) -> None:
        self.db.execute(
            "UPDATE agent_runs SET prompt_tokens=?, completion_tokens=?, cache_read_tokens=?,"
            " cache_write_tokens=?, cost_usd=?, status=COALESCE(?, status),"
            " ended_at=CASE WHEN ? THEN strftime('%Y-%m-%dT%H:%M:%fZ','now') ELSE ended_at END WHERE id=?",
            (usage.prompt_tokens, usage.completion_tokens, usage.cache_read_tokens,
             usage.cache_write_tokens, usage.cost_usd, status, 1 if ended else 0, run_id))

    # --- chat turns -----------------------------------------------------------------------
    def create_turn(self, feature_id: int, agent_run_id: int, owner_event_id: int, baseline: int | None,
                    prompt: str = "") -> int:
        return self.db.execute(
            "INSERT INTO chat_turns (feature_id, agent_run_id, owner_event_id, baseline_events, prompt)"
            " VALUES (?,?,?,?,?)", (feature_id, agent_run_id, owner_event_id, baseline, prompt)).lastrowid

    def set_turn_baseline(self, turn_id: int, baseline: int) -> None:
        self.db.execute("UPDATE chat_turns SET baseline_events=? WHERE id=?", (baseline, turn_id))

    def pending_turns(self, feature_id: int | None = None) -> list[dict]:
        sql, params = "SELECT * FROM chat_turns WHERE status='pending'", ()
        if feature_id is not None:
            sql, params = sql + " AND feature_id=?", (feature_id,)
        return [dict(r) for r in self.db.query(sql + " ORDER BY id", params)]

    def finish_turn(self, turn_id: int, status: str) -> None:
        self.db.execute("UPDATE chat_turns SET status=? WHERE id=?", (status, turn_id))

    # --- feature step and specs ----------------------------------------------------------
    def set_step(self, feature_id: int, step: str, status: str) -> None:
        self.db.execute(
            "UPDATE features SET step=?, status=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
            (step, status, feature_id))

    def add_spec(self, feature_id: int, title: str, markdown: str) -> dict:
        r = self.db.one("SELECT COALESCE(MAX(version),0)+1 AS v FROM specs WHERE feature_id=?", (feature_id,))
        self.db.execute(
            "INSERT INTO specs (feature_id, version, title, markdown) VALUES (?,?,?,?)",
            (feature_id, r["v"], self._redactor.redact(title), self._redactor.redact(markdown)))
        return self.latest_spec(feature_id)

    def latest_spec(self, feature_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM specs WHERE feature_id=? ORDER BY version DESC LIMIT 1", (feature_id,))
        return dict(r) if r else None

    def set_spec_status(self, spec_id: int, status: str) -> None:
        self.db.execute("UPDATE specs SET status=? WHERE id=?", (status, spec_id))

    def add_approval(self, feature_id: int, kind: str, decision: str, reason: str = "") -> None:
        self.db.execute("INSERT INTO approvals (feature_id, kind, decision, reason) VALUES (?,?,?,?)",
                        (feature_id, kind, decision, self._redactor.redact(reason)))

    def features_waiting(self) -> list[dict]:
        return [self._feature(r) for r in self.db.query(
            "SELECT * FROM features WHERE status='waiting_on_me' ORDER BY updated_at")]

    # --- ticket sets and tickets ---------------------------------------------------------
    def add_ticket_set(self, feature_id: int, markdown: str) -> dict:
        r = self.db.one("SELECT COALESCE(MAX(version),0)+1 AS v FROM ticket_sets WHERE feature_id=?", (feature_id,))
        self.db.execute("INSERT INTO ticket_sets (feature_id, version, markdown) VALUES (?,?,?)",
                        (feature_id, r["v"], self._redactor.redact(markdown)))
        return self.latest_ticket_set(feature_id)

    def latest_ticket_set(self, feature_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM ticket_sets WHERE feature_id=? ORDER BY version DESC LIMIT 1", (feature_id,))
        return dict(r) if r else None

    def set_ticket_set_status(self, set_id: int, status: str) -> None:
        self.db.execute("UPDATE ticket_sets SET status=? WHERE id=?", (status, set_id))

    def create_tickets(self, feature_id: int, set_id: int, planned: list) -> None:
        offset = self.max_ticket_seq(feature_id)  # more tickets for the same feature continue the numbering
        for t in planned:
            self.db.execute(
                "INSERT INTO tickets (feature_id, seq, title, body, set_id, blocked_by, kind, risk, size, clarity, acceptance)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (feature_id, t.seq + offset, self._redactor.redact(t.title), self._redactor.redact(t.what_to_build),
                 set_id, json.dumps([b + offset for b in t.blocked_by]), t.kind, t.risk, t.size, t.clarity,
                 self._redactor.redact(json.dumps(t.acceptance))))

    def add_ticket(self, feature_id: int, title: str, body: str, acceptance: list[str], blocked_by: list[int],
                   kind: str, risk: str, size: str, clarity: str) -> dict:
        """One more ticket for a feature that already has some; it takes the next number and runs last."""
        seq = self.max_ticket_seq(feature_id) + 1
        tid = self.db.execute(
            "INSERT INTO tickets (feature_id, seq, title, body, blocked_by, kind, risk, size, clarity, acceptance)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (feature_id, seq, self._redactor.redact(title), self._redactor.redact(body), json.dumps(blocked_by),
             kind, risk, size, clarity, self._redactor.redact(json.dumps(acceptance)))).lastrowid
        return self.get_ticket(tid)

    def update_ticket(self, ticket_id: int, fields: dict) -> dict:
        """Change the Owner-editable fields of a ticket: title, body, acceptance."""
        cols = {"title": lambda v: self._redactor.redact(v), "body": lambda v: self._redactor.redact(v),
                "acceptance": lambda v: self._redactor.redact(json.dumps(v)),
                "blocked_by": lambda v: json.dumps(v)}
        sets = ", ".join(f"{c}=?" for c in fields if c in cols)
        if sets:
            self.db.execute(f"UPDATE tickets SET {sets}, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                            (*[cols[c](v) for c, v in fields.items() if c in cols], ticket_id))
        return self.get_ticket(ticket_id)

    @staticmethod
    def _ticket(r) -> dict:
        d = dict(r)
        d["blocked_by"] = json.loads(d["blocked_by"])
        d["acceptance"] = json.loads(d["acceptance"])
        return d

    def list_tickets(self, feature_id: int, include_system: bool = False) -> list[dict]:
        """The feature's tickets in order. System tickets (the whole-feature check) only when asked for."""
        sql = "SELECT * FROM tickets WHERE feature_id=? AND deleted_at IS NULL" + ("" if include_system else " AND system IS NULL")
        return [self._ticket(r) for r in self.db.query(sql + " ORDER BY position, id", (feature_id,))]

    def delete_ticket(self, ticket_id: int) -> None:
        """Hide a ticket. It stays in the database so that its number is never given to another ticket."""
        self.db.execute("UPDATE tickets SET deleted_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (ticket_id,))

    def deleted_ticket_numbers(self, feature_id: int) -> set[int]:
        return {r["seq"] for r in self.db.query(
            "SELECT seq FROM tickets WHERE feature_id=? AND deleted_at IS NOT NULL", (feature_id,))}

    def reorder_tickets(self, tickets_in_new_order: list[dict]) -> None:
        """Give these tickets their existing positions back in the new order, so every other ticket stays put."""
        slots = sorted(t["position"] for t in tickets_in_new_order)
        for ticket, position in zip(tickets_in_new_order, slots):
            self.db.execute("UPDATE tickets SET position=? WHERE id=?", (position, ticket["id"]))

    def max_ticket_seq(self, feature_id: int) -> int:
        """The highest number among the feature's real tickets; more tickets continue from here."""
        return self.db.one("SELECT COALESCE(MAX(seq),0) m FROM tickets WHERE feature_id=? AND system IS NULL",
                           (feature_id,))["m"]

    def create_system_ticket(self, feature_id: int, kind: str, title: str, body: str, acceptance: list[str]) -> dict:
        # System tickets are numbered -1, -2, ... so they never take a number the Owner's tickets would use.
        seq = -(self.db.one("SELECT COUNT(*) c FROM tickets WHERE feature_id=? AND system IS NOT NULL",
                            (feature_id,))["c"] + 1)
        tid = self.db.execute(
            "INSERT INTO tickets (feature_id, seq, title, body, stage, system, acceptance, kind)"
            " VALUES (?,?,?,?,'verifying',?,?,'code')",
            (feature_id, seq, title, self._redactor.redact(body), kind,
             self._redactor.redact(json.dumps(acceptance)))).lastrowid
        self.set_ticket_started(tid)
        return self.get_ticket(tid)

    def get_ticket(self, ticket_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM tickets WHERE id=?", (ticket_id,))
        return self._ticket(r) if r else None

    def set_ticket_stage(self, ticket_id: int, stage: str) -> None:
        self.db.execute(
            "UPDATE tickets SET stage=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
            (stage, ticket_id))

    def set_ticket_route(self, ticket_id: int, profile: str, reason: str) -> None:
        self.db.execute("UPDATE tickets SET route_profile=?, route_reason=? WHERE id=?",
                        (profile, reason, ticket_id))

    def features_building(self, now_iso: str | None = None) -> list[dict]:
        """Active features to work on now. A feature waiting out a usage limit is skipped until its time is up."""
        rows = self.db.query("SELECT * FROM features WHERE step='building' AND status='active' ORDER BY id")
        return [dict(r) for r in rows if not (now_iso and r["wait_until"] and r["wait_until"] > now_iso)]

    def set_wait(self, feature_id: int, until_iso: str | None, reason: str | None) -> None:
        self.db.execute("UPDATE features SET wait_until=?, wait_reason=? WHERE id=?", (until_iso, reason, feature_id))

    def ticket_runs(self, ticket_id: int, role: str | None = None) -> list[dict]:
        sql, params = "SELECT * FROM agent_runs WHERE ticket_id=?", [ticket_id]
        if role:
            sql, params = sql + " AND role=?", params + [role]
        return [dict(r) for r in self.db.query(sql + " ORDER BY id", tuple(params))]

    def approved_spec(self, feature_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM specs WHERE feature_id=? AND status='approved' ORDER BY version DESC LIMIT 1",
                        (feature_id,))
        return dict(r) if r else None

    def set_feedback_baseline(self, run_id: int, baseline: int | None) -> None:
        self.db.execute("UPDATE agent_runs SET feedback_baseline=? WHERE id=?", (baseline, run_id))

    def count_events(self, feature_id: int, kind: str, ticket_id: int | None = None) -> int:
        sql, params = "SELECT COUNT(*) c FROM events WHERE feature_id=? AND kind=?", [feature_id, kind]
        if ticket_id is not None:
            sql, params = sql + " AND ticket_id=?", params + [ticket_id]
        return self.db.one(sql, tuple(params))["c"]

    def set_run_status(self, run_id: int, status: str) -> None:
        self.db.execute("UPDATE agent_runs SET status=? WHERE id=?", (status, run_id))

    # --- previews and proof --------------------------------------------------------------
    def create_preview(self, ticket_id: int, port: int) -> int:
        return self.db.execute("INSERT INTO previews (ticket_id, port) VALUES (?,?)", (ticket_id, port)).lastrowid

    def update_preview(self, preview_id: int, status: str, handle: str | None = None) -> None:
        self.db.execute(
            "UPDATE previews SET status=?, handle=COALESCE(?, handle),"
            " stopped_at=CASE WHEN ?='stopped' THEN strftime('%Y-%m-%dT%H:%M:%fZ','now') ELSE stopped_at END WHERE id=?",
            (status, handle, status, preview_id))

    def active_preview(self, ticket_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM previews WHERE ticket_id=? AND status!='stopped' ORDER BY id DESC LIMIT 1",
                        (ticket_id,))
        return dict(r) if r else None

    def latest_preview(self, ticket_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM previews WHERE ticket_id=? ORDER BY id DESC LIMIT 1", (ticket_id,))
        return dict(r) if r else None

    def used_ports(self) -> set[int]:
        return {r["port"] for r in self.db.query("SELECT port FROM previews WHERE status!='stopped'")}

    def add_proof(self, feature_id: int, ticket_id: int, kind: str, name: str, path: str) -> int:
        return self.db.execute("INSERT INTO proofs (feature_id, ticket_id, kind, name, path) VALUES (?,?,?,?,?)",
                               (feature_id, ticket_id, kind, name, path)).lastrowid

    def list_proofs(self, ticket_id: int) -> list[dict]:
        return [dict(r) for r in self.db.query("SELECT * FROM proofs WHERE ticket_id=? ORDER BY id", (ticket_id,))]

    def get_proof(self, proof_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM proofs WHERE id=?", (proof_id,))
        return dict(r) if r else None

    def clear_proofs(self, ticket_id: int) -> None:
        self.db.execute("DELETE FROM proofs WHERE ticket_id=?", (ticket_id,))

    def set_route_override(self, ticket_id: int, profile: str | None, reason: str | None) -> None:
        self.db.execute("UPDATE tickets SET route_override=?, route_override_reason=? WHERE id=?",
                        (profile, reason, ticket_id))

    # --- control: pause, attention, caps ---------------------------------------------------
    def set_status(self, feature_id: int, status: str) -> None:
        self.db.execute(
            "UPDATE features SET status=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
            (status, feature_id))

    def set_attention(self, feature_id: int, attention: dict | None) -> None:
        self.db.execute("UPDATE features SET attention=? WHERE id=?",
                        (json.dumps(attention) if attention else None, feature_id))

    def set_pause(self, feature_id: int, state: str | None, seen_events: int | None = None,
                  seen_at: str | None = None) -> None:
        self.db.execute("UPDATE features SET pause_state=?, pause_seen_events=?, pause_seen_at=? WHERE id=?",
                        (state, seen_events, seen_at, feature_id))

    def pause_info(self, feature_id: int) -> dict:
        r = self.db.one("SELECT pause_state, pause_seen_events, pause_seen_at FROM features WHERE id=?", (feature_id,))
        return dict(r)

    def features_pausing(self) -> list[dict]:
        return [self._feature(r) for r in self.db.query(
            "SELECT * FROM features WHERE status='paused' AND pause_state='pausing' ORDER BY id")]

    def set_ticket_started(self, ticket_id: int) -> None:
        self.db.execute("UPDATE tickets SET started_at=COALESCE(started_at, strftime('%Y-%m-%dT%H:%M:%fZ','now')) WHERE id=?",
                        (ticket_id,))

    def open_run(self, ticket_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM agent_runs WHERE ticket_id=? AND status='running' ORDER BY id DESC LIMIT 1",
                        (ticket_id,))
        return dict(r) if r else None

    def cap_extra(self, feature_id: int, ticket_id: int | None, cap: str) -> float:
        sql = "SELECT COALESCE(SUM(extra),0) x FROM cap_extra WHERE feature_id=? AND cap=? AND "
        if ticket_id is None:
            return self.db.one(sql + "ticket_id IS NULL", (feature_id, cap))["x"]
        return self.db.one(sql + "ticket_id=?", (feature_id, cap, ticket_id))["x"]

    def add_cap_extra(self, feature_id: int, ticket_id: int | None, cap: str, extra: float) -> None:
        self.db.execute("INSERT INTO cap_extra (feature_id, ticket_id, cap, extra) VALUES (?,?,?,?)",
                        (feature_id, ticket_id, cap, extra))

    def usage_totals(self, feature_id: int, ticket_id: int | None = None) -> dict:
        sql = ("SELECT profile, SUM(prompt_tokens+completion_tokens+cache_read_tokens+cache_write_tokens) tokens,"
               " SUM(cost_usd) cost FROM agent_runs WHERE feature_id=?")
        params: list = [feature_id]
        if ticket_id is not None:
            sql, params = sql + " AND ticket_id=?", params + [ticket_id]
        rows = self.db.query(sql + " GROUP BY profile", tuple(params))
        return {r["profile"]: {"tokens": r["tokens"] or 0, "cost": r["cost"] or 0.0} for r in rows}

    def last_tick(self, feature_id: int) -> str | None:
        return self.db.one("SELECT last_tick_at FROM features WHERE id=?", (feature_id,))["last_tick_at"]

    def add_active_time(self, feature_id: int, ticket_id: int, run_id: int | None, seconds: float, now_iso: str) -> None:
        if run_id is not None:
            self.db.execute("UPDATE agent_runs SET active_seconds=active_seconds+? WHERE id=?", (seconds, run_id))
        self.db.execute("UPDATE tickets SET active_seconds=active_seconds+? WHERE id=?", (seconds, ticket_id))
        self.db.execute("UPDATE features SET last_tick_at=? WHERE id=?", (now_iso, feature_id))

    def mark_tick(self, feature_id: int, now_iso: str) -> None:
        self.db.execute("UPDATE features SET last_tick_at=? WHERE id=?", (now_iso, feature_id))

    # --- run logs and ticket base -----------------------------------------------------------
    def set_ticket_base(self, ticket_id: int, sha: str) -> None:
        self.db.execute("UPDATE tickets SET base_sha=? WHERE id=?", (sha, ticket_id))

    def unlogged_finished_runs(self, limit: int = 3) -> list[dict]:
        return [dict(r) for r in self.db.query(
            "SELECT * FROM agent_runs WHERE status!='running' AND id NOT IN (SELECT agent_run_id FROM run_logs)"
            " ORDER BY id LIMIT ?", (limit,))]

    def save_run_log(self, agent_run_id: int, body: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO run_logs (agent_run_id, body) VALUES (?,?)",
                        (agent_run_id, self._redactor.redact(body)))

    def get_run_log(self, agent_run_id: int) -> str | None:
        r = self.db.one("SELECT body FROM run_logs WHERE agent_run_id=?", (agent_run_id,))
        return r["body"] if r else None

    def all_ticket_runs(self, ticket_id: int) -> list[dict]:
        return self.ticket_runs(ticket_id)

    def set_pending_feedback(self, run_id: int, text: str | None) -> None:
        self.db.execute("UPDATE agent_runs SET pending_feedback=? WHERE id=?",
                        (self._redactor.redact(text) if text else None, run_id))

    # --- pull request -----------------------------------------------------------------------
    def get_pr(self, feature_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM pull_requests WHERE feature_id=?", (feature_id,))
        return dict(r) if r else None

    def save_pr(self, feature_id: int, number: int, node_id: str, url: str, head: str, base: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO pull_requests (feature_id, number, node_id, url, head, base)"
                        " VALUES (?,?,?,?,?,?)", (feature_id, number, node_id, url, head, base))

    def set_pr_status(self, feature_id: int, status: str) -> None:
        self.db.execute("UPDATE pull_requests SET status=? WHERE feature_id=?", (status, feature_id))

    def features_publishing(self) -> list[dict]:
        return [self._feature(r) for r in self.db.query(
            "SELECT * FROM features WHERE step='publishing' AND status='active' ORDER BY id")]

    # --- backups -------------------------------------------------------------------------------
    def start_backup(self, reason: str, target: str, at: str) -> int:
        return self.db.execute("INSERT INTO backups (reason, status, target, started_at) VALUES (?,'running',?,?)",
                               (reason, target, at)).lastrowid

    def finish_backup(self, backup_id: int, ok: bool, at: str, snapshot: str | None = None, size: int | None = None,
                      error: str | None = None) -> None:
        self.db.execute(
            "UPDATE backups SET status=?, snapshot=?, bytes=?, error=?, finished_at=? WHERE id=?",
            ("ok" if ok else "failed", snapshot, size, self._redactor.redact(error) if error else None, at, backup_id))

    def list_backups(self, limit: int = 30) -> list[dict]:
        return [dict(r) for r in self.db.query("SELECT * FROM backups ORDER BY id DESC LIMIT ?", (limit,))]

    def last_backup(self, status: str | None = None, reason_like: str | None = None) -> dict | None:
        sql, params = "SELECT * FROM backups WHERE 1=1", []
        if status:
            sql, params = sql + " AND status=?", params + [status]
        if reason_like:
            sql, params = sql + " AND reason LIKE ?", params + [reason_like]
        r = self.db.one(sql + " ORDER BY id DESC LIMIT 1", tuple(params))
        return dict(r) if r else None

    def features_needing_backup(self) -> list[dict]:
        """Features that finished (completed or abandoned) and have no successful backup of that moment yet."""
        rows = self.db.query(
            "SELECT * FROM features WHERE status IN ('completed','abandoned') AND id NOT IN"
            " (SELECT CAST(substr(reason, 9) AS INTEGER) FROM backups WHERE status='ok' AND reason LIKE 'feature:%')"
            " ORDER BY id")
        return [self._feature(r) for r in rows]

    # --- imported tickets -------------------------------------------------------------------
    def feature_by_source(self, source: str) -> dict | None:
        r = self.db.one("SELECT * FROM features WHERE source=?", (source,))
        return self._feature(r) if r else None

    def create_imported_feature(self, title: str, source: str) -> dict:
        fid = self.db.execute("INSERT INTO features (title, step, source) VALUES (?,'imported',?)",
                              (self._redactor.redact(title), source)).lastrowid
        self.add_event("feature.created", "owner", {"title": title, "imported": True}, feature_id=fid)
        return self.get_feature(fid)

    def create_imported_ticket(self, feature_id: int, t) -> None:
        self.db.execute(
            "INSERT INTO tickets (feature_id, seq, title, body, blocked_by, acceptance, source) VALUES (?,?,?,?,?,?,?)",
            (feature_id, t.seq, self._redactor.redact(t.title), self._redactor.redact(t.body), json.dumps(t.blocked_by),
             self._redactor.redact(json.dumps(t.acceptance)), t.source))

    def update_imported_ticket(self, row: dict, t) -> bool:
        """Refresh a card from its file. Never touches its stage. Returns whether anything changed."""
        new = (t.title, t.body, t.blocked_by, t.acceptance)
        if (row["title"], row["body"], row["blocked_by"], row["acceptance"]) == new:
            return False
        self.db.execute("UPDATE tickets SET title=?, body=?, blocked_by=?, acceptance=?, source=?,"
                        " updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                        (self._redactor.redact(t.title), self._redactor.redact(t.body), json.dumps(t.blocked_by),
                         self._redactor.redact(json.dumps(t.acceptance)), t.source, row["id"]))
        return True
