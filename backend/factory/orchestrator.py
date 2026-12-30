"""The Orchestrator conversation. Factory code decides everything; the agent only talks."""
import asyncio
import os
from importlib import resources

from .actions import Action, parse_reply
from .config import Settings
from .engine import Engine, EngineError, Profile, RunStatus
from .store import Store
from .tickets_plan import PlanError, parse_ticket_set

MAX_PLAN_ATTEMPTS = 3

CHAT_KINDS = ("chat.owner", "chat.orchestrator", "chat.error")


class OrchestratorBusy(Exception):
    """The Orchestrator is still answering the previous message."""


class Orchestrator:
    def __init__(self, store: Store, engine: Engine, settings: Settings):
        self._store, self._engine, self._settings = store, engine, settings
        self._profile = Profile(settings.orchestrator_profile)
        self._preamble = resources.files("factory.prompts").joinpath("orchestrator.md").read_text()

    def _workspace(self, feature_id: int) -> str:
        path = os.path.join(self._settings.workspaces_dir, f"feature-{feature_id}", "orchestrator")
        os.makedirs(path, exist_ok=True)
        return path

    async def owner_message(self, feature_id: int, text: str, shown_text: str | None = None,
                            actor: str = "owner") -> int:
        """Record the Owner's message and hand it to the Orchestrator. Returns the event id."""
        if self._store.pending_turns(feature_id):
            raise OrchestratorBusy()
        run = self._store.find_agent_run(feature_id, "orchestrator")
        event_id = self._store.add_event(
            "chat.owner" if actor == "owner" else "chat.relay", actor,
            {"text": shown_text or text}, feature_id=feature_id)
        try:
            if run is None:
                engine_id = await self._engine.start_run(
                    self._profile, self._workspace(feature_id), f"{self._preamble}\n{text}")
                run_id = self._store.create_agent_run(
                    feature_id, "orchestrator", self._profile.value, engine_id,
                    route_reason="orchestrator is always Claude Code unless configured otherwise",
                    model=(self._settings.claude_model_label if self._profile is Profile.CLAUDE_CODE
                           else self._settings.qwen_model_label))
            else:
                engine_id, run_id = run["engine_run_id"], run["id"]
                await self._engine.send_message(engine_id, text, run=True)
            baseline = len(await self._engine.events(engine_id))
        except EngineError as exc:
            self._store.add_event("chat.error", "factory", {"text": f"Orchestrator unavailable: {exc}"},
                                  feature_id=feature_id)
            raise
        self._store.create_turn(feature_id, run_id, event_id, baseline)
        self._store.touch_feature(feature_id)
        return event_id

    async def sync(self, feature_id: int | None = None) -> None:
        """Collect replies for turns whose agent run has finished."""
        for turn in self._store.pending_turns(feature_id):
            run = self._store.get_agent_run(turn["agent_run_id"])
            try:
                info = await self._engine.get_run(run["engine_run_id"])
                if info.status in (RunStatus.RUNNING, RunStatus.WAITING, RunStatus.PAUSED):
                    self._store.update_agent_run(run["id"], usage=info.usage)
                    continue
                if info.status in (RunStatus.ERROR, RunStatus.STUCK):
                    self._store.update_agent_run(run["id"], usage=info.usage, status=info.status.value, ended=True)
                    self._store.add_event("chat.error", "factory",
                                          {"text": f"The Orchestrator run ended with status {info.status.value}."},
                                          feature_id=turn["feature_id"])
                    self._store.finish_turn(turn["id"], "failed")
                    continue
                events = await self._engine.events(run["engine_run_id"])
                if len(events) <= turn["baseline_events"]:
                    continue  # status is stale: the agent has not started on this message yet
                reply = await self._engine.final_response(run["engine_run_id"]) or ""
            except EngineError:
                continue  # engine down for the moment; try again on the next sync
            self._store.update_agent_run(run["id"], usage=info.usage, status="finished")
            visible, actions = parse_reply(reply)
            followups: list[tuple[str, str]] = []
            notes: list[str] = []
            applied = [self._apply(turn["feature_id"], a, followups, notes) for a in actions]
            if not visible and any(applied):
                visible = {"propose_spec": "I have drafted the Spec. Please review it on the Spec screen.",
                           "propose_tickets": "I have drafted the Tickets. Please review them on the Tickets screen."
                           }[actions[0].name]
            if visible:
                self._store.add_event("chat.orchestrator", "orchestrator", {"text": visible},
                                      feature_id=turn["feature_id"])
            for note in notes:  # factory notes come after the agent's own message
                self._store.add_event("chat.error", "factory", {"text": note}, feature_id=turn["feature_id"])
            self._store.finish_turn(turn["id"], "done")
            self._store.touch_feature(turn["feature_id"])
            for text, shown in followups:  # after the turn is closed, so the relay is not refused
                try:
                    await self.relay(turn["feature_id"], text, shown)
                except (EngineError, OrchestratorBusy):
                    pass

    def _apply(self, feature_id: int, action: Action, followups: list[tuple[str, str]],
               notes: list[str]) -> bool:
        """Validate a proposed action against the Feature's current step, then apply it."""
        feature = self._store.get_feature(feature_id)
        if action.name == "propose_spec" and feature["step"] == "interview" and action.body:
            title = action.attrs.get("title") or feature["title"]
            spec = self._store.add_spec(feature_id, title, action.body)
            self._store.set_step(feature_id, "spec_review", "waiting_on_me")
            self._store.add_event("spec.proposed", "orchestrator",
                                  {"version": spec["version"], "title": title}, feature_id=feature_id)
            return True
        if action.name == "propose_tickets" and feature["step"] == "tickets_drafting":
            try:
                parse_ticket_set(action.body)
            except PlanError as exc:
                attempts = self._rejected_streak(feature_id) + 1
                self._store.add_event("tickets.rejected", "factory",
                                      {"errors": exc.errors, "attempt": attempts}, feature_id=feature_id)
                if attempts >= MAX_PLAN_ATTEMPTS:
                    notes.append("The Orchestrator could not produce a valid Ticket set after "
                                 f"{attempts} tries. Please tell it what to change.")
                    self._store.set_step(feature_id, "tickets_drafting", "waiting_on_me")
                else:
                    followups.append((
                        "The factory rejected your Ticket set:\n- " + "\n- ".join(exc.errors)
                        + "\nFix these and propose the whole set again.", ""))
                return False
            ts = self._store.add_ticket_set(feature_id, action.body)
            self._store.set_step(feature_id, "tickets_review", "waiting_on_me")
            self._store.add_event("tickets.proposed", "orchestrator", {"version": ts["version"]},
                                  feature_id=feature_id)
            return True
        self._store.add_event("action.rejected", "factory",
                              {"action": action.name, "step": feature["step"]}, feature_id=feature_id)
        return False

    def _rejected_streak(self, feature_id: int) -> int:
        streak = 0
        for e in reversed(self._store.list_events(feature_id)):
            if e["kind"] == "tickets.rejected":
                streak += 1
            elif e["kind"] in ("tickets.proposed", "tickets.sent_back", "spec.approved"):
                break
        return streak

    async def relay(self, feature_id: int, text: str, shown_text: str = "") -> None:
        """Pass a factory-written message to the Orchestrator. shown_text, if any, appears in the chat."""
        await self.owner_message(feature_id, text, shown_text=shown_text or None, actor="factory" if not shown_text else "owner")

    async def spec_approved(self, feature_id: int) -> None:
        await self.relay(
            feature_id,
            "The Owner approved the Spec. Now propose the Ticket set in the required format.",
            "Approved the Spec. Planning the tickets…",
        )

    async def tickets_sent_back(self, feature_id: int, reason: str) -> None:
        await self.relay(
            feature_id,
            f"The Owner sent the Ticket set back with this reason: {reason}\n"
            "Revise it and propose the whole set again in the required format.",
            f"Sent the Tickets back: {reason}",
        )

    async def spec_sent_back(self, feature_id: int, reason: str) -> None:
        """Tell the Orchestrator why the Owner sent the Spec back, so it can revise."""
        await self.owner_message(
            feature_id,
            f"The Owner sent the Spec back with this reason: {reason}\n"
            "Revise it (ask a question first if you need to) and propose it again.",
            shown_text=f"Sent the Spec back: {reason}",
        )

    async def run_forever(self, interval: float) -> None:
        while True:
            try:
                await self.sync()
            except Exception:  # keep the worker alive; the next pass retries
                pass
            await asyncio.sleep(interval)
