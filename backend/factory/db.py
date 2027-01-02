"""SQLite storage with numbered migrations. Events are append-only, enforced by the database."""
import sqlite3
import threading
from pathlib import Path

MIGRATIONS = [
    # 1: core schema
    """
    CREATE TABLE features (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active'
            CHECK (status IN ('active','waiting_on_me','paused','abandoned','completed')),
        step TEXT NOT NULL DEFAULT 'interview',
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    CREATE TABLE tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        seq INTEGER NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        stage TEXT NOT NULL DEFAULT 'todo'
            CHECK (stage IN ('todo','in_progress','reviewing','verifying','completed')),
        route_profile TEXT,
        route_reason TEXT,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    CREATE TABLE agent_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        ticket_id INTEGER REFERENCES tickets(id),
        role TEXT NOT NULL,
        profile TEXT NOT NULL,
        model TEXT NOT NULL DEFAULT '',
        engine_run_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'running',
        route_reason TEXT NOT NULL DEFAULT '',
        prompt_tokens INTEGER NOT NULL DEFAULT 0,
        completion_tokens INTEGER NOT NULL DEFAULT 0,
        cache_read_tokens INTEGER NOT NULL DEFAULT 0,
        cache_write_tokens INTEGER NOT NULL DEFAULT 0,
        cost_usd REAL NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        ended_at TEXT
    );
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER REFERENCES features(id),
        ticket_id INTEGER REFERENCES tickets(id),
        ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        kind TEXT NOT NULL,
        actor TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX events_feature ON events(feature_id, id);
    CREATE TRIGGER events_no_update BEFORE UPDATE ON events
        BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
    CREATE TRIGGER events_no_delete BEFORE DELETE ON events
        BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
    CREATE TABLE approvals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        kind TEXT NOT NULL CHECK (kind IN ('spec','tickets','pull_request')),
        decision TEXT NOT NULL CHECK (decision IN ('approved','sent_back')),
        reason TEXT NOT NULL DEFAULT '',
        ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    """,
    # 2: orchestrator chat turns, so a restart can pick up a reply that is still pending
    """
    CREATE TABLE chat_turns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        agent_run_id INTEGER NOT NULL REFERENCES agent_runs(id),
        owner_event_id INTEGER NOT NULL REFERENCES events(id),
        baseline_events INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed'))
    );
    """,
    # 3: specs, versioned, one pending at a time
    """
    CREATE TABLE specs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        version INTEGER NOT NULL,
        title TEXT NOT NULL,
        markdown TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','sent_back')),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        UNIQUE (feature_id, version)
    );
    """,
    # 4: proposed ticket sets (pending until approved) and richer tickets
    """
    CREATE TABLE ticket_sets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        version INTEGER NOT NULL,
        markdown TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','sent_back')),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        UNIQUE (feature_id, version)
    );
    ALTER TABLE tickets ADD COLUMN set_id INTEGER REFERENCES ticket_sets(id);
    ALTER TABLE tickets ADD COLUMN blocked_by TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE tickets ADD COLUMN kind TEXT NOT NULL DEFAULT 'code';
    ALTER TABLE tickets ADD COLUMN risk TEXT NOT NULL DEFAULT 'none';
    ALTER TABLE tickets ADD COLUMN acceptance TEXT NOT NULL DEFAULT '[]';
    """,
    # 5: a Developer run that has been sent feedback is "awaiting a new answer" after this many events
    """
    ALTER TABLE agent_runs ADD COLUMN feedback_baseline INTEGER;
    """,
    # 6: server previews and proof
    """
    CREATE TABLE previews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL REFERENCES tickets(id),
        port INTEGER NOT NULL,
        handle TEXT,
        status TEXT NOT NULL DEFAULT 'starting' CHECK (status IN ('starting','running','ready','stopped')),
        started_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        stopped_at TEXT
    );
    CREATE TABLE proofs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        ticket_id INTEGER NOT NULL REFERENCES tickets(id),
        kind TEXT NOT NULL CHECK (kind IN ('screenshot','report','log','test_output')),
        name TEXT NOT NULL,
        path TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    """,
    # 7: routing inputs and the Owner's override
    """
    ALTER TABLE tickets ADD COLUMN size TEXT NOT NULL DEFAULT 'medium';
    ALTER TABLE tickets ADD COLUMN clarity TEXT NOT NULL DEFAULT 'unclear';
    ALTER TABLE tickets ADD COLUMN route_override TEXT;
    ALTER TABLE tickets ADD COLUMN route_override_reason TEXT;
    """,
    # 8: pause state, attention (why the Owner is needed), ticket start time, raised caps
    """
    ALTER TABLE features ADD COLUMN pause_state TEXT;
    ALTER TABLE features ADD COLUMN pause_seen_events INTEGER;
    ALTER TABLE features ADD COLUMN pause_seen_at TEXT;
    ALTER TABLE features ADD COLUMN attention TEXT;
    ALTER TABLE tickets ADD COLUMN started_at TEXT;
    CREATE TABLE cap_extra (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        ticket_id INTEGER REFERENCES tickets(id),
        cap TEXT NOT NULL,
        extra REAL NOT NULL,
        ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    """,
    # 9: time caps count active working time, not time spent waiting for the Owner or paused
    """
    ALTER TABLE agent_runs ADD COLUMN active_seconds REAL NOT NULL DEFAULT 0;
    ALTER TABLE tickets ADD COLUMN active_seconds REAL NOT NULL DEFAULT 0;
    ALTER TABLE features ADD COLUMN last_tick_at TEXT;
    """,
    # 10: where a ticket's work starts (for its diff) and our own copy of each agent run's event stream
    """
    ALTER TABLE tickets ADD COLUMN base_sha TEXT;
    CREATE TABLE run_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        agent_run_id INTEGER NOT NULL UNIQUE REFERENCES agent_runs(id),
        body TEXT,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    """,
    # 11: what is needed to redo a start or a message that a crash may have lost
    """
    ALTER TABLE agent_runs ADD COLUMN prompt TEXT;
    ALTER TABLE agent_runs ADD COLUMN workspace TEXT;
    ALTER TABLE agent_runs ADD COLUMN pending_feedback TEXT;
    ALTER TABLE chat_turns ADD COLUMN prompt TEXT;
    """,
    # 12: a final "whole-feature check" system ticket, and the one pull request per feature
    """
    ALTER TABLE tickets ADD COLUMN system TEXT;
    CREATE TABLE pull_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL UNIQUE REFERENCES features(id),
        number INTEGER NOT NULL,
        node_id TEXT NOT NULL,
        url TEXT NOT NULL,
        head TEXT NOT NULL,
        base TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','ready')),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    """,
    # 13: waiting out an agent provider's usage limit, without bothering the Owner
    """
    ALTER TABLE features ADD COLUMN wait_until TEXT;
    ALTER TABLE features ADD COLUMN wait_reason TEXT;
    """,
    # 14: backups, and retention of raw logs (records stay forever; only the raw text is removed)
    """
    CREATE TABLE backups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        reason TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('running','ok','failed')),
        snapshot TEXT,
        target TEXT,
        bytes INTEGER,
        error TEXT,
        started_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        finished_at TEXT
    );
    ALTER TABLE run_logs ADD COLUMN purged_at TEXT;
    ALTER TABLE proofs ADD COLUMN purged_at TEXT;
    DROP TRIGGER events_no_update;
    -- Events stay append-only. The one allowed change: the big raw-text fields of a few event kinds can be
    -- replaced by retention after 90 days. Nothing else in an event may ever change.
    CREATE TRIGGER events_no_update BEFORE UPDATE ON events
    WHEN NOT (
        OLD.id = NEW.id AND OLD.kind = NEW.kind AND OLD.ts = NEW.ts AND OLD.actor = NEW.actor
        AND OLD.feature_id IS NEW.feature_id AND OLD.ticket_id IS NEW.ticket_id
        AND OLD.kind IN ('ticket.gate','ticket.round_failed','ticket.developer_finished',
                         'ticket.review_unclear','ticket.verify_unclear')
        AND json_remove(OLD.data,'$.output','$.detail','$.summary','$.reply')
          = json_remove(NEW.data,'$.output','$.detail','$.summary','$.reply')
    )
    BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
    """,
    # 15: tickets and features that came from files (the importer)
    """
    ALTER TABLE tickets ADD COLUMN source TEXT;
    ALTER TABLE features ADD COLUMN source TEXT;
    """,
    # 16: the Owner can delete a ticket that has not started (kept, hidden, so its number is never reused)
    # and reorder the ones that have not started (position decides the order; it starts equal to the id)
    """
    ALTER TABLE tickets ADD COLUMN deleted_at TEXT;
    ALTER TABLE tickets ADD COLUMN position REAL;
    UPDATE tickets SET position = id;
    CREATE TRIGGER tickets_position AFTER INSERT ON tickets WHEN NEW.position IS NULL
        BEGIN UPDATE tickets SET position = NEW.id WHERE id = NEW.id; END;
    """,
    # 17: which "needs the Owner" messages were sent, so none is ever sent twice (even after a restart)
    """
    CREATE TABLE notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feature_id INTEGER NOT NULL REFERENCES features(id),
        need_key TEXT NOT NULL,
        kind TEXT NOT NULL,
        sent_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        UNIQUE (feature_id, need_key)
    );
    """,
    # 18: the Product the Owner chose in the app (e.g. a repository the factory created); wins over config
    """
    CREATE TABLE product (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        repo TEXT NOT NULL,
        branch TEXT NOT NULL,
        clone_url TEXT NOT NULL,
        private INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    """,
    # 19: many Products (ADR 0007). Every Feature belongs to one; the single-row `product` table above is only read once,
    # to migrate it. product_id stays nullable so a database with Features and no Product still starts.
    """
    CREATE TABLE products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        repo TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT 'main',
        clone_url TEXT NOT NULL DEFAULT '',
        push_url TEXT NOT NULL DEFAULT '',
        install_command TEXT NOT NULL DEFAULT '',
        build_command TEXT NOT NULL DEFAULT '',
        test_command TEXT NOT NULL DEFAULT '',
        run_command TEXT NOT NULL DEFAULT '',
        pull_requests TEXT NOT NULL DEFAULT 'github',
        private INTEGER,
        archived_at TEXT,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
    CREATE UNIQUE INDEX products_repo_live ON products(repo) WHERE archived_at IS NULL;
    ALTER TABLE features ADD COLUMN product_id INTEGER REFERENCES products(id);
    """,
    # 20: factory-wide settings the Owner changes in the app (e.g. how many tickets run at once); absent = config value
    """
    CREATE TABLE factory_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
]


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._lock = threading.RLock()
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
                self._conn.executescript("BEGIN;" + script + f"PRAGMA user_version={i};COMMIT;")

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def snapshot(self, path: str) -> None:
        """A consistent copy of the whole database, safe to take while the app is running."""
        with self._lock:
            dest = sqlite3.connect(path)
            try:
                self._conn.backup(dest)
            finally:
                dest.close()

    def close(self) -> None:
        self._conn.close()
