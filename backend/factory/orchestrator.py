"""The Orchestrator conversation. Factory code decides everything; the agent only talks."""
import asyncio
import os
from importlib import resources

from .actions import Action, parse_reply
from .config import Settings
from .engine import Engine, EngineError, Profile, RunStatus
from .store import Store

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

    async def owner_message(self, feature_id: int, text: str, shown_text: str | None = None) -> int:
        """Record the Owner's message and hand it to the Orchestrator. Returns the event id."""
        if self._store.pending_turns(feature_id):
            raise OrchestratorBusy()
        run = self._store.find_agent_run(feature_id, "orchestrator")
        event_id = self._store.add_event(
            "chat.owner", "owner", {"text": shown_text or text}, feature_id=feature_id)
        try:
            if run is None:
                engine_id = await self._engine.start_run(
                    self._profile, self._workspace(feature_id), f"{self._preamble}\n{text}")
                run_id = self._store.create_agent_run(
                    feature_id, "orchestrator", self._profile.value, engine_id,
                    route_reason="orchestrator is always Claude Code unless configured otherwise")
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
            applied = [self._apply(turn["feature_id"], a) for a in actions]
            if not visible and any(applied):
                visible = "I have drafted the Spec. Please review it on the Spec screen."
            if visible:
                self._store.add_event("chat.orchestrator", "orchestrator", {"text": visible},
                                      feature_id=turn["feature_id"])
            self._store.finish_turn(turn["id"], "done")
            self._store.touch_feature(turn["feature_id"])

    def _apply(self, feature_id: int, action: Action) -> bool:
        """Validate a proposed action against the Feature's current step, then apply it."""
        feature = self._store.get_feature(feature_id)
        if action.name == "propose_spec" and feature["step"] == "interview" and action.body:
            title = action.attrs.get("title") or feature["title"]
            spec = self._store.add_spec(feature_id, title, action.body)
            self._store.set_step(feature_id, "spec_review", "waiting_on_me")
            self._store.add_event("spec.proposed", "orchestrator",
                                  {"version": spec["version"], "title": title}, feature_id=feature_id)
            return True
        self._store.add_event("action.rejected", "factory",
                              {"action": action.name, "step": feature["step"]}, feature_id=feature_id)
        return False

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
