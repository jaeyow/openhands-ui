"""The Ticket runner: factory code drives each Ticket through its stages, one at a time.

Stages: To do -> In progress (Developer, then the test gate) -> Reviewing (Reviewer) -> Verifying
(a server Preview and a Verifier) -> Completed. Every pass (`tick`) is safe to repeat: it reads durable state,
takes at most one step per Feature, and records intent before any side effect, so a crash neither
loses nor repeats work. Agents propose; this code decides.
"""
import asyncio
import os
import shutil
import uuid
from datetime import datetime, timezone
from typing import Callable

from . import git
from .actions import parse_reply
from .config import Settings
from .engine import Engine, EngineError, EngineNotFound, Profile, RunInfo, RunStatus, agent_replied
from .routing import route_ticket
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
        self.clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)  # replaceable in tests
        self._watch_state: dict[str, tuple[str, int, datetime]] = {}  # run id -> (what, events, since)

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
    async def snapshot_logs(self) -> None:
        """Keep our own copy of every ended agent run's event stream, so records outlive the agent server."""
        import json
        for run in self._store.unlogged_finished_runs():
            try:
                events = await self._engine.events(run["engine_run_id"])
            except EngineError:
                continue
            lines = []
            for e in events:
                if e.kind in ("SystemPromptEvent", "ConversationStateUpdateEvent"):
                    continue
                lines.append({"ts": e.timestamp, "kind": e.kind, "source": e.source, "summary": e.summary,
                              "raw": json.dumps(e.raw)[:3000]})
            self._store.save_run_log(run["id"], json.dumps(lines))

    async def tick(self) -> None:
        await self.snapshot_logs()
        async with self._lock:
            for feature in self._store.features_pausing():
                try:
                    await self._settle_pause(feature)
                except EngineError:
                    pass  # try again on the next pass
            for feature in self._store.features_building():
                try:
                    await self._step(feature)
                except (git.GitError, EngineError, OSError) as exc:
                    self._stop(feature["id"], None, f"{type(exc).__name__}: {exc}")
                    await self._release_previews(feature["id"])

    async def _step(self, feature: dict) -> None:
        fid = feature["id"]
        tickets = self._store.list_tickets(fid)
        current = next((t for t in tickets if t["stage"] != "completed"), None)
        if current is not None:
            current = self._account_time(feature, current)
            hit = self._caps_hit(feature, current)
            if hit:
                await self._cap_stop(feature, current, hit)
                return
        if current is None:
            self._store.set_step(fid, "built", "active")
            self._store.add_event("feature.built", "factory", {"tickets": len(tickets)}, feature_id=fid)
        elif current["stage"] == "todo":
            await self._start_developer(feature, current)
        elif current["stage"] == "in_progress":
            await self._check_developer(feature, current)
        elif current["stage"] == "reviewing":
            await self._check_reviewer(feature, current)
        elif current["stage"] == "verifying":
            await self._check_verifier(feature, current)

    async def _info(self, run: dict) -> RunInfo:
        """The run's state. If the engine has never heard of it (a crash before it was started), start it
        now with the same id and the stored prompt: starting twice with one id is a no-op."""
        try:
            return await self._engine.get_run(run["engine_run_id"])
        except EngineNotFound:
            if not run.get("prompt"):
                raise
            await self._engine.start_run(Profile(run["profile"]), run["workspace"], run["prompt"],
                                         run_id=run["engine_run_id"])
            return RunInfo(run["engine_run_id"], RunStatus.RUNNING)

    async def _watch(self, feature: dict, ticket: dict, run: dict, info: RunInfo) -> None:
        """An agent the engine does not report as working, or that has gone silent, gets a nudge (after a
        crash or a reboot of the agent server, runs can be left idle, paused or silently dead)."""
        now = self.clock()
        s = self._settings
        if info.status in (RunStatus.PAUSED, RunStatus.IDLE):
            what, count = "idle", 0
        else:
            what, count = "running", len(await self._engine.events(run["engine_run_id"]))
        prev = self._watch_state.get(run["engine_run_id"])
        if prev is None or prev[0] != what or (what == "running" and prev[1] != count):
            self._watch_state[run["engine_run_id"]] = (what, count, now)
            return
        waited = (now - prev[2]).total_seconds()
        if what == "idle" and waited >= s.stall_resume_seconds:
            self._event("run.nudged", "factory", feature, ticket, run=run["engine_run_id"], role=run["role"],
                        why=f"the {run['role']} was {info.status.value} for {int(waited)}s while the feature is active")
            self._watch_state.pop(run["engine_run_id"], None)
            await self._engine.resume(run["engine_run_id"])
        elif what == "running" and waited >= s.stall_silent_minutes * 60:
            self._event("run.nudged", "factory", feature, ticket, run=run["engine_run_id"], role=run["role"],
                        why=f"the {run['role']} produced no activity for {int(waited / 60)} minutes")
            self._watch_state.pop(run["engine_run_id"], None)
            await self._engine.interrupt(run["engine_run_id"])
            await self._engine.resume(run["engine_run_id"])

    def _event(self, kind: str, actor: str, feature: dict, ticket: dict, **data) -> None:
        self._store.add_event(kind, actor, data, feature_id=feature["id"], ticket_id=ticket["id"])

    # --- Developer -----------------------------------------------------------------------
    def model_label(self, profile: Profile | str) -> str:
        return (self._settings.claude_model_label if str(getattr(profile, "value", profile)) == "claude-code"
                else self._settings.qwen_model_label)

    def _choose_route(self, ticket: dict) -> tuple[Profile, str]:
        """The Owner's override wins; otherwise the routing rules decide. Either way the reason is kept."""
        if ticket.get("route_override"):
            why = ticket.get("route_override_reason") or "no reason given"
            return Profile(ticket["route_override"]), f"Owner override: {why}"
        r = route_ticket(ticket)
        return r.profile, r.reason

    async def _start_developer(self, feature: dict, ticket: dict) -> None:
        fid, seq = feature["id"], ticket["seq"]
        profile, reason = self._choose_route(ticket)
        run_id = str(uuid.uuid4())  # chosen and stored, with the prompt, before the engine is called
        agent_run = self._store.create_agent_run(
            fid, "developer", profile.value, run_id, ticket_id=ticket["id"], route_reason=reason,
            model=self.model_label(profile), prompt=self._developer_prompt(feature, ticket),
            workspace=self._ticket_dir(fid, seq))
        self._store.set_ticket_route(ticket["id"], profile.value, reason)
        self._store.set_ticket_started(ticket["id"])
        self._store.set_ticket_stage(ticket["id"], "in_progress")
        self._event("ticket.started", "factory", feature, ticket, seq=seq, profile=profile.value,
                    reason=reason, run_id=run_id)
        workspace = await self._prepare_workspace(fid, seq)
        await self._engine.start_run(profile, workspace, self._store.get_agent_run(agent_run)["prompt"], run_id=run_id)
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
            ticket = next(t for t in self._store.list_tickets(fid) if t["seq"] == seq)
            self._store.set_ticket_base(ticket["id"], await git.run_git("rev-parse", "HEAD", cwd=dest))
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
        await self._prepare_workspace(fid, ticket["seq"])  # idempotent; a crash may have left it unmade
        info = await self._info(run)
        self._store.update_agent_run(run["id"], usage=info.usage)
        if run["feedback_baseline"] is not None:
            await self._deliver_feedback(run)  # a crash may have lost the message: send it again if so
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            await self._watch(feature, ticket, run, info)
            return
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            self._stop(fid, ticket, f"The Developer run ended with status {info.status.value}.")
            return
        if run["feedback_baseline"] is not None:  # feedback was sent: wait for the agent to actually answer it
            if not agent_replied(await self._engine.events(run["engine_run_id"])):
                return
            self._store.set_feedback_baseline(run["id"], None)
            self._store.set_pending_feedback(run["id"], None)
        summary = await self._engine.final_response(run["engine_run_id"]) or ""
        workspace = self._ticket_dir(fid, ticket["seq"])
        commits = await git.commits_ahead(workspace, _branch(fid))
        head = await git.run_git("rev-parse", "HEAD", cwd=workspace)
        if not self._seen(fid, ticket, "ticket.developer_finished", head=head, run=run["engine_run_id"]):
            self._event("ticket.developer_finished", "developer", feature, ticket, summary=summary[:2000],
                        commits=commits, head=head, run=run["engine_run_id"])
        if not commits:
            self._stop(fid, ticket, "The Developer finished without committing any work.")
            return
        failure = await self._run_gate(feature, ticket, workspace)
        if failure:
            await self._round_failed(feature, ticket, run, "gate", failure, trigger=f"gate:{run['engine_run_id']}:{head}")
            return
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)
        self._store.set_ticket_stage(ticket["id"], "reviewing")
        self._event("ticket.stage", "factory", feature, ticket, stage="reviewing")

    def _seen(self, fid: int, ticket: dict, kind: str, **match) -> bool:
        """Has this exact event already been recorded? Used so a replay after a crash does not repeat it."""
        return any(e["ticket_id"] == ticket["id"] and all(e["data"].get(k) == v for k, v in match.items())
                   for e in self._store.list_events(fid, (kind,)))

    async def _deliver_feedback(self, run: dict) -> None:
        """Feedback is recorded before it is sent. If the engine's history shows it never arrived, send it."""
        run = self._store.get_agent_run(run["id"])
        if run["feedback_baseline"] is None or not run["pending_feedback"]:
            return
        if len(await self._engine.events(run["engine_run_id"])) < run["feedback_baseline"]:
            await self._engine.send_message(run["engine_run_id"], run["pending_feedback"], run=True)

    # --- test gate (runs in the sandbox, judged here) ------------------------------------
    async def _run_gate(self, feature: dict, ticket: dict, workspace: str) -> str | None:
        """Run build then test. Returns a description of the failure, or None when both pass."""
        transcript = []
        for label, command in (("build", self._settings.build_command), ("test", self._settings.test_command)):
            if not command.strip():
                continue
            # FACTORY_GATE=1 lets a product tell the factory's official check from a developer's own run.
            result = await self._engine.execute(
                workspace, f"export FACTORY_GATE=1; {command}", self._settings.gate_command_timeout_seconds)
            passed = result.exit_code == 0
            self._event("ticket.gate", "factory", feature, ticket, step=label, command=command,
                        passed=passed, exit_code=result.exit_code, timed_out=result.timed_out,
                        output=_tail(result.output))
            if not passed:
                how = "timed out" if result.timed_out else f"failed with exit code {result.exit_code}"
                return f"`{command}` ({label}) {how}.\nOutput (end):\n{_tail(result.output)}"
            transcript.append(f"$ {command}\n{result.output}\n(exit code {result.exit_code})\n")
        # Proof of the passing gate replaces any earlier proof for this ticket.
        self._store.clear_proofs(ticket["id"])
        self._write_proof(feature, ticket, "test_output", "tests.txt", "\n".join(transcript))
        return None

    # --- proof ---------------------------------------------------------------------------
    def _proof_dir(self, fid: int, seq: int) -> str:
        return os.path.join(self._feature_dir(fid), "proof", f"ticket-{seq}")

    def _write_proof(self, feature: dict, ticket: dict, kind: str, name: str, text: str) -> None:
        directory = self._proof_dir(feature["id"], ticket["seq"])
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        with open(path, "w") as f:
            f.write(self._store.redact(text))
        self._store.add_proof(feature["id"], ticket["id"], kind, name, path)

    def _collect_proof(self, feature: dict, ticket: dict) -> None:
        """Register what the Verifier left in the proof folder."""
        directory = self._proof_dir(feature["id"], ticket["seq"])
        known = {p["name"] for p in self._store.list_proofs(ticket["id"])}
        for name in sorted(os.listdir(directory)) if os.path.isdir(directory) else []:
            if name in known or name.startswith("."):
                continue
            lower = name.lower()
            kind = ("screenshot" if lower.endswith((".png", ".jpg", ".jpeg", ".webp"))
                    else "report" if lower.endswith((".md", ".txt")) else None)
            if kind:
                self._store.add_proof(feature["id"], ticket["id"], kind, name, os.path.join(directory, name))

    # --- failed rounds -------------------------------------------------------------------
    async def _round_failed(self, feature: dict, ticket: dict, dev_run: dict, source: str, detail: str,
                            trigger: str = "") -> None:
        fid = feature["id"]
        trigger = trigger or f"{source}:{uuid.uuid4()}"
        prior = [e for e in self._store.list_events(fid, ("ticket.round_failed",))
                 if e["ticket_id"] == ticket["id"] and e["data"].get("run") == dev_run["engine_run_id"]]
        done = next((e for e in prior if e["data"].get("trigger") == trigger), None)  # replay after a crash
        in_run = done["data"]["round"] if done else 1 + len(prior)
        if not done:
            self._event("ticket.round_failed", "factory", feature, ticket, source=source, round=in_run,
                        run=dev_run["engine_run_id"], profile=dev_run["profile"], trigger=trigger,
                        detail=_tail(detail))
        escalated = dev_run["profile"] == self._settings.escalation_profile
        cap = self._settings.max_failed_rounds_escalated if escalated else self._settings.max_failed_rounds_primary
        if in_run >= cap:
            if not escalated:
                await self._escalate(feature, ticket, dev_run, source, in_run, trigger)
            else:
                self._stop(fid, ticket, f"{in_run} failed rounds on {dev_run['profile']} (last: {source}). "
                                        "It needs your decision.")
            return
        advice = {"gate": "The factory ran the checks and they failed.",
                  "review": "The Reviewer asked for changes.",
                  "verify": "The Verifier tried the running product and it did not meet the acceptance criteria.",
                  "preview": "The factory could not start the product to verify it."}[source]
        text = (f"{advice}\n{detail}\nFix the problem, make sure the build and tests pass, and commit again. "
                "Reply DONE with a short summary.")
        if dev_run["feedback_baseline"] is None:  # record the feedback and what the history must show, then send
            baseline = len(await self._engine.events(dev_run["engine_run_id"])) + 1
            self._store.set_pending_feedback(dev_run["id"], text)
            self._store.set_feedback_baseline(dev_run["id"], baseline)
        self._store.set_run_status(dev_run["id"], "running")
        if ticket["stage"] != "in_progress":
            self._store.set_ticket_stage(ticket["id"], "in_progress")
            self._event("ticket.stage", "factory", feature, ticket, stage="in_progress", reason=f"{source} failed")
        await self._deliver_feedback(dev_run)

    def _history(self, feature: dict, ticket: dict) -> str:
        """Everything that happened on this ticket, for the agent that takes over."""
        lines = []
        for e in self._store.list_events(feature["id"]):
            if e["ticket_id"] != ticket["id"]:
                continue
            d = e["data"]
            if e["kind"] == "ticket.developer_finished":
                lines.append(f"- Developer ({d.get('commits') and len(d['commits'])} commits) said: {d.get('summary', '')[:600]}")
            elif e["kind"] == "ticket.round_failed":
                lines.append(f"- Round {d['round']} failed at {d['source']} (agent {d.get('profile')}):\n{d['detail'][:1500]}")
        return _tail("\n".join(lines), 6000)

    async def _escalate(self, feature: dict, ticket: dict, old_run: dict, source: str, rounds: int,
                        trigger: str = "") -> None:
        """Hand the ticket to the stronger agent, in the same workspace, with the full history."""
        fid = feature["id"]
        if any(r["id"] > old_run["id"] for r in self._store.ticket_runs(ticket["id"], "developer")):
            return  # already handed over (a replay after a crash); the new run is started by the normal checks
        profile = Profile(self._settings.escalation_profile)
        reason = (f"escalated from {old_run['profile']} to {profile.value} after {rounds} failed rounds "
                  f"(last failure: {source})")
        try:
            await self._engine.interrupt(old_run["engine_run_id"])
        except EngineError:
            pass
        run_id = str(uuid.uuid4())
        prompt = (self._developer_prompt(feature, ticket)
                  + "\n\n## You are taking over\n"
                  "Another agent already worked on this ticket and could not get it accepted. Their work is committed "
                  "in this repository (see `git log`). Here is the full history of what went wrong:\n"
                  + self._history(feature, ticket)
                  + "\n\nFix the remaining problems, make sure the build and tests pass, and commit.")
        workspace = self._ticket_dir(fid, ticket["seq"])
        agent_run = self._store.create_agent_run(  # intent: the new run exists in our records before the engine
            fid, "developer", profile.value, run_id, ticket_id=ticket["id"], route_reason=reason,
            model=self.model_label(profile), prompt=prompt, workspace=workspace)
        self._store.set_run_status(old_run["id"], "escalated")
        self._store.set_ticket_route(ticket["id"], profile.value, reason)
        if ticket["stage"] != "in_progress":
            self._store.set_ticket_stage(ticket["id"], "in_progress")
        self._event("ticket.escalated", "factory", feature, ticket, from_profile=old_run["profile"],
                    to_profile=profile.value, rounds=rounds, reason=reason, run_id=run_id)
        await self._engine.start_run(profile, workspace, prompt, run_id=run_id)
        self._event("ticket.developer_running", "factory", feature, ticket, agent_run=agent_run, workspace=workspace)

    # --- Reviewer ------------------------------------------------------------------------
    async def _check_reviewer(self, feature: dict, ticket: dict) -> None:
        fid = feature["id"]
        workspace = self._ticket_dir(fid, ticket["seq"])
        open_runs = [r for r in self._store.ticket_runs(ticket["id"], "reviewer") if r["status"] == "running"]
        if not open_runs:
            await self._start_reviewer(feature, ticket, workspace)
            return
        run = open_runs[-1]
        info = await self._info(run)
        self._store.update_agent_run(run["id"], usage=info.usage)
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            await self._watch(feature, ticket, run, info)
            return
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            self._stop(fid, ticket, f"The Reviewer run ended with status {info.status.value}.")
            return
        reply = await self._engine.final_response(run["engine_run_id"]) or ""
        # The run is marked finished only after its verdict has been acted on, so a crash replays the verdict.
        await self._restore_if_touched(feature, ticket, workspace, run)
        _, actions = parse_reply(reply)
        verdicts = [a for a in actions if a.name == "review_verdict"]
        verdict = verdicts[0].attrs.get("verdict") if verdicts else None
        comments = verdicts[0].body if verdicts else ""
        if verdict not in ("approve", "changes") or (verdict == "changes" and not comments):
            if not self._seen(fid, ticket, "ticket.review_unclear", run=run["engine_run_id"]):
                unclear = self._store.count_events(fid, "ticket.review_unclear", ticket["id"]) + 1
                self._event("ticket.review_unclear", "factory", feature, ticket, attempt=unclear,
                            reply=_tail(reply, 1000), run=run["engine_run_id"])
                if unclear >= 2:
                    self._stop(fid, ticket, "The Reviewer did not give a clear verdict twice.")
            self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)
            return  # the next pass starts a fresh Reviewer
        if not self._seen(fid, ticket, "ticket.reviewed", run=run["engine_run_id"]):
            self._event("ticket.reviewed", "reviewer", feature, ticket, verdict=verdict,
                        comments=comments[:3000], run=run["engine_run_id"])
        if verdict == "changes":
            dev_run = self._store.ticket_runs(ticket["id"], "developer")[-1]
            await self._round_failed(feature, ticket, dev_run, "review", comments,
                                     trigger=f"review:{run['engine_run_id']}")
        else:
            self._store.set_ticket_stage(ticket["id"], "verifying")
            self._event("ticket.stage", "factory", feature, ticket, stage="verifying")
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)

    async def _start_reviewer(self, feature: dict, ticket: dict, workspace: str) -> None:
        fid = feature["id"]
        profile = Profile(self._settings.reviewer_profile)
        head = await git.run_git("rev-parse", "HEAD", cwd=workspace)
        run_id = str(uuid.uuid4())
        prompt = self._reviewer_prompt(feature, ticket)
        self._store.create_agent_run(fid, "reviewer", profile.value, run_id, ticket_id=ticket["id"],
                                     route_reason="review always uses the strongest reviewer profile",
                                     model=self.model_label(profile), prompt=prompt, workspace=workspace)
        self._event("ticket.review_started", "factory", feature, ticket, run_id=run_id, head=head)
        await self._engine.start_run(profile, workspace, prompt, run_id=run_id)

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

    async def _restore_if_touched(self, feature: dict, ticket: dict, workspace: str, run: dict,
                                  started_kind: str = "ticket.review_started") -> None:
        """A Reviewer or Verifier must not change the code. If it did, put the clone back as it was."""
        started = next((e for e in reversed(self._store.list_events(feature["id"], (started_kind,)))
                        if e["ticket_id"] == ticket["id"]), None)
        head = await git.run_git("rev-parse", "HEAD", cwd=workspace)
        dirty = await git.run_git("status", "--porcelain", cwd=workspace)
        if started and (head != started["data"]["head"] or dirty):
            await git.run_git("reset", "--hard", started["data"]["head"], cwd=workspace)
            await git.run_git("clean", "-fd", cwd=workspace)
            self._event("reviewer.modified_files", "factory", feature, ticket, head_before=started["data"]["head"],
                        head_after=head, dirty=bool(dirty))

    # --- Verifier and Preview --------------------------------------------------------------
    def _public_url(self, port: int) -> str:
        return self._settings.preview_public_url_template.format(port=port)

    async def _check_verifier(self, feature: dict, ticket: dict) -> None:
        fid = feature["id"]
        workspace = self._ticket_dir(fid, ticket["seq"])
        open_runs = [r for r in self._store.ticket_runs(ticket["id"], "verifier") if r["status"] == "running"]
        preview = self._store.active_preview(ticket["id"])
        if open_runs:
            await self._collect_verifier(feature, ticket, workspace, open_runs[-1])
            return
        if preview is None:
            await self._start_preview(feature, ticket, workspace)
        elif preview["status"] == "starting":  # crashed between intent and start: clean up, then begin again
            await self._reap_orphans(preview["port"])
            self._store.update_preview(preview["id"], "stopped")
        elif preview["status"] == "running":
            await self._await_preview(feature, ticket, workspace, preview)
        elif preview["status"] == "ready":
            await self._start_verifier(feature, ticket, workspace, preview)

    def _free_port(self) -> int:
        s = self._settings
        used = self._store.used_ports()
        for port in range(s.preview_port_start, s.preview_port_start + s.preview_port_count):
            if port not in used:
                return port
        raise EngineError("no free preview port")

    async def _start_preview(self, feature: dict, ticket: dict, workspace: str) -> None:
        port = self._free_port()
        preview_id = self._store.create_preview(ticket["id"], port)  # intent first
        handle = await self._engine.start_background(workspace, f"PORT={port} {self._settings.run_command}")
        self._store.update_preview(preview_id, "running", handle)
        self._event("ticket.preview_started", "factory", feature, ticket, port=port, url=self._public_url(port))

    async def _await_preview(self, feature: dict, ticket: dict, workspace: str, preview: dict) -> None:
        port = preview["port"]
        probe = await self._engine.execute(
            workspace, f"curl -s -o /dev/null -m 5 -w '%{{http_code}}' http://localhost:{port}/", 15)
        code = probe.output.strip()[-3:]
        if probe.exit_code == 0 and code.isdigit() and code != "000":
            self._store.update_preview(preview["id"], "ready")
            self._event("ticket.preview_ready", "factory", feature, ticket, port=port, http_status=int(code))
            return
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(preview["started_at"].replace("Z", "+00:00"))).total_seconds()
        if age > self._settings.preview_startup_timeout_seconds:
            log = await self._stop_preview(feature, ticket, preview)
            await self._round_failed(feature, ticket, self._store.ticket_runs(ticket["id"], "developer")[-1], "preview",
                                     f"The Preview (`{self._settings.run_command}` with PORT={port}) did not respond "
                                     f"within {self._settings.preview_startup_timeout_seconds}s.\nIts output:\n{_tail(log)}")

    async def _stop_preview(self, feature: dict, ticket: dict, preview: dict) -> str:
        log = ""
        try:
            if preview.get("handle"):
                log = await self._engine.stop_background(preview["handle"])
        except EngineNotFound:
            pass  # the engine has no such process any more (for example after a reboot): it is stopped
        # Recorded as stopped only once it really is; if stopping failed the record stays, and it is retried.
        self._store.update_preview(preview["id"], "stopped")
        self._event("ticket.preview_stopped", "factory", feature, ticket, port=preview["port"])
        return log

    async def _release_previews(self, fid: int) -> None:
        for t in self._store.list_tickets(fid):
            preview = self._store.active_preview(t["id"])
            if preview:
                try:
                    await self._stop_preview({"id": fid}, t, preview)
                except EngineError:
                    pass

    async def _start_verifier(self, feature: dict, ticket: dict, workspace: str, preview: dict) -> None:
        fid = feature["id"]
        profile = Profile(self._settings.verifier_profile)
        head = await git.run_git("rev-parse", "HEAD", cwd=workspace)
        proof_dir = self._proof_dir(fid, ticket["seq"])
        os.makedirs(proof_dir, exist_ok=True)
        run_id = str(uuid.uuid4())
        prompt = self._verifier_prompt(ticket, preview["port"], proof_dir)
        self._store.create_agent_run(fid, "verifier", profile.value, run_id, ticket_id=ticket["id"],
                                     route_reason="verification always uses the strongest profile",
                                     model=self.model_label(profile), prompt=prompt, workspace=workspace)
        self._event("ticket.verify_started", "factory", feature, ticket, run_id=run_id, head=head,
                    url=self._public_url(preview["port"]))
        await self._engine.start_run(profile, workspace, prompt, run_id=run_id)

    def _verifier_prompt(self, ticket: dict, port: int, proof_dir: str) -> str:
        criteria = "\n".join(f"- {c}" for c in ticket["acceptance"])
        return (
            f"You are the Verifier for ticket {ticket['seq']}: {ticket['title']}. You did not write this code.\n\n"
            f"## What the ticket asked for\n{ticket['body']}\n\n## Acceptance criteria\n{criteria}\n\n"
            "## How to verify\n"
            f"- The product is already running for you at http://localhost:{port}/ . Use it like a real user.\n"
            "- Use a headless browser (for example `chromium --headless=new --no-sandbox --screenshot=FILE "
            "--window-size=1032,1376 URL`, or Playwright if installed), and curl where that is enough.\n"
            f"- Save evidence in {proof_dir}/ : one PNG screenshot per behaviour you check (clear file names), and a "
            "`report.md` listing each acceptance criterion with PASS or FAIL and what you observed.\n"
            "- Do NOT modify, create or commit any file inside the repository. Only write to the proof folder.\n\n"
            "## Your verdict\n"
            "End your reply with exactly one block, nothing after it:\n"
            '<factory-action name="verify_verdict" verdict="pass">one-line summary</factory-action>\n'
            'or <factory-action name="verify_verdict" verdict="fail">\n- what failed and how you saw it\n</factory-action>'
        )

    async def _collect_verifier(self, feature: dict, ticket: dict, workspace: str, run: dict) -> None:
        fid = feature["id"]
        info = await self._info(run)
        self._store.update_agent_run(run["id"], usage=info.usage)
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            await self._watch(feature, ticket, run, info)
            return
        preview = self._store.active_preview(ticket["id"])
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            if preview:
                await self._stop_preview(feature, ticket, preview)
            self._stop(fid, ticket, f"The Verifier run ended with status {info.status.value}.")
            return
        reply = await self._engine.final_response(run["engine_run_id"]) or ""
        # The run is marked finished only after its verdict has been acted on, so a crash replays the verdict.
        await self._restore_if_touched(feature, ticket, workspace, run, "ticket.verify_started")
        log = await self._stop_preview(feature, ticket, preview) if preview else ""
        if log:
            self._write_proof(feature, ticket, "log", "preview.log", log)
        self._collect_proof(feature, ticket)
        _, actions = parse_reply(reply)
        found = [a for a in actions if a.name == "verify_verdict"]
        verdict = found[0].attrs.get("verdict") if found else None
        notes = found[0].body if found else ""
        if verdict not in ("pass", "fail") or (verdict == "fail" and not notes):
            if not self._seen(fid, ticket, "ticket.verify_unclear", run=run["engine_run_id"]):
                unclear = self._store.count_events(fid, "ticket.verify_unclear", ticket["id"]) + 1
                self._event("ticket.verify_unclear", "factory", feature, ticket, attempt=unclear,
                            reply=_tail(reply, 1000), run=run["engine_run_id"])
                if unclear >= 2:
                    self._stop(fid, ticket, "The Verifier did not give a clear verdict twice.")
            self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)
            return  # the next pass starts a fresh Preview and Verifier
        if not self._seen(fid, ticket, "ticket.verified", run=run["engine_run_id"]):
            self._event("ticket.verified", "verifier", feature, ticket, verdict=verdict, notes=notes[:3000],
                        run=run["engine_run_id"])
        if verdict == "fail":
            dev_run = self._store.ticket_runs(ticket["id"], "developer")[-1]
            await self._round_failed(feature, ticket, dev_run, "verify", notes, trigger=f"verify:{run['engine_run_id']}")
        else:
            head = await git.integrate(self._feature_repo(fid), workspace, f"ticket-{ticket['seq']}", _branch(fid))
            if not self._seen(fid, ticket, "ticket.integrated", head=head):
                self._event("ticket.integrated", "factory", feature, ticket, head=head)
            self._store.set_ticket_stage(ticket["id"], "completed")
            self._event("ticket.completed", "factory", feature, ticket, seq=ticket["seq"])
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)

    # --- stopping and retrying -----------------------------------------------------------
    def _stop(self, fid: int, ticket: dict | None, reason: str, attention: dict | None = None) -> None:
        self._store.add_event("ticket.failed", "factory", {"reason": reason}, feature_id=fid,
                              ticket_id=ticket["id"] if ticket else None)
        self._store.add_event("chat.error", "factory", {"text": (
            f"Ticket {ticket['seq']} stopped: {reason}" if ticket else f"Building stopped: {reason}")},
            feature_id=fid)
        self._store.set_attention(fid, attention or {
            "kind": "stopped", "ticket": ticket["seq"] if ticket else None, "message": reason,
            "options": ["retry", "abandon"]})
        self._store.set_step(fid, "building", "waiting_on_me")

    async def retry(self, feature_id: int, seq: int) -> None:
        """Owner decision: put a stopped ticket back to To do and resume building from a fresh clone."""
        ticket = next((t for t in self._store.list_tickets(feature_id) if t["seq"] == seq), None)
        if ticket is None or ticket["stage"] == "completed":
            raise ValueError("no such unfinished ticket")
        workspace = self._ticket_dir(feature_id, seq)
        if os.path.isdir(workspace):
            await asyncio.to_thread(shutil.rmtree, workspace)
        await self._release_previews(feature_id)
        self._store.clear_proofs(ticket["id"])
        for run in self._store.ticket_runs(ticket["id"]):
            if run["status"] == "running":
                self._store.set_run_status(run["id"], "abandoned")
        self._store.set_ticket_stage(ticket["id"], "todo")
        self._store.mark_tick(feature_id, self.clock().isoformat())
        self._store.set_attention(feature_id, None)
        self._store.set_step(feature_id, "building", "active")
        self._store.add_event("ticket.retry", "owner", {"seq": seq}, feature_id=feature_id, ticket_id=ticket["id"])

    # --- caps ----------------------------------------------------------------------------
    def _cap(self, feature_id: int, ticket_id: int | None, name: str, base: float) -> float:
        return base + self._store.cap_extra(feature_id, ticket_id, name)

    def _account_time(self, feature: dict, ticket: dict) -> dict:
        """Add the time since the last pass to the ticket's (and open run's) working time.

        Only passes where the feature is active reach here, and a long gap (paused, waiting for the
        Owner, server down) counts for at most `max_active_step_seconds`, so waiting never uses up a Cap."""
        now = self.clock()
        last = self._store.last_tick(feature["id"])
        gap = 0.0
        if last:
            gap = max(0.0, min((now - datetime.fromisoformat(last)).total_seconds(),
                               self._settings.max_active_step_seconds))
        run = self._store.open_run(ticket["id"]) if ticket["stage"] != "todo" else None
        if gap and ticket["stage"] != "todo":
            self._store.add_active_time(feature["id"], ticket["id"], run["id"] if run else None, gap, now.isoformat())
        else:
            self._store.mark_tick(feature["id"], now.isoformat())
        return self._store.get_ticket(ticket["id"])

    def _caps_hit(self, feature: dict, ticket: dict) -> dict | None:
        """The first Cap this ticket or feature has reached, or None."""
        s, fid, tid = self._settings, feature["id"], ticket["id"]
        ticket_use = self._store.usage_totals(fid, tid)
        qwen = {p.strip() for p in s.qwen_profiles.split(",")}
        checks = [
            ("ticket_cost_usd", tid, sum(u["cost"] for u in ticket_use.values()),
             s.ticket_cost_cap_usd, "US dollars on this ticket"),
            ("feature_cost_usd", None, sum(u["cost"] for u in self._store.usage_totals(fid).values()),
             s.feature_cost_cap_usd, "US dollars on this feature"),
            ("ticket_tokens_qwen", tid, sum(u["tokens"] for p, u in ticket_use.items() if p in qwen),
             s.ticket_token_cap_qwen, "Qwen4 tokens on this ticket"),
        ]
        run = self._store.open_run(tid)
        if run:
            checks.append(("run_minutes", tid, self._store.get_agent_run(run["id"])["active_seconds"] / 60,
                           s.run_time_cap_minutes, "minutes for one agent run"))
        checks.append(("ticket_minutes", tid, ticket["active_seconds"] / 60,
                       s.ticket_time_cap_minutes, "minutes on this ticket"))
        for name, scope, used, base, unit in checks:
            limit = self._cap(fid, scope, name, base)
            if used > limit:
                return {"cap": name, "scope": scope, "used": round(used, 2), "limit": limit, "unit": unit}
        return None

    async def _cap_stop(self, feature: dict, ticket: dict, hit: dict) -> None:
        run = self._store.open_run(ticket["id"])
        if run:
            try:
                await self._engine.interrupt(run["engine_run_id"])
            except EngineError:
                pass
        preview = self._store.active_preview(ticket["id"])
        if preview:
            try:
                await self._stop_preview(feature, ticket, preview)
            except EngineError:
                pass
        message = (f"Cap reached on ticket {ticket['seq']}: {hit['used']} of {hit['limit']} {hit['unit']}. "
                   "Raise the cap to continue, retry the ticket from scratch, or abandon the feature.")
        self._event("cap.hit", "factory", feature, ticket, **hit)
        self._stop(feature["id"], ticket, message, attention={
            "kind": "cap", "ticket": ticket["seq"], "message": message, "cap": hit["cap"],
            "scope": hit["scope"], "used": hit["used"], "limit": hit["limit"],
            "options": ["raise", "retry", "abandon"]})

    async def raise_cap(self, feature_id: int) -> None:
        """Owner decision: allow another full allowance of the Cap that was hit, and carry on."""
        feature = self._store.get_feature(feature_id)
        att = feature["attention"]
        if not att or att.get("kind") != "cap":
            raise ValueError("No cap is waiting for your decision.")
        ticket = next(t for t in self._store.list_tickets(feature_id) if t["seq"] == att["ticket"])
        base = att["limit"] - self._store.cap_extra(feature_id, att["scope"], att["cap"])
        self._store.add_cap_extra(feature_id, att["scope"], att["cap"], base)
        run = self._store.open_run(ticket["id"])
        if run:  # the agent was interrupted; carry on from where it stopped
            info = await self._engine.get_run(run["engine_run_id"])
            if info.status is RunStatus.PAUSED:
                await self._engine.resume(run["engine_run_id"])
        self._store.set_attention(feature_id, None)
        self._store.mark_tick(feature_id, self.clock().isoformat())  # time spent waiting for the Owner is not working time
        self._store.set_step(feature_id, "building", "active")
        self._event("cap.raised", "owner", feature, ticket, cap=att["cap"], extra=base, new_limit=att["limit"] + base)

    # --- pause, resume, cancel, abandon ------------------------------------------------------
    def _current_ticket(self, feature_id: int) -> dict | None:
        return next((t for t in self._store.list_tickets(feature_id) if t["stage"] != "completed"), None)

    async def pause(self, feature_id: int) -> None:
        feature = self._store.get_feature(feature_id)
        if feature["step"] != "building" or feature["status"] != "active":
            raise ValueError("Only a feature that is building can be paused.")
        ticket = self._current_ticket(feature_id)
        run = self._store.open_run(ticket["id"]) if ticket else None
        self._store.set_status(feature_id, "paused")
        if run:
            await self._engine.pause(run["engine_run_id"])
            self._store.set_pause(feature_id, "pausing")  # soft: settled once the agent goes quiet
        else:
            self._store.set_pause(feature_id, "paused")
        self._store.add_event("feature.pause_requested", "owner", {}, feature_id=feature_id)

    async def _settle_pause(self, feature: dict) -> None:
        fid = feature["id"]
        ticket = self._current_ticket(fid)
        run = self._store.open_run(ticket["id"]) if ticket else None
        if run is None:
            self._store.set_pause(fid, "paused")
            return
        count = len(await self._engine.events(run["engine_run_id"]))
        info = self._store.pause_info(fid)
        now = self.clock()
        if info["pause_seen_events"] != count:
            self._store.set_pause(fid, "pausing", count, now.isoformat())
        elif (now - datetime.fromisoformat(info["pause_seen_at"])).total_seconds() >= self._settings.pause_settle_seconds:
            self._store.set_pause(fid, "paused")
            self._store.add_event("feature.paused", "factory", {"events": count}, feature_id=fid)

    async def resume(self, feature_id: int) -> None:
        feature = self._store.get_feature(feature_id)
        if feature["status"] != "paused":
            raise ValueError("The feature is not paused.")
        ticket = self._current_ticket(feature_id)
        run = self._store.open_run(ticket["id"]) if ticket else None
        if run:
            info = await self._engine.get_run(run["engine_run_id"])
            if info.status is RunStatus.PAUSED:  # still held; a finished run is simply collected by the next pass
                await self._engine.resume(run["engine_run_id"])
        self._store.set_pause(feature_id, None)
        self._store.mark_tick(feature_id, self.clock().isoformat())  # the paused time is not working time
        self._store.set_status(feature_id, "active")
        self._store.add_event("feature.resumed", "owner", {}, feature_id=feature_id)

    async def cancel_ticket(self, feature_id: int, seq: int) -> None:
        feature = self._store.get_feature(feature_id)
        ticket = next((t for t in self._store.list_tickets(feature_id) if t["seq"] == seq), None)
        if (ticket is None or feature["step"] != "building" or ticket["stage"] in ("todo", "completed")
                or feature["status"] == "abandoned"):
            raise ValueError("That ticket is not running.")
        await self._halt(feature, ticket, "cancelled")
        self._event("ticket.cancelled", "owner", feature, ticket, seq=seq)
        self._stop(feature_id, ticket, "You cancelled this ticket.", attention={
            "kind": "cancelled", "ticket": seq, "message": f"You cancelled ticket {seq}. Retry it or abandon the feature.",
            "options": ["retry", "abandon"]})
        self._store.set_pause(feature_id, None)

    async def _halt(self, feature: dict, ticket: dict, run_status: str) -> None:
        """Stop the ticket's agent at once and shut down its Preview."""
        run = self._store.open_run(ticket["id"])
        if run:
            try:
                await self._engine.interrupt(run["engine_run_id"])
            except EngineError:
                pass
            self._store.set_run_status(run["id"], run_status)
        preview = self._store.active_preview(ticket["id"])
        if preview:
            try:
                await self._stop_preview(feature, ticket, preview)
            except EngineError:
                pass

    async def abandon(self, feature_id: int, reason: str) -> None:
        feature = self._store.get_feature(feature_id)
        if feature["status"] in ("abandoned", "completed"):
            raise ValueError("The feature is already finished.")
        ticket = self._current_ticket(feature_id)
        if ticket and feature["step"] == "building":
            await self._halt(feature, ticket, "abandoned")
        self._store.set_attention(feature_id, None)
        self._store.set_pause(feature_id, None)
        self._store.set_status(feature_id, "abandoned")
        self._store.add_event("feature.abandoned", "owner", {"reason": reason}, feature_id=feature_id)

    # --- recovery ------------------------------------------------------------------------
    async def _reap_orphans(self, port: int) -> None:
        """Stop sandbox processes started for a preview whose record never got their handle."""
        for handle in await self._engine.find_background(f"PORT={port} "):
            try:
                await self._engine.stop_background(handle)
            except EngineError:
                pass

    async def recover(self) -> None:
        """Run once when the factory starts. Everything else is repaired by the normal passes, which
        re-read durable state; this only tidies sandbox processes whose records are in doubt."""
        for fid_row in self._store.db.query("SELECT id FROM features WHERE step='building'"):
            fid = fid_row["id"]
            self._store.mark_tick(fid, self.clock().isoformat())  # time the factory was down is not working time
            for t in self._store.list_tickets(fid):
                preview = self._store.active_preview(t["id"])
                if not preview:
                    continue
                try:
                    if preview["status"] == "starting":
                        await self._reap_orphans(preview["port"])
                        self._store.update_preview(preview["id"], "stopped")
                        continue
                    probe = await self._engine.execute(
                        self._ticket_dir(fid, t["seq"]),
                        f"curl -s -o /dev/null -m 5 -w '%{{http_code}}' http://localhost:{preview['port']}/", 15)
                    if probe.output.strip()[-3:] in ("", "000"):  # the process died (for example a reboot)
                        await self._reap_orphans(preview["port"])
                        self._store.update_preview(preview["id"], "stopped")
                        self._store.add_event("preview.lost", "factory", {"port": preview["port"]},
                                              feature_id=fid, ticket_id=t["id"])
                except EngineError:
                    pass  # the engine is not up yet; the normal passes will deal with it
