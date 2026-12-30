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

from . import git
from .actions import parse_reply
from .config import Settings
from .engine import Engine, EngineError, Profile, RunStatus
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
                    await self._release_previews(feature["id"])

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
        elif current["stage"] == "verifying":
            await self._check_verifier(feature, current)

    def _event(self, kind: str, actor: str, feature: dict, ticket: dict, **data) -> None:
        self._store.add_event(kind, actor, data, feature_id=feature["id"], ticket_id=ticket["id"])

    # --- Developer -----------------------------------------------------------------------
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
    async def _round_failed(self, feature: dict, ticket: dict, dev_run: dict, source: str, detail: str) -> None:
        fid = feature["id"]
        in_run = 1 + sum(1 for e in self._store.list_events(fid, ("ticket.round_failed",))
                         if e["ticket_id"] == ticket["id"] and e["data"].get("run") == dev_run["engine_run_id"])
        self._event("ticket.round_failed", "factory", feature, ticket, source=source, round=in_run,
                    run=dev_run["engine_run_id"], profile=dev_run["profile"], detail=_tail(detail))
        escalated = dev_run["profile"] == self._settings.escalation_profile
        cap = self._settings.max_failed_rounds_escalated if escalated else self._settings.max_failed_rounds_primary
        if in_run >= cap:
            if not escalated:
                await self._escalate(feature, ticket, dev_run, source, in_run)
            else:
                self._stop(fid, ticket, f"{in_run} failed rounds on {dev_run['profile']} (last: {source}). "
                                        "It needs your decision.")
            return
        advice = {"gate": "The factory ran the checks and they failed.",
                  "review": "The Reviewer asked for changes.",
                  "verify": "The Verifier tried the running product and it did not meet the acceptance criteria.",
                  "preview": "The factory could not start the product to verify it."}[source]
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

    async def _escalate(self, feature: dict, ticket: dict, old_run: dict, source: str, rounds: int) -> None:
        """Hand the ticket to the stronger agent, in the same workspace, with the full history."""
        fid = feature["id"]
        profile = Profile(self._settings.escalation_profile)
        reason = (f"escalated from {old_run['profile']} to {profile.value} after {rounds} failed rounds "
                  f"(last failure: {source})")
        try:
            await self._engine.interrupt(old_run["engine_run_id"])
        except EngineError:
            pass
        self._store.set_run_status(old_run["id"], "escalated")
        run_id = str(uuid.uuid4())
        agent_run = self._store.create_agent_run(
            fid, "developer", profile.value, run_id, ticket_id=ticket["id"], route_reason=reason)
        self._store.set_ticket_route(ticket["id"], profile.value, reason)
        if ticket["stage"] != "in_progress":
            self._store.set_ticket_stage(ticket["id"], "in_progress")
        self._event("ticket.escalated", "factory", feature, ticket, from_profile=old_run["profile"],
                    to_profile=profile.value, rounds=rounds, reason=reason, run_id=run_id)
        prompt = (self._developer_prompt(feature, ticket)
                  + "\n\n## You are taking over\n"
                  "Another agent already worked on this ticket and could not get it accepted. Their work is committed "
                  "in this repository (see `git log`). Here is the full history of what went wrong:\n"
                  + self._history(feature, ticket)
                  + "\n\nFix the remaining problems, make sure the build and tests pass, and commit.")
        await self._engine.start_run(profile, self._ticket_dir(fid, ticket["seq"]), prompt, run_id=run_id)
        self._event("ticket.developer_running", "factory", feature, ticket, agent_run=agent_run,
                    workspace=self._ticket_dir(fid, ticket["seq"]))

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
        self._store.set_ticket_stage(ticket["id"], "verifying")
        self._event("ticket.stage", "factory", feature, ticket, stage="verifying")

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
        elif preview["status"] == "starting":  # crashed between intent and start: begin again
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
        finally:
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
        self._store.create_agent_run(fid, "verifier", profile.value, run_id, ticket_id=ticket["id"],
                                     route_reason="verification always uses the strongest profile")
        self._event("ticket.verify_started", "factory", feature, ticket, run_id=run_id, head=head,
                    url=self._public_url(preview["port"]))
        await self._engine.start_run(profile, workspace, self._verifier_prompt(ticket, preview["port"], proof_dir),
                                     run_id=run_id)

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
        info = await self._engine.get_run(run["engine_run_id"])
        self._store.update_agent_run(run["id"], usage=info.usage)
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            return
        preview = self._store.active_preview(ticket["id"])
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            if preview:
                await self._stop_preview(feature, ticket, preview)
            self._stop(fid, ticket, f"The Verifier run ended with status {info.status.value}.")
            return
        reply = await self._engine.final_response(run["engine_run_id"]) or ""
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)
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
            unclear = self._store.count_events(fid, "ticket.verify_unclear", ticket["id"]) + 1
            self._event("ticket.verify_unclear", "factory", feature, ticket, attempt=unclear, reply=_tail(reply, 1000))
            if unclear >= 2:
                self._stop(fid, ticket, "The Verifier did not give a clear verdict twice.")
            return  # the next pass starts a fresh Preview and Verifier
        self._event("ticket.verified", "verifier", feature, ticket, verdict=verdict, notes=notes[:3000])
        if verdict == "fail":
            dev_run = self._store.ticket_runs(ticket["id"], "developer")[-1]
            await self._round_failed(feature, ticket, dev_run, "verify", notes)
            return
        head = await git.integrate(self._feature_repo(fid), workspace, f"ticket-{ticket['seq']}", _branch(fid))
        self._event("ticket.integrated", "factory", feature, ticket, head=head)
        self._store.set_ticket_stage(ticket["id"], "completed")
        self._event("ticket.completed", "factory", feature, ticket, seq=ticket["seq"])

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
        await self._release_previews(feature_id)
        self._store.clear_proofs(ticket["id"])
        for run in self._store.ticket_runs(ticket["id"]):
            if run["status"] == "running":
                self._store.set_run_status(run["id"], "abandoned")
        self._store.set_ticket_stage(ticket["id"], "todo")
        self._store.set_step(feature_id, "building", "active")
        self._store.add_event("ticket.retry", "owner", {"seq": seq}, feature_id=feature_id, ticket_id=ticket["id"])
