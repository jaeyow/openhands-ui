"""Read-only views of a ticket: activity, changes, stats and logs. All text passes the redactor."""
import json
import os
from datetime import datetime, timezone

from . import git
from .engine import Engine, EngineError
from .store import Store

DIFF_LIMIT = 200_000
_QUIET = {"SystemPromptEvent", "ConversationStateUpdateEvent"}


def _ts(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, AttributeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def describe(e: dict) -> tuple[str, str] | None:
    """Turn a stored factory event into (title, detail) for the Activity tab, or None to skip it."""
    k, d = e["kind"], e["data"]
    table = {
        "ticket.started": lambda: (f"Started on {d.get('profile')}", d.get("reason", "")),
        "ticket.developer_finished": lambda: ("Developer finished", d.get("summary", "")),
        "ticket.gate": lambda: (f"Gate: {d.get('step')} {'passed' if d.get('passed') else 'FAILED'}",
                                f"{d.get('command', '')} (exit {d.get('exit_code')})"),
        "ticket.round_failed": lambda: (f"Round {d.get('round')} failed ({d.get('source')})", d.get("detail", "")),
        "ticket.escalated": lambda: ("Escalated to Claude Code", d.get("reason", "")),
        "ticket.stage": lambda: (f"Moved to {d.get('stage')}", d.get("reason", "")),
        "ticket.review_started": lambda: ("Review started", ""),
        "ticket.reviewed": lambda: (f"Review: {d.get('verdict')}", d.get("comments", "")),
        "ticket.preview_started": lambda: ("Preview started", d.get("url", "")),
        "ticket.preview_ready": lambda: ("Preview responded", f"HTTP {d.get('http_status')}"),
        "ticket.preview_stopped": lambda: ("Preview stopped", ""),
        "ticket.verify_started": lambda: ("Verification started", d.get("url", "")),
        "ticket.verified": lambda: (f"Verification: {d.get('verdict')}", d.get("notes", "")),
        "ticket.integrated": lambda: ("Work integrated into the feature branch", d.get("head", "")),
        "ticket.completed": lambda: ("Completed", ""),
        "ticket.failed": lambda: ("Stopped", d.get("reason", "")),
        "ticket.retry": lambda: ("Retried by you", ""),
        "ticket.cancelled": lambda: ("Cancelled by you", ""),
        "ticket.route_override": lambda: ("You overrode the agent", f"{d.get('profile')}: {d.get('reason', '')}"),
        "reviewer.modified_files": lambda: ("A checking agent changed files; restored", ""),
        "cap.hit": lambda: (f"Cap reached: {d.get('cap')}", f"{d.get('used')} of {d.get('limit')} {d.get('unit', '')}"),
        "cap.raised": lambda: (f"You raised the cap: {d.get('cap')}", f"new limit {d.get('new_limit')}"),
    }
    return table[k]() if k in table else None


async def _run_events(store: Store, engine: Engine, run: dict) -> list[dict]:
    """Our saved copy if there is one, otherwise live from the agent engine (for a run still going)."""
    saved = store.get_run_log(run["id"])
    if saved:
        return json.loads(saved)
    try:
        events = await engine.events(run["engine_run_id"])
    except EngineError:
        return []
    return [{"ts": e.timestamp, "kind": e.kind, "source": e.source, "summary": e.summary, "raw": ""}
            for e in events if e.kind not in _QUIET]


async def activity(store: Store, engine: Engine, ticket: dict) -> list[dict]:
    items = []
    for e in store.list_events(ticket["feature_id"]):
        if e["ticket_id"] != ticket["id"]:
            continue
        described = describe(e)
        if described:
            items.append({"ts": e["ts"], "source": "factory", "actor": e["actor"],
                          "title": described[0], "detail": described[1]})
    for run in store.ticket_runs(ticket["id"]):
        for e in await _run_events(store, engine, run):
            if e["kind"] in ("MessageEvent",) and e["source"] == "user":
                continue  # the prompt itself is long and is shown in Logs
            items.append({"ts": e["ts"], "source": "agent", "actor": f"{run['role']} ({run['profile']})",
                          "title": e["summary"][:240], "detail": ""})
    items.sort(key=lambda i: _ts(i["ts"]))
    for i in items:
        i["title"], i["detail"] = store.redact(i["title"]), store.redact(i["detail"])
    return items


async def changes(store: Store, ticket: dict, workspace: str) -> dict:
    if not os.path.isdir(workspace) or not ticket.get("base_sha"):
        return {"available": False, "commits": [], "files": [], "stat": "", "diff": "", "truncated": False}
    base = ticket["base_sha"]
    log = await git.run_git("log", "--format=%h\t%s", f"{base}..HEAD", cwd=workspace)
    stat = await git.run_git("diff", "--no-ext-diff", "--no-textconv", "--stat", f"{base}..HEAD", cwd=workspace)
    names = await git.run_git("diff", "--no-ext-diff", "--no-textconv", "--name-status", f"{base}..HEAD", cwd=workspace)
    diff = await git.run_git("diff", "--no-ext-diff", "--no-textconv", f"{base}..HEAD", cwd=workspace)
    return {
        "available": True,
        "commits": [dict(zip(("sha", "subject"), ln.split("\t", 1))) for ln in log.splitlines() if ln],
        "files": [dict(zip(("status", "path"), ln.split("\t", 1))) for ln in names.splitlines() if ln],
        "stat": store.redact(stat),
        "diff": store.redact(diff[:DIFF_LIMIT]),
        "truncated": len(diff) > DIFF_LIMIT,
    }


def stats(store: Store, ticket: dict) -> dict:
    runs = store.ticket_runs(ticket["id"])
    rows, total = [], {"tokens": 0, "cost_usd": 0.0, "active_seconds": 0.0}
    for r in runs:
        tokens = r["prompt_tokens"] + r["completion_tokens"] + r["cache_read_tokens"] + r["cache_write_tokens"]
        rows.append({
            "id": r["id"], "role": r["role"], "agent": r["profile"], "model": r["model"], "status": r["status"],
            "started_at": r["started_at"], "ended_at": r["ended_at"], "active_seconds": round(r["active_seconds"], 1),
            "prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"],
            "cache_read_tokens": r["cache_read_tokens"], "cache_write_tokens": r["cache_write_tokens"],
            "tokens": tokens, "cost_usd": round(r["cost_usd"], 4), "why": r["route_reason"]})
        total["tokens"] += tokens
        total["cost_usd"] += r["cost_usd"]
        total["active_seconds"] += r["active_seconds"]
    total["cost_usd"] = round(total["cost_usd"], 4)
    total["active_seconds"] = round(total["active_seconds"], 1)
    failed = store.count_events(ticket["feature_id"], "ticket.round_failed", ticket["id"])
    return {"runs": rows, "total": total, "failed_rounds": failed, "stage": ticket["stage"],
            "ticket_active_seconds": round(ticket["active_seconds"], 1)}


