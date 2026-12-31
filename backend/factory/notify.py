"""Tells the Owner when something needs them, by posting to an ntfy-style URL (ntfy.sh or a self-hosted server).

A "need" is a Feature waiting on the Owner: a Spec or Ticket set to review, a stopped ticket or other decision, or a
pull request ready. Each need gets one message. What was sent is kept in the database (table `notifications`), so a
restart never repeats a message. Messages carry only text the factory wrote (never raw agent output) and are redacted.
A target that is unset, down or slow never affects building: failures are recorded as events and retried later.
"""
import time

import httpx

from .redact import Redactor
from .store import Store

_TITLES = {
    "spec": "Spec ready to review",
    "tickets": "Tickets ready to review",
    "pr": "Pull request ready",
    "attention": "Needs your decision",
}


class Notifier:
    def __init__(self, store: Store, settings, redactor: Redactor, transport: httpx.AsyncBaseTransport | None = None):
        self._store, self._settings, self._redactor = store, settings, redactor
        self._client = httpx.AsyncClient(timeout=10, transport=transport)
        self._retry_at: dict[tuple[int, str], float] = {}

    # --- what needs the Owner, and how to tell the same need from a new one ---------------------
    def _need(self, feature: dict) -> tuple[str, str, str, str] | None:
        """(kind, key, link path, text) for a waiting feature; the key changes only when the need is a new one."""
        fid, step, store = feature["id"], feature["step"], self._store
        if step == "spec_review" and (spec := store.latest_spec(fid)):
            return "spec", f"spec:{spec['id']}", f"/features/{fid}/spec", "A Spec is waiting for your review."
        if step == "tickets_review" and (ts := store.latest_ticket_set(fid)):
            return "tickets", f"tickets:{ts['id']}", f"/features/{fid}/tickets", "A Ticket set is waiting for your review."
        if step == "pr_review" and (pr := store.get_pr(fid)):
            # a new need each time the pull request is sent back, or refreshed after more work was built
            rounds = store.db.one("SELECT (SELECT COUNT(*) FROM approvals WHERE feature_id=? AND kind='pull_request')"
                                  " + (SELECT COUNT(*) FROM events WHERE feature_id=? AND kind IN ('pr.opened','pr.updated')) AS n",
                                  (fid, fid))["n"]
            return "pr", f"pr:{pr['id']}:{rounds}", f"/features/{fid}/pr", f"Pull request #{pr['number']} is ready for your review."
        attention = feature.get("attention")
        if attention:
            last = store.db.one("SELECT COALESCE(MAX(id),0) AS n FROM events WHERE feature_id=? AND kind='ticket.failed'", (fid,))["n"]
            seq = attention.get("ticket")
            if attention.get("kind") == "stopped" and seq:
                text, path = f"Ticket {seq} stopped. Retry it or abandon the feature.", f"/features/{fid}/tickets/{seq}"
            else:
                text, path = "Building stopped and needs a decision from you.", f"/features/{fid}/tickets"
            return "attention", f"attention:{last}", path, text
        return None

    def _sent(self, fid: int, key: str) -> bool:
        return self._store.db.one("SELECT 1 FROM notifications WHERE feature_id=? AND need_key=?", (fid, key)) is not None

    # --- sending ---------------------------------------------------------------------------------
    async def tick(self) -> None:
        if not self._settings.notify_url:
            return
        for feature in self._store.features_waiting():
            need = self._need(feature)
            if need is None:
                continue
            kind, key, path, text = need
            fid = feature["id"]
            if self._sent(fid, key) or self._retry_at.get((fid, key), 0) > time.monotonic():
                continue
            try:
                await self._post(kind, feature["title"], path, text)
            except Exception as exc:  # unreachable, refused, slow: never let this touch the build
                self._retry_at[(fid, key)] = time.monotonic() + self._settings.notify_retry_seconds
                self._store.add_event("notify.failed", "factory", {"kind": kind, "error": self._clean(str(exc) or type(exc).__name__)},
                                      feature_id=fid)
                continue
            self._retry_at.pop((fid, key), None)
            self._store.db.execute("INSERT OR IGNORE INTO notifications (feature_id, need_key, kind) VALUES (?,?,?)",
                                   (fid, key, kind))
            self._store.add_event("notify.sent", "factory", {"kind": kind}, feature_id=fid)

    def _clean(self, text: str) -> str:
        return self._redactor.redact(text)

    async def _post(self, kind: str, feature_title: str, path: str, text: str) -> None:
        headers = {"Title": _TITLES[kind], "Priority": "high" if kind in ("attention", "pr") else "default",
                   "Tags": {"spec": "page_facing_up", "tickets": "memo", "pr": "tada", "attention": "warning"}[kind]}
        if self._settings.public_url:
            headers["Click"] = self._settings.public_url.rstrip("/") + path
        token = self._settings.notify_token.get_secret_value()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = self._clean(f"{feature_title[:120]}\n{text}")
        resp = await self._client.post(self._settings.notify_url, content=body.encode(), headers=headers)
        resp.raise_for_status()
