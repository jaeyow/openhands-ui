from .base import (
    CommandResult,
    Engine,
    agent_replied,
    EngineBusy,
    EngineError,
    EngineEvent,
    EngineNotFound,
    Profile,
    RunInfo,
    RunStatus,
    Usage,
)
from .openhands import OpenHandsEngine

def create_engine(agent_server_url: str, claude_code_token: str = "") -> Engine:
    """Build the configured engine. The only place callers learn which engine is in use."""
    return OpenHandsEngine(agent_server_url, claude_code_token=claude_code_token)


__all__ = [
    "agent_replied",
    "EngineNotFound",
    "CommandResult",
    "create_engine",
    "Engine", "EngineBusy", "EngineError", "EngineEvent", "OpenHandsEngine",
    "Profile", "RunInfo", "RunStatus", "Usage",
]