async def logs(store: Store, engine: Engine, ticket: dict) -> list[dict]:
    sections = []
    for run in store.ticket_runs(ticket["id"]):
        lines = []
        for e in await _run_events(store, engine, run):
            lines.append(f"{e['ts']}  [{e['source']}] {e['kind']}: {e['summary']}")
            if e.get("raw"):
                lines.append(f"    {e['raw']}")
        sections.append({"title": f"Agent run: {run['role']} on {run['profile']} ({run['status']})",
                         "text": store.redact("\n".join(lines)) or "(no events recorded)"})
    for e in store.list_events(ticket["feature_id"], ("ticket.gate",)):
        if e["ticket_id"] == ticket["id"]:
            d = e["data"]
            sections.append({"title": f"Gate {d['step']} at {e['ts']}: exit {d['exit_code']}",
                             "text": store.redact(f"$ {d['command']}\n{d['output']}")})
    for p in store.list_proofs(ticket["id"]):
        if p["name"] == "preview.log" and os.path.isfile(p["path"]):
            with open(p["path"], errors="replace") as f:
                sections.append({"title": "Preview output", "text": store.redact(f.read()[:100_000])})
    return sections


async def pr_summary(store: Store, runner, settings, feature: dict) -> dict:
    """Everything the Owner needs on the pull request screen, in one place."""
    fid = feature["id"]
    pr = store.get_pr(fid)
    spec = store.approved_spec(fid)
    check = runner._check_ticket(fid)
    preview = store.latest_preview(check["id"]) if check else None
    verdicts = [e for e in store.list_events(fid, ("ticket.verified",)) if check and e["ticket_id"] == check["id"]]
    repo = runner._feature_repo(fid)
    product = runner.product_settings(fid)
    stat = commits = ""
    if os.path.isdir(repo):
        try:
            base = f"origin/{product.product_branch}"
            stat = store.redact(await git.run_git("diff", "--no-ext-diff", "--no-textconv", "--stat", f"{base}..HEAD", cwd=repo))
            commits = store.redact(await git.run_git("log", "--format=%h %s", f"{base}..HEAD", cwd=repo))
        except git.GitError:
            pass
    tickets = []
    for t in store.list_tickets(fid):
        tickets.append({"seq": t["seq"], "title": t["title"], "stage": t["stage"], "agent": t["route_profile"],
                        "proof": store.list_proofs(t["id"]) and True or False})
    return {
        "pr": pr and {"number": pr["number"], "url": pr["url"], "status": pr["status"], "head": pr["head"], "base": pr["base"]},
        "local": ({"branch": f"factory/feature-{fid}", "base": product.product_branch,
                   "target": product.product_push_url or product.product_clone_url or f"github.com/{product.product_repo}"}
                  if product.pull_requests == "none" else None),
        "step": feature["step"], "status": feature["status"],
        "spec": spec and {"title": spec["title"], "markdown": spec["markdown"]},
        "tickets": tickets, "diff_stat": stat, "commits": commits.splitlines(),
        "check": check and {"seq": check["seq"]},
        "verification": verdicts[-1]["data"] if verdicts else None,
        "preview": preview and {"status": preview["status"], "port": preview["port"],
                                "url": settings.preview_public_url_template.format(port=preview["port"])},
    }
