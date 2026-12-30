"""The Ticket runner: factory code drives each Ticket through its stages, one at a time.

Stages: To do -> In progress (Developer, then the test gate) -> Reviewing (Reviewer) -> Completed.
(Verifying is added by a later ticket.) Every pass (`tick`) is safe to repeat: it reads durable state,
takes at most one step per Feature, and records intent before any side effect, so a crash neither
loses nor repeats work. Agents propose; this code decides.
"""
import asyncio
import os
import shutil
import uuid

from . import git
from .actions import parse_reply
from .config import Settings
from .engine import Engine, EngineError, Profile, RunStatus
from .store import Store

EXCERPT = 3000


def _branch(feature_id: int) -> str:
    return f"factory/feature-{feature_id}"


def _tail(text: str, limit: int = EXCERPT) -> str:
    return text if len(text) <= limit else "...\n" + text[-limit:]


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
                    self._stop(feature["id"], None, f"{type(exc).__name__}: {exc}")

    async def _step(self, feature: dict) -> None:
        fid = feature["id"]
        tickets = self._store.list_tickets(fid)
        current = next((t for t in tickets if t["stage"] != "completed"), None)
        if current is None:
            self._store.set_step(fid, "built", "active")
            self._store.add_event("feature.built", "factory", {"tickets": len(tickets)}, feature_id=fid)
        elif current["stage"] == "todo":
            await self._start_developer(feature, current)
        elif current["stage"] == "in_progress":
            await self._check_developer(feature, current)
        elif current["stage"] == "reviewing":
            await self._check_reviewer(feature, current)

    def _event(self, kind: str, actor: str, feature: dict, ticket: dict, **data) -> None:
        self._store.add_event(kind, actor, data, feature_id=feature["id"], ticket_id=ticket["id"])

    # --- Developer -----------------------------------------------------------------------
    async def _start_developer(self, feature: dict, ticket: dict) -> None:
        fid, seq = feature["id"], ticket["seq"]
        profile = Profile(self._settings.developer_profile)
        reason = "interim: fixed developer profile from config (routing arrives in a later ticket)"
        run_id = str(uuid.uuid4())  # chosen and stored before the engine is called
        agent_run = self._store.create_agent_run(
            fid, "developer", profile.value, run_id, ticket_id=ticket["id"], route_reason=reason)
        self._store.set_ticket_route(ticket["id"], profile.value, reason)
        self._store.set_ticket_stage(ticket["id"], "in_progress")
        self._event("ticket.started", "factory", feature, ticket, seq=seq, profile=profile.value,
                    reason=reason, run_id=run_id)
        workspace = await self._prepare_workspace(fid, seq)
        await self._engine.start_run(profile, workspace, self._developer_prompt(feature, ticket), run_id=run_id)
        self._event("ticket.developer_running", "factory", feature, ticket, agent_run=agent_run, workspace=workspace)

    async def _prepare_workspace(self, fid: int, seq: int) -> str:
        repo = self._feature_repo(fid)
        if not os.path.isdir(repo):
            os.makedirs(self._feature_dir(fid), exist_ok=True)
            await git.prepare_feature_repo(
                self._clone_url(), self._settings.github_token.get_secret_value(), repo,
                self._settings.product_branch, _branch(fid))
        dest = self._ticket_dir(fid, seq)
        if not os.path.isdir(dest):
            await git.clone_for_ticket(repo, dest, _branch(fid), f"ticket-{seq}")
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
            "- The factory will run the build and tests itself, then a separate Reviewer will check your work.\n"
            "- When finished, reply with DONE and a short summary of what you changed."
        )

    async def _check_developer(self, feature: dict, ticket: dict) -> None:
        fid = feature["id"]
        runs = self._store.ticket_runs(ticket["id"], "developer")
        if not runs:  # in progress with no run: a crash between the stage change and the run record
            self._store.set_ticket_stage(ticket["id"], "todo")
            return
        run = runs[-1]
        info = await self._engine.get_run(run["engine_run_id"])
        self._store.update_agent_run(run["id"], usage=info.usage)
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            return
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            self._stop(fid, ticket, f"The Developer run ended with status {info.status.value}.")
            return
        if run["feedback_baseline"] is not None:  # feedback was sent: wait for a genuinely new answer
            if len(await self._engine.events(run["engine_run_id"])) <= run["feedback_baseline"]:
                return
            self._store.set_feedback_baseline(run["id"], None)
        summary = await self._engine.final_response(run["engine_run_id"]) or ""
        workspace = self._ticket_dir(fid, ticket["seq"])
        commits = await git.commits_ahead(workspace, _branch(fid))
        self._event("ticket.developer_finished", "developer", feature, ticket, summary=summary[:2000], commits=commits)
        if not commits:
            self._stop(fid, ticket, "The Developer finished without committing any work.")
            return
        failure = await self._run_gate(feature, ticket, workspace)
        if failure:
            await self._round_failed(feature, ticket, run, "gate", failure)
            return
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)
        self._store.set_ticket_stage(ticket["id"], "reviewing")
        self._event("ticket.stage", "factory", feature, ticket, stage="reviewing")

    # --- test gate (runs in the sandbox, judged here) ------------------------------------
    async def _run_gate(self, feature: dict, ticket: dict, workspace: str) -> str | None:
        """Run build then test. Returns a description of the failure, or None when both pass."""
        for label, command in (("build", self._settings.build_command), ("test", self._settings.test_command)):
            if not command.strip():
                continue
            result = await self._engine.execute(workspace, command, self._settings.gate_command_timeout_seconds)
            passed = result.exit_code == 0
            self._event("ticket.gate", "factory", feature, ticket, step=label, command=command,
                        passed=passed, exit_code=result.exit_code, timed_out=result.timed_out,
                        output=_tail(result.output))
            if not passed:
                how = "timed out" if result.timed_out else f"failed with exit code {result.exit_code}"
                return f"`{command}` ({label}) {how}.\nOutput (end):\n{_tail(result.output)}"
        return None

    # --- failed rounds -------------------------------------------------------------------
    async def _round_failed(self, feature: dict, ticket: dict, dev_run: dict, source: str, detail: str) -> None:
        fid = feature["id"]
        failed = self._store.count_events(fid, "ticket.round_failed", ticket["id"]) + 1
        self._event("ticket.round_failed", "factory", feature, ticket, source=source, round=failed, detail=_tail(detail))
        if failed >= self._settings.max_failed_rounds_primary:
            self._stop(fid, ticket, f"{failed} failed rounds (last: {source}). Escalation arrives in a later ticket; "
                                    "it needs your decision.")
            return
        advice = ("The factory ran the checks and they failed." if source == "gate"
                  else "The Reviewer asked for changes.")
        await self._engine.send_message(
            dev_run["engine_run_id"],
            f"{advice}\n{detail}\nFix the problem, make sure the build and tests pass, and commit again. "
            "Reply DONE with a short summary.", run=True)
        baseline = len(await self._engine.events(dev_run["engine_run_id"]))
        self._store.set_feedback_baseline(dev_run["id"], baseline)
        self._store.set_run_status(dev_run["id"], "running")
        if ticket["stage"] != "in_progress":
            self._store.set_ticket_stage(ticket["id"], "in_progress")
            self._event("ticket.stage", "factory", feature, ticket, stage="in_progress", reason=f"{source} failed")

    # --- Reviewer ------------------------------------------------------------------------
    async def _check_reviewer(self, feature: dict, ticket: dict) -> None:
        fid = feature["id"]
        workspace = self._ticket_dir(fid, ticket["seq"])
        open_runs = [r for r in self._store.ticket_runs(ticket["id"], "reviewer") if r["status"] == "running"]
        if not open_runs:
            await self._start_reviewer(feature, ticket, workspace)
            return
        run = open_runs[-1]
        info = await self._engine.get_run(run["engine_run_id"])
        self._store.update_agent_run(run["id"], usage=info.usage)
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            return
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            self._stop(fid, ticket, f"The Reviewer run ended with status {info.status.value}.")
            return
        reply = await self._engine.final_response(run["engine_run_id"]) or ""
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)
        await self._restore_if_touched(feature, ticket, workspace, run)
        _, actions = parse_reply(reply)
        verdicts = [a for a in actions if a.name == "review_verdict"]
        verdict = verdicts[0].attrs.get("verdict") if verdicts else None
        comments = verdicts[0].body if verdicts else ""
        if verdict not in ("approve", "changes") or (verdict == "changes" and not comments):
            unclear = self._store.count_events(fid, "ticket.review_unclear", ticket["id"]) + 1
            self._event("ticket.review_unclear", "factory", feature, ticket, attempt=unclear, reply=_tail(reply, 1000))
            if unclear >= 2:
                self._stop(fid, ticket, "The Reviewer did not give a clear verdict twice.")
            return  # the next pass starts a fresh Reviewer
        self._event("ticket.reviewed", "reviewer", feature, ticket, verdict=verdict, comments=comments[:3000])
        if verdict == "changes":
            dev_run = self._store.ticket_runs(ticket["id"], "developer")[-1]
            await self._round_failed(feature, ticket, dev_run, "review", comments)
            return
        head = await git.integrate(self._feature_repo(fid), workspace, f"ticket-{ticket['seq']}", _branch(fid))
        self._event("ticket.integrated", "factory", feature, ticket, head=head)
        self._store.set_ticket_stage(ticket["id"], "completed")
        self._event("ticket.completed", "factory", feature, ticket, seq=ticket["seq"])

    async def _start_reviewer(self, feature: dict, ticket: dict, workspace: str) -> None:
        fid = feature["id"]
        profile = Profile(self._settings.reviewer_profile)
        head = await git.run_git("rev-parse", "HEAD", cwd=workspace)
        run_id = str(uuid.uuid4())
        self._store.create_agent_run(fid, "reviewer", profile.value, run_id, ticket_id=ticket["id"],
                                     route_reason="review always uses the strongest reviewer profile")
        self._event("ticket.review_started", "factory", feature, ticket, run_id=run_id, head=head)
        await self._engine.start_run(profile, workspace, self._reviewer_prompt(feature, ticket), run_id=run_id)

    def _reviewer_prompt(self, feature: dict, ticket: dict) -> str:
        criteria = "\n".join(f"- {c}" for c in ticket["acceptance"])
        return (
            f"You are the Reviewer for ticket {ticket['seq']}: {ticket['title']}. You did not write this code.\n\n"
            f"## What the ticket asked for\n{ticket['body']}\n\n## Acceptance criteria\n{criteria}\n\n"
            "## How to review\n"
            f"- Inspect the change with `git diff {_branch(feature['id'])}...HEAD` and `git log`.\n"
            "- Check it against the acceptance criteria, for correctness bugs, missing tests, and scope creep.\n"
            "- You may read files and run read-only commands. Do NOT modify, create or commit any file.\n\n"
            "## Your verdict\n"
            "End your reply with exactly one block, with nothing after it:\n"
            '<factory-action name="review_verdict" verdict="approve">one-line reason</factory-action>\n'
            "or, when changes are needed (list each problem, specific and checkable):\n"
            '<factory-action name="review_verdict" verdict="changes">\n- problem 1\n- problem 2\n</factory-action>'
        )

    async def _restore_if_touched(self, feature: dict, ticket: dict, workspace: str, run: dict) -> None:
        """A Reviewer must not change the code. If it did, put the clone back as it was."""
        started = next((e for e in reversed(self._store.list_events(feature["id"], ("ticket.review_started",)))
                        if e["ticket_id"] == ticket["id"]), None)
        head = await git.run_git("rev-parse", "HEAD", cwd=workspace)
        dirty = await git.run_git("status", "--porcelain", cwd=workspace)
        if started and (head != started["data"]["head"] or dirty):
            await git.run_git("reset", "--hard", started["data"]["head"], cwd=workspace)
            await git.run_git("clean", "-fd", cwd=workspace)
            self._event("reviewer.modified_files", "factory", feature, ticket, head_before=started["data"]["head"],
                        head_after=head, dirty=bool(dirty))

    # --- stopping and retrying -----------------------------------------------------------
    def _stop(self, fid: int, ticket: dict | None, reason: str) -> None:
        self._store.add_event("ticket.failed", "factory", {"reason": reason}, feature_id=fid,
                              ticket_id=ticket["id"] if ticket else None)
        self._store.add_event("chat.error", "factory", {"text": (
            f"Ticket {ticket['seq']} stopped: {reason}" if ticket else f"Building stopped: {reason}")},
            feature_id=fid)
        self._store.set_step(fid, "building", "waiting_on_me")

    async def retry(self, feature_id: int, seq: int) -> None:
        """Owner decision: put a stopped ticket back to To do and resume building from a fresh clone."""
        ticket = next((t for t in self._store.list_tickets(feature_id) if t["seq"] == seq), None)
        if ticket is None or ticket["stage"] == "completed":
            raise ValueError("no such unfinished ticket")
        workspace = self._ticket_dir(feature_id, seq)
        if os.path.isdir(workspace):
            await asyncio.to_thread(shutil.rmtree, workspace)
        for run in self._store.ticket_runs(ticket["id"]):
            if run["status"] == "running":
                self._store.set_run_status(run["id"], "abandoned")
        self._store.set_ticket_stage(ticket["id"], "todo")
        self._store.set_step(feature_id, "building", "active")
        self._store.add_event("ticket.retry", "owner", {"seq": seq}, feature_id=feature_id, ticket_id=ticket["id"])
