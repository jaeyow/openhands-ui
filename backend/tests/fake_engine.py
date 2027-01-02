"""Scripted stand-in for the agent engine, used by every test through the HTTP seam."""
import itertools

from factory.engine import CommandResult, EngineBusy, EngineNotFound, EngineError, EngineEvent, Profile, RunInfo, RunStatus, Usage


class Runs(dict):
    """The fake server's runs. "run-1" is a test-friendly alias for the Orchestrator's run, whose real
    id is a UUID chosen by the factory; the alias is not a separate run (it is not counted or listed)."""

    orchestrator_id: str | None = None

    def _resolve(self, key):
        return self.orchestrator_id if key == "run-1" and key not in dict.keys(self) else key

    def __getitem__(self, key):
        return super().__getitem__(self._resolve(key))

    def get(self, key, default=None):
        return super().get(self._resolve(key), default)

    def __contains__(self, key):
        return super().__contains__(self._resolve(key))


class FakeEngine:
    def __init__(self, reachable: bool = True):
        self.reachable = reachable
        self.runs: Runs = Runs()
        self._ids = itertools.count(1)
        self.calls: list[tuple] = []
        self.background: dict[str, dict] = {}
        self.commands: list[tuple[str, str]] = []  # (cwd, command) of everything executed
        self.command_script: list[tuple[str, CommandResult]] = []  # (substring, result), first match wins
        self.noise_after_message = 0  # bookkeeping events the real server emits right after a message
        self.stale_after_message = False  # status keeps saying finished right after a message

    # --- test scripting -------------------------------------------------------------------
    def finish(self, run_id: str, response: str, usage: Usage | None = None):
        r = self.runs[run_id]
        r["events"].append(EngineEvent(f"e{len(r['events']) + 1}", "MessageEvent", "t", "agent", f"agent: {response}"))
        r.update(status=RunStatus.FINISHED, response=response)
        if usage:
            r["usage"] = usage

    def fail(self, run_id: str, response: str | None = None):
        self.runs[run_id]["status"] = RunStatus.ERROR
        if response is not None:
            self.runs[run_id]["response"] = response

    def wind_down(self, run_id: str, polls: int):
        """After pause, resume raises EngineBusy for this many attempts (soft pause)."""
        self.runs[run_id]["busy_polls"] = polls

    # --- Engine ---------------------------------------------------------------------------
    async def ping(self) -> bool:
        return self.reachable

    async def start_run(self, profile: Profile, workspace_dir: str, prompt: str,
                        run_id: str | None = None) -> str:
        if not self.reachable:
            raise EngineError("agent server unreachable")
        run_id = run_id or f"run-{next(self._ids)}"
        if run_id in self.runs:
            return run_id  # starting the same run id twice is a no-op, like the real server
        self.calls.append(("start", profile, workspace_dir, prompt))
        if self.runs.orchestrator_id is None and prompt.startswith("You are the Orchestrator"):
            self.runs.orchestrator_id = run_id
        self.runs[run_id] = dict(
            status=RunStatus.RUNNING, response=None, usage=Usage(), busy_polls=0, workspace=workspace_dir, prompt=prompt, profile=profile,
            events=[EngineEvent("e1", "MessageEvent", "t0", "user", f"user: {prompt}")],
        )
        return run_id

    def _run(self, run_id: str) -> dict:
        if run_id not in self.runs:
            raise EngineNotFound(f"unknown run {run_id}")
        return self.runs[run_id]

    async def get_run(self, run_id: str) -> RunInfo:
        r = self._run(run_id)
        return RunInfo(run_id, r["status"], r["usage"])

    async def final_response(self, run_id: str) -> str | None:
        return self._run(run_id)["response"]

    async def events(self, run_id: str) -> list[EngineEvent]:
        return list(self._run(run_id)["events"])

    async def send_message(self, run_id: str, text: str, run: bool = True) -> None:
        r = self._run(run_id)
        r["events"].append(EngineEvent(f"e{len(r['events']) + 1}", "MessageEvent", "t", "user", f"user: {text}"))
        for _ in range(self.noise_after_message):
            r["events"].append(EngineEvent(f"n{len(r['events']) + 1}", "ConversationStateUpdateEvent", "t", "environment", "state"))
        if run and not self.stale_after_message:
            r["status"] = RunStatus.RUNNING

    async def pause(self, run_id: str) -> None:
        self.calls.append(("pause", run_id))
        self._run(run_id)["status"] = RunStatus.PAUSED

    async def interrupt(self, run_id: str) -> None:
        self.calls.append(("interrupt", run_id))
        r = self._run(run_id)
        r["status"] = RunStatus.PAUSED
        r["busy_polls"] = 0

    async def resume(self, run_id: str) -> None:
        r = self._run(run_id)
        if r["busy_polls"] > 0:
            r["busy_polls"] -= 1
            raise EngineBusy("Conversation already running. Wait for completion or pause first.")
        self.calls.append(("resume", run_id))
        r["status"] = RunStatus.RUNNING

    async def execute(self, workspace_dir: str, command: str, timeout_seconds: int) -> CommandResult:
        self.commands.append((workspace_dir, command))
        for needle, result in self.command_script:
            if needle in command:
                return result
        if "curl" in command:  # the Preview readiness probe
            return CommandResult(0, "200")
        return CommandResult(0, "ok")

    def script_command(self, needle: str, exit_code: int, output: str = "", timed_out: bool = False):
        self.command_script.append((needle, CommandResult(exit_code, output, timed_out)))

    async def start_background(self, workspace_dir: str, command: str) -> str:
        handle = f"bg-{len(self.background) + 1}"
        self.background[handle] = dict(cwd=workspace_dir, command=command, running=True, log="server listening\n")
        return handle

    async def stop_background(self, handle: str) -> str:
        self.calls.append(("stop_background", handle))
        self.background[handle]["running"] = False
        return self.background[handle]["log"]

    async def find_background(self, command_contains: str) -> list[str]:
        return [h for h, b in self.background.items() if b["running"] and command_contains in b["command"]]
