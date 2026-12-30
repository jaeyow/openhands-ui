"""Engine-neutral types and interface (ADR 0002).

Nothing outside this package may import OpenHands types; everything the factory knows about an
agent run is expressed with the types below.
"""
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class Profile(StrEnum):
    DEFAULT = "default"          # OpenHands default agent on Qwen4
    CLAUDE_CODE = "claude-code"
    OMP = "omp"                  # omp with Qwen4


class RunStatus(StrEnum):
    IDLE = "idle"                # created, nothing running
    RUNNING = "running"
    PAUSED = "paused"
    FINISHED = "finished"
    ERROR = "error"
    STUCK = "stuck"
    WAITING = "waiting"          # waiting for a confirmation or answer


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def total_tokens(self) -> int:
        """All tokens processed. Claude Code reports most of them as cache reads and writes."""
        return (
            self.prompt_tokens + self.completion_tokens
            + self.cache_read_tokens + self.cache_write_tokens
        )


@dataclass(frozen=True)
class RunInfo:
    run_id: str
    status: RunStatus
    usage: Usage = field(default_factory=Usage)


@dataclass(frozen=True)
class EngineEvent:
    event_id: str
    kind: str
    timestamp: str
    source: str
    summary: str
    raw: dict[str, Any] = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class CommandResult:
    exit_code: int          # -1 when the command timed out
    output: str             # stdout then stderr
    timed_out: bool = False


_AGENT_ACTIVITY = ("ActionEvent", "MessageEvent", "ACPToolCallEvent")


def agent_replied(events: list[EngineEvent]) -> bool:
    """Has the agent itself acted since the last message sent to it?

    Counting events is not enough: right after a message the server emits bookkeeping events (state updates
    from the environment) while it may still report the previous 'finished' state. Only an action, message or
    tool call by the agent, after the last user message, is evidence of an answer."""
    last_user = max((i for i, e in enumerate(events) if e.source == "user" and e.kind == "MessageEvent"),
                    default=-1)
    return any(e.source == "agent" and e.kind in _AGENT_ACTIVITY for e in events[last_user + 1:])


class EngineError(Exception):
    """The engine failed or could not be reached."""


class EngineNotFound(EngineError):
    """The engine has no such run. After a crash this means the run was never started."""


class EngineBusy(EngineError):
    """The engine refused because the run is still winding down; retry shortly."""


class Engine(Protocol):
    async def ping(self) -> bool: ...

    async def start_run(
        self, profile: Profile, workspace_dir: str, prompt: str, run_id: str | None = None
    ) -> str:
        """Start a run working on `prompt` in `workspace_dir`; return its run id.

        Pass `run_id` (a UUID the caller generated and stored first) so that a crash between
        starting the run and recording it cannot lead to a duplicate run."""

    async def get_run(self, run_id: str) -> RunInfo: ...

    async def final_response(self, run_id: str) -> str | None: ...

    async def events(self, run_id: str) -> list[EngineEvent]:
        """The complete event history, oldest first."""

    async def send_message(self, run_id: str, text: str, run: bool = True) -> None: ...

    async def pause(self, run_id: str) -> None:
        """Ask the run to pause. May be soft: poll get_run until it settles."""

    async def interrupt(self, run_id: str) -> None:
        """Stop the run immediately between steps."""

    async def execute(self, workspace_dir: str, command: str, timeout_seconds: int) -> CommandResult:
        """Run a shell command inside the sandbox, in `workspace_dir`. Never runs on the factory host."""

    async def start_background(self, workspace_dir: str, command: str) -> str:
        """Start a long-running process in the sandbox (a Preview). Returns a handle."""

    async def find_background(self, command_contains: str) -> list[str]:
        """Handles of sandbox processes whose command contains this text (to clean up after a crash)."""

    async def stop_background(self, handle: str) -> str:
        """Stop it and return everything it printed."""

    async def resume(self, run_id: str) -> None:
        """Continue a paused or interrupted run. Raises EngineBusy only if it still will not resume."""
