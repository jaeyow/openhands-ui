"""Raw logs are deleted after the retention period (90 days); the records they belong to are kept forever."""
import os
from datetime import datetime, timedelta, timezone

from .store import Store

PLACEHOLDER = "[raw log removed after the retention period]"
# event kind -> the JSON fields that hold raw output
RAW_FIELDS = {
    "ticket.gate": ["output"],
    "ticket.round_failed": ["detail"],
    "ticket.developer_finished": ["summary"],
    "ticket.review_unclear": ["reply"],
    "ticket.verify_unclear": ["reply"],
}


def purge(store: Store, days: int, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    db, counts = store.db, {"run_logs": 0, "events": 0, "proof_files": 0}
    cur = db.execute("UPDATE run_logs SET body=NULL, purged_at=? WHERE body IS NOT NULL AND created_at < ?", (stamp, cutoff))
    counts["run_logs"] = cur.rowcount
    for kind, fields in RAW_FIELDS.items():
        for field in fields:
            cur = db.execute(
                f"UPDATE events SET data = json_set(data, '$.{field}', ?) WHERE kind=? AND ts < ?"
                f" AND json_extract(data, '$.{field}') IS NOT NULL AND json_extract(data, '$.{field}') != ?",
                (PLACEHOLDER, kind, cutoff, PLACEHOLDER))
            counts["events"] += cur.rowcount
    for p in db.query("SELECT id, path FROM proofs WHERE kind IN ('log','test_output') AND purged_at IS NULL"
                      " AND created_at < ?", (cutoff,)):
        try:
            os.remove(p["path"])
        except FileNotFoundError:
            pass
        db.execute("UPDATE proofs SET purged_at=? WHERE id=?", (stamp, p["id"]))
        counts["proof_files"] += 1
    if any(counts.values()):
        store.add_event("retention.purged", "factory", {"older_than_days": days, **counts})
    return counts
