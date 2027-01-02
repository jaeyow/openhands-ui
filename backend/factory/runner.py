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
from .actions import final_action, parse_reply
from .config import Settings
from .engine import Engine, EngineError, EngineNotFound, Profile, RunInfo, RunStatus, agent_replied
from .github import GitHubError, PullRequests
from .product import Products
from .limits import context_exceeded, limit_reset
from .routing import prompt_tokens, route_ticket
from .store import Store

EXCERPT = 3000
_WAITING = object()  # `_tickets_to_advance`: a ticket could start, but every factory-wide slot is taken by other work
_BLOCKED = object()  # `_tickets_to_advance`: tickets are left, but every one of them is waiting on another


def _branch(feature_id: int) -> str:
    return f"factory/feature-{feature_id}"


def _tail(text: str, limit: int = EXCERPT) -> str:
    return text if len(text) <= limit else "...\n" + text[-limit:]


SPEC_FILE = "FEATURE_SPEC.md"  # a copy of the approved spec in a ticket workspace, never committed


class Runner:
    def __init__(self, store: Store, engine: Engine, settings: Settings, github: PullRequests | None = None,
                 github_for: Callable[[str], PullRequests | None] | None = None):
        """`github_for("owner/name")` gives the pull request client for one repository; a single `github` serves all."""
        self._store, self._engine, self._settings = store, engine, settings
        self._github_for = github_for or (lambda repo: github)
        self._products = Products(store.db)
        self._next_product = 0  # the Product served last when free ticket slots were shared out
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

    def _workdir(self, ticket: dict) -> str:
        """Where a ticket's code is: its own clone, or for the whole-feature check, the feature repository."""
        if ticket.get("system"):
            return self._feature_repo(ticket["feature_id"])
        return self._ticket_dir(ticket["feature_id"], ticket["seq"])

    # --- the Feature's Product (ADR 0007) -----------------------------------------------------
    def product_settings(self, fid: int) -> Settings:
        """The settings for one Feature: the factory's own, with the repository, branch, commands and pull request
        mode of the Feature's Product laid over them. A Feature with no Product keeps the factory's own values."""
        feature = self._store.get_feature(fid)
        product = self._products.get(feature["product_id"]) if feature and feature.get("product_id") else None
        if not product:
            return self._settings
        return self._settings.model_copy(update={
            "product_repo": product["repo"], "product_branch": product["branch"],
            "product_clone_url": product["clone_url"], "product_push_url": product["push_url"],
            "install_command": product["install_command"], "build_command": product["build_command"],
            "test_command": product["test_command"], "run_command": product["run_command"],
            "pull_requests": product["pull_requests"]})

    def github_for(self, fid: int) -> PullRequests | None:
        return self._github_for(self.product_settings(fid).product_repo)

    def _push_url(self, fid: int) -> str:
        return self.product_settings(fid).product_push_url or self._clone_url(fid)

    def _clone_url(self, fid: int) -> str:
        s = self.product_settings(fid)
        return s.product_clone_url or f"https://github.com/{s.product_repo}.git"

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
            building = self._store.features_building(self.clock().isoformat())
            starts = self._start_allowance(building)
            for feature in building:
                if feature["wait_until"]:  # the usage limit has reset: stop showing the waiting notice
                    self._store.set_wait(feature["id"], None, None)
                    self._store.mark_tick(feature["id"], self.clock().isoformat())
                try:
                    await self._step(feature, starts.get(feature["id"], 0))
                except (git.GitError, EngineError, OSError) as exc:
                    self._stop(feature["id"], None, f"{type(exc).__name__}: {exc}")
                    await self._release_previews(feature["id"])
            for feature in self._store.features_publishing():
                try:
                    await self._publish(feature)
                except (git.GitError, GitHubError, EngineError, OSError) as exc:
                    self._stop(feature["id"], None, f"Publishing failed: {type(exc).__name__}: {exc}", step="publishing",
                               attention={"kind": "publish_failed", "ticket": None, "message":
                                          f"Publishing the pull request failed: {exc}", "options": ["retry_publish", "abandon"]})

    def max_running_tickets(self) -> int:
        """The most tickets worked at the same time across the whole factory: the Owner's choice in the app, else config."""
        chosen = self._store.get_setting("max_running_tickets")
        return max(1, int(chosen) if chosen else self._settings.max_parallel_tickets)

    def _start_allowance(self, features: list[dict]) -> dict[int, int]:
        """How many new tickets each building Feature may start in this pass (ADR 0007). Tickets already under way
        count against the one factory-wide limit. Each free slot goes to the Product running the fewest tickets (ties
        take turns), so a big backlog in one Product cannot starve another, and a Product on its own may use them
        all. The whole-feature check never waits for a slot: it is one ticket, and it starts only after the rest."""
        ready: dict[int, dict[int, int]] = {}  # product id -> feature id -> tickets that could start now
        load: dict[int, int] = {}  # product id -> tickets under way now
        running = 0
        for feature in features:
            product = feature.get("product_id") or 0
            tickets = self._store.list_tickets(feature["id"], include_system=True)
            real = [t for t in tickets if not t.get("system")]
            under_way = sum(1 for t in tickets if t["stage"] not in ("todo", "completed"))
            running += under_way
            load[product] = load.get(product, 0) + under_way
            done = {t["seq"] for t in real if t["stage"] == "completed"}
            known = {t["seq"] for t in real}
            can_start = sum(1 for t in real if t["stage"] == "todo"
                            and all(b in done or b not in known for b in t["blocked_by"]))
            if can_start:
                ready.setdefault(product, {})[feature["id"]] = can_start
        free = self.max_running_tickets() - running
        allowance: dict[int, int] = {}
        turn = self._next_product
        while free > 0 and any(ready.values()):
            waiting = [p for p in sorted(ready) if ready[p]]
            fewest = min(load.get(p, 0) for p in waiting)
            tied = [p for p in waiting if load.get(p, 0) == fewest]
            product = ([p for p in tied if p > turn] + [p for p in tied if p <= turn])[0]
            queue = ready[product]
            fid = next(iter(queue))  # the Product's Features take turns too
            allowance[fid] = allowance.get(fid, 0) + 1
            queue[fid] -= 1
            if not queue[fid]:
                del queue[fid]
            else:
                queue[fid] = queue.pop(fid)
            load[product] = load.get(product, 0) + 1
            turn = product
            free -= 1
        self._next_product = turn
        return allowance

    async def _step(self, feature: dict, starts: int = 1) -> None:
        fid = feature["id"]
        tickets = self._store.list_tickets(fid, include_system=True)
        if not tickets:  # every ticket was deleted: say so instead of sitting silent
            message = "This feature has no tickets left. Add a ticket to carry on, or abandon the feature."
            self._stop(fid, None, message, attention={"kind": "blocked", "ticket": None, "message": message,
                                                      "options": ["abandon"]})
            return
        chosen = self._tickets_to_advance(tickets, starts)
        if chosen is _WAITING:  # nothing to do until another ticket, here or in another Product, finishes
            return
        if chosen is _BLOCKED:
            self._stop_blocked(fid, tickets)
            return
        if not chosen:
            if tickets[-1].get("system") == "feature_verify":  # the whole-feature check has passed
                self._store.set_step(fid, "publishing", "active")
                self._store.add_event("feature.built", "factory", {"tickets": len(tickets) - 1}, feature_id=fid)
            else:
                self._start_feature_check(feature)
            return
        gap = self._working_gap(feature)  # the same time passed for every ticket worked in this pass
        for current in chosen:
            current = self._account_time(feature, current, gap)
            hit = self._caps_hit(feature, current)
            if hit:
                await self._cap_stop(feature, current, hit)
                await self._hold_others(fid, current["id"])
                return
            await self._advance(feature, current)
            now = self._store.get_feature(fid)
            if now["step"] != "building" or now["status"] != "active":  # a ticket stopped the feature
                await self._hold_others(fid, current["id"])
                return

    async def _hold_others(self, feature_id: int, except_ticket_id: int) -> None:
        """The feature has stopped: halt the agents of the tickets running alongside, so nothing keeps spending
        money unsupervised. Once the feature is active again they are nudged back to work like any paused run."""
        for t in self._running_tickets(feature_id):
            run = self._store.open_run(t["id"]) if t["id"] != except_ticket_id else None
            if run:
                try:
                    await self._engine.interrupt(run["engine_run_id"])
                except EngineError:
                    pass

    async def _advance(self, feature: dict, current: dict) -> None:
        if current["stage"] == "todo":
            await self._start_developer(feature, current)
        elif current["stage"] == "in_progress":
            await self._check_developer(feature, current)
        elif current["stage"] == "reviewing":
            await self._check_reviewer(feature, current)
        elif current["stage"] == "verifying":
            await self._check_verifier(feature, current)

    def _tickets_to_advance(self, tickets: list[dict], starts: int = 1):
        """The tickets to work on in this pass: every ticket already under way, plus new To do tickets whose
        blockers are all completed, as many as `starts` allows (the factory-wide limit is applied in `_start_allowance`). Deleted tickets block nothing. The
        whole-feature check comes only after every real ticket. An empty list means everything is done;
        `_BLOCKED` means tickets are left but none of them can start; `_WAITING` that one could, but no slot is free."""
        real = [t for t in tickets if not t.get("system")]
        unfinished = [t for t in real if t["stage"] != "completed"]
        if not unfinished:
            check = next((t for t in tickets if t["stage"] != "completed"), None)
            return [check] if check else []
        under_way = [t for t in unfinished if t["stage"] != "todo"]
        done = {t["seq"] for t in real if t["stage"] == "completed"}
        known = {t["seq"] for t in real}
        starting = [t for t in unfinished if t["stage"] == "todo"
                    and all(b in done or b not in known for b in t["blocked_by"])][:max(starts, 0)]
        if under_way or starting:
            return under_way + starting
        ready = any(t["stage"] == "todo" and all(b in done or b not in known for b in t["blocked_by"]) for t in unfinished)
        return _WAITING if ready else _BLOCKED

    def _stop_blocked(self, fid: int, tickets: list[dict]) -> None:
        done = {t["seq"] for t in tickets if not t.get("system") and t["stage"] == "completed"}
        known = {t["seq"] for t in tickets if not t.get("system")}
        unmet = lambda t: [b for b in t["blocked_by"] if b in known and b not in done]
        waiting = [f"ticket {t['seq']} is waiting for ticket{'s' if len(unmet(t)) > 1 else ''} "
                   f"{', '.join(map(str, unmet(t)))}"
                   for t in tickets if not t.get("system") and t["stage"] == "todo" and unmet(t)]
        message = ("No ticket can start: " + "; ".join(waiting) + ". "
                   "Change a ticket's blockers, or delete a ticket, and the feature carries on; or abandon it.")
        self._stop(fid, None, message, attention={"kind": "blocked", "ticket": None, "message": message,
                                                  "options": ["abandon"]})

    def _unblock(self, feature_id: int) -> None:
        """The Owner changed tickets while the feature was stopped for lack of a ticket that can start: carry on."""
        feature = self._store.get_feature(feature_id)
        if (feature["attention"] or {}).get("kind") == "blocked":
            self._store.set_attention(feature_id, None)
            self._store.set_step(feature_id, "building", "active")
            self._store.mark_tick(feature_id, self.clock().isoformat())

    def _start_feature_check(self, feature: dict) -> None:
        """All tickets are done: add the final system ticket that verifies the whole feature against the Spec."""
        fid = feature["id"]
        spec = self._store.approved_spec(fid)
        stories = [ln.strip()[ln.strip().index(".") + 1:].strip() for ln in (spec["markdown"] if spec else "").splitlines()
                   if ln.strip()[:1].isdigit() and "." in ln.strip()[:4]][:30]
        criteria = stories or ["The finished feature works as the Spec describes."]
        ticket = self._store.create_system_ticket(
            fid, "feature_verify", "Whole-feature check",
            "Verify the finished feature as a whole against the approved Spec.", criteria)
        self._store.add_event("feature.check_started", "factory", {"seq": ticket["seq"]}, feature_id=fid,
                              ticket_id=ticket["id"])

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

    async def _usage_limit(self, feature: dict, ticket: dict, run: dict, info: RunInfo) -> bool:
        """If the run died because the agent provider's usage limit was reached, wait for the reset quietly.

        This is not a failure and needs no decision from the Owner. The run is marked rate-limited, the feature
        sleeps until the reset time, and then a fresh run takes over."""
        reply = await self._engine.final_response(run["engine_run_id"]) or ""
        until = limit_reset(reply, self.clock())
        if until is None:
            return False
        self._store.update_agent_run(run["id"], usage=info.usage, status="rate_limited", ended=True)
        note = f"{run['profile']} usage limit reached; carrying on automatically at {until.strftime('%H:%M')} UTC"
        self._store.set_wait(feature["id"], until.isoformat(), note)
        self._event("run.rate_limited", "factory", feature, ticket, run=run["engine_run_id"], role=run["role"],
                    until=until.isoformat(), message=reply[:300])
        return True

    async def _out_of_context(self, feature: dict, ticket: dict, run: dict, info: RunInfo) -> bool:
        """If the run died because the conversation outgrew the model's context window, let a fresh run carry on.

        Like a usage limit this is not a failure: the work already in the workspace is kept, and the next run starts
        with an empty context. It is tried a few times per ticket and role before the Owner is asked."""
        engine_id = run["engine_run_id"]
        text = await self._engine.final_response(engine_id) or ""
        if not context_exceeded(text):  # an error event often says it when the final response does not
            events = await self._engine.events(engine_id)
            text = " ".join(f"{e.summary} {e.raw}" for e in events[-8:] if "error" in e.kind.lower())
        if not context_exceeded(text):
            return False
        used = sum(1 for e in self._store.list_events(feature["id"], ("run.context_restarted",))
                   if e["ticket_id"] == ticket["id"] and e["data"].get("role") == run["role"])
        if used >= self._settings.max_context_restarts:
            return False
        self._store.update_agent_run(run["id"], usage=info.usage, status="context_exceeded", ended=True)
        self._event("run.context_restarted", "factory", feature, ticket, run=engine_id, role=run["role"],
                    message=text[:300])
        return True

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

    def _choose_route(self, ticket: dict, prompt: str = "") -> tuple[Profile, str]:
        """The Owner's override wins; otherwise the routing rules decide. Either way the reason is kept."""
        if ticket.get("route_override"):
            why = ticket.get("route_override_reason") or "no reason given"
            return Profile(ticket["route_override"]), f"Owner override: {why}"
        r = route_ticket(ticket, prompt_tokens(prompt), self._settings.small_model_prompt_budget_tokens)
        return r.profile, r.reason

    async def _start_developer(self, feature: dict, ticket: dict) -> None:
        fid, seq = feature["id"], ticket["seq"]
        prompt = self._developer_prompt(feature, ticket)
        profile, reason = self._choose_route(ticket, prompt)
        run_id = str(uuid.uuid4())  # chosen and stored, with the prompt, before the engine is called
        agent_run = self._store.create_agent_run(
            fid, "developer", profile.value, run_id, ticket_id=ticket["id"], route_reason=reason,
            model=self.model_label(profile), prompt=prompt,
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
                self._clone_url(fid), self._settings.github_token.get_secret_value(), repo,
                self.product_settings(fid).product_branch, _branch(fid))
        dest = self._ticket_dir(fid, seq)
        if not os.path.isdir(dest):
            await git.clone_for_ticket(repo, dest, _branch(fid), f"ticket-{seq}")
            ticket = next(t for t in self._store.list_tickets(fid) if t["seq"] == seq)
            self._store.set_ticket_base(ticket["id"], await git.run_git("rev-parse", "HEAD", cwd=dest))
        return dest

    def _developer_prompt(self, feature: dict, ticket: dict) -> str:
        spec = self._store.approved_spec(feature["id"])
        criteria = "\n".join(f"- {c}" for c in ticket["acceptance"])
        s = self.product_settings(feature["id"])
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
        if run["status"] == "rate_limited":  # the limit has reset (the feature was asleep until now)
            await self._restart_developer(feature, ticket, run, "a usage limit")
            return
        info = await self._info(run)
        self._store.update_agent_run(run["id"], usage=info.usage)
        if run["feedback_baseline"] is not None:
            await self._deliver_feedback(run)  # a crash may have lost the message: send it again if so
        if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED, RunStatus.IDLE):
            await self._watch(feature, ticket, run, info)
            return
        if info.status in (RunStatus.ERROR, RunStatus.STUCK):
            if await self._usage_limit(feature, ticket, run, info):
                return
            if await self._out_of_context(feature, ticket, run, info):
                overflows = sum(1 for r in self._store.ticket_runs(ticket["id"], "developer")
                                if r["profile"] == run["profile"] and r["status"] == "context_exceeded")
                if run["profile"] != self._settings.escalation_profile and overflows >= 2:
                    await self._escalate(feature, ticket, run, "context", overflows, trigger=f"context:{run['id']}",
                                         reason=f"escalated from {run['profile']} to {self._settings.escalation_profile}"
                                                f" after it ran out of context twice")
                    return
                await self._restart_developer(feature, ticket, run, "the agent ran out of context")
                return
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

    async def _restart_developer(self, feature: dict, ticket: dict, old: dict, cause: str) -> None:
        """A fresh Developer run in the same workspace, told to pick up from what is already there."""
        fid = feature["id"]
        if any(r["id"] > old["id"] for r in self._store.ticket_runs(ticket["id"], "developer")):
            return  # already restarted (replay after a crash)
        run_id = str(uuid.uuid4())
        pending = f"\n\nThe last thing you were asked to fix:\n{old['pending_feedback']}" if old["pending_feedback"] else ""
        prompt = (self._without_spec(feature, ticket, old) + "\n\n## You are continuing\n"
                  f"Your previous session was cut off by {cause}. Look at `git log` and `git status` to see what "
                  "is already done, then finish the task, make sure the build and tests pass, and commit." + pending)
        agent_run = self._store.create_agent_run(
            fid, "developer", old["profile"], run_id, ticket_id=ticket["id"], route_reason=old["route_reason"],
            model=old["model"], prompt=prompt, workspace=old["workspace"])
        self._event("run.restarted", "factory", feature, ticket, role="developer", after=cause,
                    run=run_id, agent_run=agent_run)
        await self._engine.start_run(Profile(old["profile"]), old["workspace"], prompt, run_id=run_id)

    @staticmethod
    def _write_plain(path: str, text: str, append: bool = False) -> None:
        """Write a file inside an agent-writable clone without following a symlink the agent may have planted."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.islink(path):
            os.unlink(path)
        flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_APPEND if append else os.O_TRUNC)
        with os.fdopen(os.open(path, flags, 0o644), "w") as f:
            f.write(text)

    def _without_spec(self, feature: dict, ticket: dict, old: dict) -> str:
        """The old prompt with the whole spec swapped for a pointer to a copy in the workspace: a run that already
        ran out of context must not start by reading it all again. The copy is kept out of git."""
        spec = self._store.approved_spec(feature["id"])
        if not spec or spec["markdown"] not in old["prompt"]:
            return old["prompt"]
        self._write_plain(os.path.join(old["workspace"], SPEC_FILE), spec["markdown"])  # the agent owns this folder
        exclude = os.path.join(old["workspace"], ".git", "info", "exclude")
        if SPEC_FILE not in (open(exclude).read() if os.path.isfile(exclude) and not os.path.islink(exclude) else ""):
            self._write_plain(exclude, f"\n{SPEC_FILE}\n", append=True)
        return old["prompt"].replace(
            spec["markdown"], f"The full approved spec is in the file `{SPEC_FILE}` in the current directory. "
                              "Read it only if you need it. Do not commit it.", 1)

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
        product = self.product_settings(feature["id"])
        for label, command in (("install", product.install_command), ("build", product.build_command),
                               ("test", product.test_command)):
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
                        trigger: str = "", reason: str = "") -> None:
        """Hand the ticket to the stronger agent, in the same workspace, with the full history."""
        fid = feature["id"]
        if any(r["id"] > old_run["id"] for r in self._store.ticket_runs(ticket["id"], "developer")):
            return  # already handed over (a replay after a crash); the new run is started by the normal checks
        profile = Profile(self._settings.escalation_profile)
        reason = reason or (f"escalated from {old_run['profile']} to {profile.value} after {rounds} failed rounds "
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
            if await self._usage_limit(feature, ticket, run, info):
                return  # the next pass after the reset starts a fresh Reviewer
            if await self._out_of_context(feature, ticket, run, info):
                return  # the next pass starts a fresh Reviewer
            self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
            self._stop(fid, ticket, f"The Reviewer run ended with status {info.status.value}.")
            return
        reply = await self._engine.final_response(run["engine_run_id"]) or ""
        # The run is marked finished only after its verdict has been acted on, so a crash replays the verdict.
        await self._restore_if_touched(feature, ticket, workspace, run)
        found = final_action(reply, "review_verdict")
        verdict = found.attrs.get("verdict") if found else None
        comments = found.body if found else ""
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
        workspace = self._workdir(ticket)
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

    async def _install(self, fid: int, workspace: str) -> None:
        cmd = self.product_settings(fid).install_command.strip()
        if not cmd:
            return
        result = await self._engine.execute(workspace, f"export FACTORY_GATE=1; {cmd}", self._settings.gate_command_timeout_seconds)
        if result.exit_code != 0:
            raise EngineError(f"installing the product's dependencies failed (`{cmd}`): {_tail(result.output, 800)}")

    async def _start_preview(self, feature: dict, ticket: dict, workspace: str) -> None:
        await self._install(feature["id"], workspace)  # a fresh clone (or the feature repository) may not have its dependencies yet
        port = self._free_port()
        preview_id = self._store.create_preview(ticket["id"], port)  # intent first
        handle = await self._engine.start_background(workspace, f"PORT={port} {self.product_settings(feature['id']).run_command}")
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
                                     f"The Preview (`{self.product_settings(feature['id']).run_command}` with PORT={port}) did not respond "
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
        for t in self._store.list_tickets(fid, include_system=True):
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
        if ticket.get("system"):
            spec = self._store.approved_spec(ticket["feature_id"])
            criteria_block = f"## The approved Spec\n{spec['markdown'] if spec else '(none)'}\n\n## Checklist (the Spec's user stories)\n{criteria}\n\n"
            intro = (f"You are the Verifier for the WHOLE feature, after all of its tickets were built one by one. "
                     "You did not write this code.\n\n")
            what = ""
        else:
            intro = f"You are the Verifier for ticket {ticket['seq']}: {ticket['title']}. You did not write this code.\n\n"
            what, criteria_block = f"## What the ticket asked for\n{ticket['body']}\n\n", f"## Acceptance criteria\n{criteria}\n\n"
        return (
            intro + what + criteria_block +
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
            if await self._usage_limit(feature, ticket, run, info):
                return  # the Preview stays up; a fresh Verifier starts after the reset
            if await self._out_of_context(feature, ticket, run, info):
                return  # the Preview stays up; the next pass starts a fresh Verifier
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
        found = final_action(reply, "verify_verdict")
        verdict = found.attrs.get("verdict") if found else None
        notes = found.body if found else ""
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
        if ticket.get("system"):
            if verdict == "fail":
                self._stop(fid, ticket, f"The whole-feature check failed: {notes[:600]}", attention={
                    "kind": "feature_check_failed", "ticket": ticket["seq"], "message":
                    f"The whole-feature check did not pass: {notes[:800]}", "options": ["replan", "retry", "abandon"]})
            else:
                self._store.set_ticket_stage(ticket["id"], "completed")
                self._event("ticket.completed", "factory", feature, ticket, seq=ticket["seq"])
        elif verdict == "fail":
            dev_run = self._store.ticket_runs(ticket["id"], "developer")[-1]
            await self._round_failed(feature, ticket, dev_run, "verify", notes, trigger=f"verify:{run['engine_run_id']}")
        else:
            try:
                head = await git.integrate(self._feature_repo(fid), workspace, f"ticket-{ticket['seq']}", _branch(fid))
            except git.MergeConflict as exc:  # only with parallel tickets: another ticket changed the same lines
                self._stop(fid, ticket, f"Ticket {ticket['seq']} conflicts with work already merged ({exc}). "
                                        "Retry it to build it again on top of that work, or abandon the feature.")
                return
            if not self._seen(fid, ticket, "ticket.integrated", head=head):
                self._event("ticket.integrated", "factory", feature, ticket, head=head)
            self._store.set_ticket_stage(ticket["id"], "completed")
            self._event("ticket.completed", "factory", feature, ticket, seq=ticket["seq"])
        self._store.update_agent_run(run["id"], usage=info.usage, status="finished", ended=True)

    # --- the Owner changes tickets that have not started -----------------------------------
    def _changeable_ticket(self, feature_id: int, seq: int) -> dict:
        """A real ticket still in To do on a feature that is being built. Raises LookupError or ValueError."""
        feature = self._store.get_feature(feature_id)
        ticket = next((t for t in self._store.list_tickets(feature_id) if t["seq"] == seq), None)
        if ticket is None:
            raise LookupError(f"No ticket {seq}.")
        if feature["step"] not in ("building", "imported") or feature["status"] == "abandoned":
            raise ValueError("Tickets can only be changed while a feature is being built.")
        if ticket["stage"] != "todo":
            raise ValueError(f"Ticket {seq} has already started, so it can no longer be changed.")
        return ticket

    async def add_ticket(self, feature_id: int, fields: dict) -> dict:
        """One more ticket, built after the planned ones. Not while the whole-feature check is under way: it would
        not cover the new ticket, and the check cannot be interrupted safely."""
        async with self._lock:
            feature = self._store.get_feature(feature_id)
            if feature["step"] not in ("building", "imported") or feature["status"] == "abandoned":
                raise ValueError("Tickets can be added while a feature is being built. For a finished "
                                 "feature, send the pull request back instead.")
            check = self._check_ticket(feature_id)
            if check is not None and check["stage"] != "completed":
                raise ValueError("The whole-feature check is under way, so it would not cover a new ticket. "
                                 "Wait for it to finish, then send the pull request back with the new work.")
            ticket = self._store.add_ticket(feature_id, **fields)
            self._unblock(feature_id)
            self._store.add_event("ticket.added", "owner", {"seq": ticket["seq"], "title": ticket["title"]},
                                  feature_id=feature_id, ticket_id=ticket["id"])
            return ticket

    async def edit_ticket(self, feature_id: int, seq: int, changes: dict) -> dict:
        async with self._lock:  # a pass may be starting this ticket right now
            ticket = self._changeable_ticket(feature_id, seq)
            updated = self._store.update_ticket(ticket["id"], changes)
            self._unblock(feature_id)
            self._store.add_event("ticket.edited", "owner", {"seq": seq, "fields": sorted(changes)},
                                  feature_id=feature_id, ticket_id=ticket["id"])
            return updated

    async def delete_ticket(self, feature_id: int, seq: int) -> None:
        async with self._lock:
            ticket = self._changeable_ticket(feature_id, seq)
            self._store.delete_ticket(ticket["id"])
            self._unblock(feature_id)
            self._store.add_event("ticket.deleted", "owner", {"seq": seq, "title": ticket["title"]},
                                  feature_id=feature_id, ticket_id=ticket["id"])

    async def reorder_tickets(self, feature_id: int, order: list[int]) -> None:
        """`order` is the new order of every To do ticket. Tickets that started or finished do not move."""
        async with self._lock:
            feature = self._store.get_feature(feature_id)
            if feature["step"] not in ("building", "imported") or feature["status"] == "abandoned":
                raise ValueError("Tickets can only be changed while a feature is being built.")
            todo = {t["seq"]: t for t in self._store.list_tickets(feature_id) if t["stage"] == "todo"}
            if sorted(order) != sorted(todo) or len(set(order)) != len(order) or not order:
                raise ValueError("List every ticket that has not started, once each: "
                                 f"{', '.join(map(str, sorted(todo))) or 'there are none'}.")
            self._store.reorder_tickets([todo[seq] for seq in order])
            self._unblock(feature_id)
            self._store.add_event("tickets.reordered", "owner", {"order": order}, feature_id=feature_id)

    # --- stopping and retrying -----------------------------------------------------------
    def _stop(self, fid: int, ticket: dict | None, reason: str, attention: dict | None = None,
              step: str = "building") -> None:
        self._store.add_event("ticket.failed", "factory", {"reason": reason}, feature_id=fid,
                              ticket_id=ticket["id"] if ticket else None)
        self._store.add_event("chat.error", "factory", {"text": (
            f"Ticket {ticket['seq']} stopped: {reason}" if ticket else f"Building stopped: {reason}")},
            feature_id=fid)
        self._store.set_attention(fid, attention or {
            "kind": "stopped", "ticket": ticket["seq"] if ticket else None, "message": reason,
            "options": ["retry", "abandon"]})
        self._store.set_step(fid, step, "waiting_on_me")

    async def retry(self, feature_id: int, seq: int) -> None:
        """Owner decision: put a stopped ticket back to To do and resume building from a fresh clone."""
        ticket = next((t for t in self._store.list_tickets(feature_id, include_system=True) if t["seq"] == seq), None)
        if ticket is None or ticket["stage"] == "completed":
            raise ValueError("no such unfinished ticket")
        workspace = self._ticket_dir(feature_id, seq)
        if not ticket.get("system") and os.path.isdir(workspace):  # never delete the feature repository
            await asyncio.to_thread(shutil.rmtree, workspace)
        own = self._store.active_preview(ticket["id"])  # other tickets may be verifying: leave their previews up
        if own:
            try:
                await self._stop_preview({"id": feature_id}, ticket, own)
            except EngineError:
                pass
        self._store.clear_proofs(ticket["id"])
        for run in self._store.ticket_runs(ticket["id"]):
            if run["status"] == "running":
                self._store.set_run_status(run["id"], "abandoned")
        self._store.set_ticket_stage(ticket["id"], "verifying" if ticket.get("system") else "todo")
        self._store.mark_tick(feature_id, self.clock().isoformat())
        self._store.set_attention(feature_id, None)
        self._store.set_step(feature_id, "building", "active")
        self._store.add_event("ticket.retry", "owner", {"seq": seq}, feature_id=feature_id, ticket_id=ticket["id"])

    # --- caps ----------------------------------------------------------------------------
    def _cap(self, feature_id: int, ticket_id: int | None, name: str, base: float) -> float:
        return base + self._store.cap_extra(feature_id, ticket_id, name)

    def _working_gap(self, feature: dict) -> float:
        """Seconds of working time since the last pass. A long gap (paused, waiting for the Owner, server down)
        counts for at most `max_active_step_seconds`, so waiting never uses up a Cap."""
        last = self._store.last_tick(feature["id"])
        if not last:
            return 0.0
        return max(0.0, min((self.clock() - datetime.fromisoformat(last)).total_seconds(),
                            self._settings.max_active_step_seconds))

    def _account_time(self, feature: dict, ticket: dict, gap: float | None = None) -> dict:
        """Add the time since the last pass to the ticket's (and open run's) working time.

        Only passes where the feature is active reach here, and a long gap (paused, waiting for the
        Owner, server down) counts for at most `max_active_step_seconds`, so waiting never uses up a Cap."""
        now = self.clock()
        if gap is None:
            gap = self._working_gap(feature)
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
        ticket = next(t for t in self._store.list_tickets(feature_id, include_system=True) if t["seq"] == att["ticket"])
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
    def _open_runs(self, feature_id: int) -> list[dict]:
        """The agent runs of every ticket under way (several with parallel tickets)."""
        runs = (self._store.open_run(t["id"]) for t in self._store.list_tickets(feature_id, include_system=True)
                if t["stage"] not in ("todo", "completed"))
        return [r for r in runs if r]

    def _running_tickets(self, feature_id: int) -> list[dict]:
        return [t for t in self._store.list_tickets(feature_id, include_system=True)
                if t["stage"] not in ("todo", "completed")]

    async def pause(self, feature_id: int) -> None:
        feature = self._store.get_feature(feature_id)
        if feature["step"] != "building" or feature["status"] != "active":
            raise ValueError("Only a feature that is building can be paused.")
        runs = self._open_runs(feature_id)
        self._store.set_status(feature_id, "paused")
        if runs:
            for run in runs:
                await self._engine.pause(run["engine_run_id"])
            self._store.set_pause(feature_id, "pausing")  # soft: settled once the agent goes quiet
        else:
            self._store.set_pause(feature_id, "paused")
        self._store.add_event("feature.pause_requested", "owner", {}, feature_id=feature_id)

    async def _settle_pause(self, feature: dict) -> None:
        fid = feature["id"]
        runs = self._open_runs(fid)
        if not runs:
            self._store.set_pause(fid, "paused")
            return
        count = sum([len(await self._engine.events(run["engine_run_id"])) for run in runs])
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
        for run in self._open_runs(feature_id):
            info = await self._engine.get_run(run["engine_run_id"])
            if info.status is RunStatus.PAUSED:  # still held; a finished run is simply collected by the next pass
                await self._engine.resume(run["engine_run_id"])
        self._store.set_pause(feature_id, None)
        self._store.mark_tick(feature_id, self.clock().isoformat())  # the paused time is not working time
        self._store.set_status(feature_id, "active")
        self._store.add_event("feature.resumed", "owner", {}, feature_id=feature_id)

    async def cancel_ticket(self, feature_id: int, seq: int) -> None:
        feature = self._store.get_feature(feature_id)
        ticket = next((t for t in self._store.list_tickets(feature_id, include_system=True) if t["seq"] == seq), None)
        if (ticket is None or feature["step"] != "building" or ticket["stage"] in ("todo", "completed")
                or feature["status"] == "abandoned"):
            raise ValueError("That ticket is not running.")
        await self._halt(feature, ticket, "cancelled")
        self._event("ticket.cancelled", "owner", feature, ticket, seq=seq)
        self._stop(feature_id, ticket, "You cancelled this ticket.", attention={
            "kind": "cancelled", "ticket": seq, "message": f"You cancelled ticket {seq}. Retry it or abandon the feature.",
            "options": ["retry", "abandon"]})
        await self._hold_others(feature_id, ticket["id"])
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
        if feature["step"] == "building":
            for ticket in self._running_tickets(feature_id):
                await self._halt(feature, ticket, "abandoned")
        await self._release_previews(feature_id)  # including the preview kept running during pull request review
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
        for fid_row in self._store.db.query("SELECT id FROM features WHERE step IN ('building','publishing','pr_review')"):
            fid = fid_row["id"]
            self._store.mark_tick(fid, self.clock().isoformat())  # time the factory was down is not working time
            for t in self._store.list_tickets(fid, include_system=True):
                preview = self._store.active_preview(t["id"])
                if not preview:
                    continue
                try:
                    if preview["status"] == "starting":
                        await self._reap_orphans(preview["port"])
                        self._store.update_preview(preview["id"], "stopped")
                        continue
                    probe = await self._engine.execute(
                        self._workdir(t),
                        f"curl -s -o /dev/null -m 5 -w '%{{http_code}}' http://localhost:{preview['port']}/", 15)
                    if probe.output.strip()[-3:] in ("", "000"):  # the process died (for example a reboot)
                        await self._reap_orphans(preview["port"])
                        self._store.update_preview(preview["id"], "stopped")
                        self._store.add_event("preview.lost", "factory", {"port": preview["port"]},
                                              feature_id=fid, ticket_id=t["id"])
                except EngineError:
                    pass  # the engine is not up yet; the normal passes will deal with it

    # --- publishing: push the branch, open (or update) the one draft pull request ----------------
    def _pr_text(self, feature: dict) -> tuple[str, str]:
        fid = feature["id"]
        spec = self._store.approved_spec(fid)
        lines = []
        for t in self._store.list_tickets(fid):
            lines.append(f"- #{t['seq']} {t['title']} ({t['route_profile'] or 'n/a'})")
        checks = [e for e in self._store.list_events(fid, ("ticket.verified",))
                  if (self._store.get_ticket(e["ticket_id"]) or {}).get("system")]
        verdict = checks[-1]["data"].get("notes", "") if checks else ""
        title = " ".join((spec["title"] if spec else feature["title"]).split())[:70]
        body = (
            f"{spec['markdown'] if spec else ''}\n\n---\n## Tickets\n" + "\n".join(lines)
            + f"\n\n## Whole-feature check\n{verdict or 'Passed.'}\n\n"
            "Opened as a draft by the software factory. Each ticket was built by a Developer agent, passed the build and "
            "tests, was reviewed and verified by separate agents. The factory never merges: review and merge on GitHub.")
        return title, body

    async def _publish(self, feature: dict) -> None:
        fid = feature["id"]
        product = self.product_settings(fid)
        local = product.pull_requests == "none"
        github = self.github_for(fid)
        if github is None and not local:
            raise GitHubError("GitHub is not configured")
        repo, branch = self._feature_repo(fid), _branch(fid)
        await git.push_branch(repo, self._push_url(fid), self._settings.github_token.get_secret_value(), branch)
        head = await git.run_git("rev-parse", "--short", "HEAD", cwd=repo)
        if not any(e["data"].get("head") == head for e in self._store.list_events(fid, ("feature.pushed",))):
            self._store.add_event("feature.pushed", "factory", {"branch": branch, "head": head}, feature_id=fid)
        if local:  # a local trial: the finished branch is the deliverable; there is no pull request to open
            if not self._seen_feature_event(fid, "pr.skipped", head=head):
                self._store.add_event("pr.skipped", "factory", {"branch": branch, "head": head,
                                                                "reason": "this Product does not open pull requests"}, feature_id=fid)
            await self.ensure_review_preview(feature)
            self._store.set_attention(fid, None)
            self._store.set_step(fid, "pr_review", "waiting_on_me")
            return
        title, body = self._pr_text(feature)
        pr = self._store.get_pr(fid)
        if pr is None:
            found = await github.find_open(branch)  # a crash after creating it must not create a second one
            if found is None:
                found = await github.create_draft(branch, product.product_branch, title, body)
            self._store.save_pr(fid, found["number"], found["node_id"], found["html_url"], branch,
                                product.product_branch)
            self._store.add_event("pr.opened", "factory", {"number": found["number"], "url": found["html_url"]},
                                  feature_id=fid)
        else:
            await github.update(pr["number"], title, body)
            self._store.add_event("pr.updated", "factory", {"number": pr["number"], "head": head}, feature_id=fid)
        await self.ensure_review_preview(feature)
        self._store.set_attention(fid, None)
        self._store.set_step(fid, "pr_review", "waiting_on_me")

    def _seen_feature_event(self, fid: int, kind: str, **match) -> bool:
        return any(all(e["data"].get(k) == v for k, v in match.items()) for e in self._store.list_events(fid, (kind,)))

    def _check_ticket(self, fid: int) -> dict | None:
        """The latest whole-feature check ticket."""
        checks = [t for t in self._store.list_tickets(fid, include_system=True) if t.get("system")]
        return checks[-1] if checks else None

    async def ensure_review_preview(self, feature: dict) -> dict | None:
        """Keep the finished feature running on the server so the Owner can try it while reviewing."""
        ticket = self._check_ticket(feature["id"])
        if ticket is None or self._store.active_preview(ticket["id"]):
            return None
        await self._start_preview(feature, ticket, self._workdir(ticket))
        return self._store.active_preview(ticket["id"])

    async def _stop_review_preview(self, feature_id: int) -> None:
        ticket = self._check_ticket(feature_id)
        preview = self._store.active_preview(ticket["id"]) if ticket else None
        if preview:
            await self._stop_preview({"id": feature_id}, ticket, preview)

    # --- the Owner's pull request decisions --------------------------------------------------------
    async def approve_pr(self, feature_id: int) -> None:
        feature = self._store.get_feature(feature_id)
        pr = self._store.get_pr(feature_id)
        local = self.product_settings(feature_id).pull_requests == "none"
        if feature["step"] != "pr_review" or (pr is None and not local):
            raise ValueError("There is no pull request waiting for your decision.")
        if pr is not None and pr["status"] != "ready":  # replay-safe: marking ready twice is skipped
            await self.github_for(feature_id).mark_ready(pr["number"], pr["node_id"])
            self._store.set_pr_status(feature_id, "ready")
        await self._stop_review_preview(feature_id)
        self._store.add_approval(feature_id, "pull_request", "approved")
        self._store.add_event("pr.approved", "owner", {"number": pr["number"] if pr else None}, feature_id=feature_id)
        self._store.set_step(feature_id, "pr_approved", "completed")

    async def send_back_pr(self, feature_id: int, reason: str, relay) -> None:
        feature = self._store.get_feature(feature_id)
        if feature["step"] != "pr_review":
            raise ValueError("There is no pull request waiting for your decision.")
        await self._stop_review_preview(feature_id)
        self._store.add_approval(feature_id, "pull_request", "sent_back", reason)
        self._store.add_event("pr.sent_back", "owner", {"reason": reason}, feature_id=feature_id)
        self._store.set_step(feature_id, "tickets_drafting", "active")
        await relay(feature_id, reason)

    async def add_feedback_ticket(self, feature_id: int, fields: dict, source: str) -> dict:
        """A failing CI check or a reviewer's comment becomes one more ticket and the feature goes back to building.

        No other rule changes: the new ticket is the last one, so `_tickets_to_advance` runs it, and because the last ticket is
        then not the old whole-feature check, `_step` starts a fresh whole-feature check after it (the old one stays
        in the record). The same branch is pushed and the same pull request refreshed by `_publish`."""
        async with self._lock:
            feature = self._store.get_feature(feature_id)
            if feature["step"] != "pr_review" or feature["status"] == "abandoned":
                raise ValueError("There is no pull request waiting for your decision.")
            await self._stop_review_preview(feature_id)
            ticket = self._store.add_ticket(feature_id, **fields)
            self._store.add_event("ticket.added", "owner", {"seq": ticket["seq"], "title": ticket["title"],
                                                            "from": source}, feature_id=feature_id, ticket_id=ticket["id"])
            self._store.set_step(feature_id, "building", "active")
            self._store.mark_tick(feature_id, self.clock().isoformat())
            return ticket

    async def retry_publish(self, feature_id: int) -> None:
        feature = self._store.get_feature(feature_id)
        att = feature["attention"]
        if feature["step"] != "publishing" or not att or att.get("kind") != "publish_failed":
            raise ValueError("Publishing has not failed.")
        self._store.set_attention(feature_id, None)
        self._store.set_step(feature_id, "publishing", "active")
        self._store.add_event("pr.retry_publish", "owner", {}, feature_id=feature_id)

    async def replan(self, feature_id: int, relay) -> None:
        """The whole-feature check failed: have the Orchestrator plan extra tickets that fix what it found."""
        feature = self._store.get_feature(feature_id)
        att = feature["attention"]
        if not att or att.get("kind") != "feature_check_failed":
            raise ValueError("The whole-feature check has not failed.")
        await self._release_previews(feature_id)
        self._store.set_attention(feature_id, None)
        self._store.set_step(feature_id, "tickets_drafting", "active")
        self._store.add_event("feature.replan", "owner", {}, feature_id=feature_id)
        await relay(feature_id, att["message"])

    async def start_imported(self, feature_id: int) -> None:
        """The Owner starts building an imported feature: from now on the worker takes its tickets in order."""
        feature = self._store.get_feature(feature_id)
        if feature["step"] != "imported":
            raise ValueError("This feature was not imported, or it has already been started.")
        if not self._store.list_tickets(feature_id):
            raise ValueError("There are no tickets to build.")
        self._store.set_step(feature_id, "building", "active")
        self._store.mark_tick(feature_id, self.clock().isoformat())
        self._store.add_event("import.started", "owner", {}, feature_id=feature_id)
