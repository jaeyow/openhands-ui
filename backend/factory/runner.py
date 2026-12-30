"""The Ticket runner: factory code drives each Ticket through its stages, one at a time.

Every pass (`tick`) is safe to repeat: it reads durable state, takes at most one step per Feature,
and records intent before any side effect so a crash neither loses nor repeats work.
"""
import asyncio
import os
import uuid

from . import git
from .config import Settings
from .engine import Engine, EngineError, Profile, RunStatus
from .store import Store

# Stages after the Developer. Tickets 07 and 08 add Reviewing and Verifying here.
POST_DEVELOPER_STAGES: list[str] = []


def _slug(feature_id: int) -> str:
    return f"factory/feature-{feature_id}"


class Runner:
    def __init__(self, store: Store, engine: Engine, settings: Settings):
        self._store, self._engine, self._settings = store, engine, settings
        self._lock = asyncio.Lock()

    # --- paths ---------------------------------------------------------------------------
    def _feature_dir(self, fid: int) -> str:
        return os.path.join(self._settings.workspaces_dir, f"feature-{fid}")

    def _feature_repo(self, fid: int) -> str:
        return os.path.join(self._feature_dir(fid), "repo")

    def _ticket_dir(self, fid: int, seq: int) -> str:
        return os.path.join(self._feature_dir(fid), f"ticket-{seq}")

    def _clone_url(self) -> str:
        return self._settings.product_clone_url or f"https://github.com/{self._settings.product_repo}.git"

    # --- one pass ------------------------------------------------------------------------
    async def tick(self) -> None:
        async with self._lock:
            for feature in self._store.features_building():
                try:
                    await self._step(feature)
                except (git.GitError, EngineError, OSError) as exc:
                    self._fail(feature["id"], None, f"{type(exc).__name__}: {exc}")

    async def _step(self, feature: dict) -> None:
        fid = feature["id"]
        tickets = self._store.list_tickets(fid)
        current = next((t for t in tickets if t["stage"] != "completed"), None)
        if current is None:
            self._store.set_step(fid, "built", "active")
            self._store.add_event("feature.built", "factory", {"tickets": len(tickets)}, feature_id=fid)
            return
        if current["stage"] == "todo":
            await self._start_developer(feature, current)
        else:
            await self._check_developer(feature, current)

    # --- starting a ticket ---------------------------------------------------------------
    async def _start_developer(self, feature: dict, ticket: dict) -> None:
        fid, seq = feature["id"], ticket["seq"]
        profile = Profile(self._settings.developer_profile)
        reason = "interim: fixed developer profile from config (routing arrives in a later ticket)"
        # Intent first: the run id is chosen and stored before the engine is called.
        run_id = str(uuid.uuid4())
        agent_run = self._store.create_agent_run(
            fid, "developer", profile.value, run_id, ticket_id=ticket["id"], route_reason=reason)
        self._store.set_ticket_route(ticket["id"], profile.value, reason)
        self._store.set_ticket_stage(ticket["id"], "in_progress")
        self._store.add_event("ticket.started", "factory",
                              {"seq": seq, "profile": profile.value, "reason": reason, "run_id": run_id},
                              feature_id=fid, ticket_id=ticket["id"])
        workspace = await self._prepare_workspace(fid, seq)
        await self._engine.start_run(profile, workspace, self._developer_prompt(feature, ticket), run_id=run_id)
        self._store.add_event("ticket.developer_running", "factory", {"agent_run": agent_run, "workspace": workspace},
                              feature_id=fid, ticket_id=ticket["id"])

    async def _prepare_workspace(self, fid: int, seq: int) -> str:
        repo = self._feature_repo(fid)
        if not os.path.isdir(repo):
            os.makedirs(self._feature_dir(fid), exist_ok=True)
            await git.prepare_feature_repo(
                self._clone_url(), self._settings.github_token.get_secret_value(), repo,
                self._settings.product_branch, _slug(fid))
        dest = self._ticket_dir(fid, seq)
        if not os.path.isdir(dest):
            await git.clone_for_ticket(repo, dest, _slug(fid), f"ticket-{seq}")
        return dest

    def _developer_prompt(self, feature: dict, ticket: dict) -> str:
        spec = self._store.approved_spec(feature["id"])
        criteria = "\n".join(f"- {c}" for c in ticket["acceptance"])
        s = self._settings
        return (
            f"You are the Developer on ticket {ticket['seq']} of a feature: {ticket['title']}.\n\n"
            f"## What to build\n{ticket['body']}\n\n## Acceptance criteria\n{criteria}\n\n"
            f"## Feature spec (for context)\n{spec['markdown'] if spec else '(none)'}\n\n"
            "## Rules\n"
            f"- Work only inside the current directory, a clone of the product repository ({s.product_repo}).\n"
            "- Earlier tickets' work is already in the repository. Do not redo it.\n"
            f"- Build: `{s.build_command}`. Test: `{s.test_command}`. Run: `{s.run_command}`.\n"
            "- Write tests for the behaviour you add, and make sure they pass.\n"
            "- Commit your work to the current branch with a clear message. Do NOT push; you have no credentials.\n"
            "- When finished, reply with DONE and a short summary of what you changed."
        )

    # --- checking a running ticket -------------------------------------------------------
    async def _check_developer(self, feature: dict, ticket: dict) -> None:
        fid = feature["id"]
        runs = self._store.ticket_runs(ticket["id"], "developer")
        if not runs:  # in progress with no run: a crash between stage change and run record; start over
            self._store.set_ticket_stage(ticket["id"], "todo")
            return
        run = runs[-1]
        info = await self._engine.get_run(run["engine_run_id"])
        self._store.update_agent_run(run["id"], usage=info.usage)
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            return
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            self._fail(fid, ticket, f"The Developer run ended with status {info.status.value}.")
            return
        summary = await self._engine.final_response(run["engine_run_id"]) or ""
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)
        workspace = self._ticket_dir(fid, ticket["seq"])
        commits = await git.commits_ahead(workspace, _slug(fid))
        self._store.add_event("ticket.developer_finished", "developer",
                              {"summary": summary[:2000], "commits": commits},
                              feature_id=fid, ticket_id=ticket["id"])
        if not commits:
            self._fail(fid, ticket, "The Developer finished without committing any work.")
            return
        head = await git.integrate(self._feature_repo(fid), workspace, f"ticket-{ticket['seq']}", _slug(fid))
        self._store.add_event("ticket.integrated", "factory", {"head": head}, feature_id=fid, ticket_id=ticket["id"])
        # The post-developer stages (review, verification) slot in here in later tickets.
        self._store.set_ticket_stage(ticket["id"], "completed")
        self._store.add_event("ticket.completed", "factory", {"seq": ticket["seq"]},
                              feature_id=fid, ticket_id=ticket["id"])

    def _fail(self, fid: int, ticket: dict | None, reason: str) -> None:
        self._store.add_event("ticket.failed", "factory", {"reason": reason}, feature_id=fid,
                              ticket_id=ticket["id"] if ticket else None)
        self._store.add_event("chat.error", "factory", {"text": (
            f"Ticket {ticket['seq']} stopped: {reason}" if ticket else f"Building stopped: {reason}")},
            feature_id=fid)
        self._store.set_step(fid, "building", "waiting_on_me")

    async def retry(self, feature_id: int, seq: int) -> None:
        """Owner decision: put a stopped ticket back to To do and resume building."""
        ticket = next((t for t in self._store.list_tickets(feature_id) if t["seq"] == seq), None)
        if ticket is None or ticket["stage"] == "completed":
            raise ValueError("no such unfinished ticket")
        workspace = self._ticket_dir(feature_id, seq)
        if os.path.isdir(workspace):  # a retry starts from a fresh clone
            await asyncio.to_thread(__import__("shutil").rmtree, workspace)
        self._store.set_ticket_stage(ticket["id"], "todo")
        self._store.set_step(feature_id, "building", "active")
        self._store.add_event("ticket.retry", "owner", {"seq": seq}, feature_id=feature_id, ticket_id=ticket["id"])
