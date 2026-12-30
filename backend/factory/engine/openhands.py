"""OpenHands agent server adapter over plain REST (verified against server 1.73.1)."""
import asyncio
from typing import Any

import httpx

from .base import (
    CommandResult, EngineBusy, EngineError, EngineEvent, EngineNotFound, Profile, RunInfo, RunStatus, Usage,
)

_STATUS = {
    "idle": RunStatus.IDLE,
    "running": RunStatus.RUNNING,
    "paused": RunStatus.PAUSED,
    "finished": RunStatus.FINISHED,
    "error": RunStatus.ERROR,
    "stuck": RunStatus.STUCK,
    "waiting_for_confirmation": RunStatus.WAITING,
}

# Names of the agent profiles configured on the agent server, per factory profile.
DEFAULT_PROFILE_NAMES = {
    Profile.DEFAULT: "default",
    Profile.CLAUDE_CODE: "Claude-code",
    Profile.OMP: "Oh-My-Pi",
}


def _summarise(event: dict[str, Any]) -> str:
    kind = event.get("kind", "")
    if kind == "MessageEvent":
        msg = event.get("llm_message") or {}
        text = " ".join(
            c.get("text", "") for c in msg.get("content", []) if isinstance(c, dict)
        ).strip()
        return f"{msg.get('role', event.get('source', ''))}: {text}"[:500]
    if kind == "ACPToolCallEvent":
        return str(event.get("title") or event.get("tool_call_id") or "tool call")[:500]
    if kind == "ActionEvent":
        return str(event.get("summary") or event.get("tool_name") or "action")[:500]
    if kind == "ObservationEvent":
        return str(event.get("tool_name") or "observation")[:500]
    return kind


def _usage(stats: dict[str, Any]) -> Usage:
    """Sum every metrics bucket (the default agent also has a condenser bucket)."""
    p = c = cr = cw = 0
    cost = 0.0
    for bucket in (stats.get("usage_to_metrics") or {}).values():
        u = bucket.get("accumulated_token_usage") or {}
        p += u.get("prompt_tokens", 0)
        c += u.get("completion_tokens", 0)
        cr += u.get("cache_read_tokens", 0)
        cw += u.get("cache_write_tokens", 0)
        cost += bucket.get("accumulated_cost", 0.0) or 0.0
    return Usage(p, c, cr, cw, cost)


class OpenHandsEngine:
    def __init__(
        self,
        base_url: str,
        *,
        profile_names: dict[Profile, str] | None = None,
        claude_code_token: str = "",
        client: httpx.AsyncClient | None = None,
    ):
        self._base = base_url.rstrip("/")
        self._names = profile_names or DEFAULT_PROFILE_NAMES
        self._claude_token = claude_code_token
        self._client = client or httpx.AsyncClient(timeout=30)
        self._profile_ids: dict[str, str] | None = None

    async def _req(self, method: str, path: str, **kw) -> Any:
        try:
            r = await self._client.request(method, f"{self._base}{path}", **kw)
        except httpx.HTTPError as exc:
            raise EngineError(f"agent server unreachable: {exc}") from exc
        if r.status_code == 404:
            raise EngineNotFound(f"{method} {path} -> 404")
        if r.status_code == 409:
            raise EngineBusy(r.text[:300])
        if r.status_code >= 400:
            raise EngineError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None

    async def ping(self) -> bool:
        try:
            r = await self._client.get(f"{self._base}/alive", timeout=3)
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def _profile_id(self, profile: Profile) -> str:
        if self._profile_ids is None:
            data = await self._req("GET", "/api/agent-profiles")
            self._profile_ids = {p["name"]: p["id"] for p in data["profiles"]}
        name = self._names[profile]
        if name not in self._profile_ids:
            raise EngineError(f"agent profile {name!r} is not configured on the agent server")
        return self._profile_ids[name]

    async def start_run(self, profile: Profile, workspace_dir: str, prompt: str,
                        run_id: str | None = None) -> str:
        body: dict[str, Any] = {
            "workspace": {"working_dir": workspace_dir},
            "agent_profile_id": await self._profile_id(profile),
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": prompt}],
                "run": True,
            },
        }
        if run_id:
            body["conversation_id"] = run_id
        if profile is Profile.CLAUDE_CODE:
            if not self._claude_token:
                raise EngineError("no Claude Code token configured (FACTORY_CLAUDE_CODE_OAUTH_TOKEN)")
            # The agent server does not hand its saved token to Claude Code; pass it explicitly.
            body["secrets"] = {
                "CLAUDE_CODE_OAUTH_TOKEN": {"kind": "StaticSecret", "value": self._claude_token}
            }
        return (await self._req("POST", "/api/conversations", json=body))["id"]

    async def get_run(self, run_id: str) -> RunInfo:
        d = await self._req("GET", f"/api/conversations/{run_id}")
        status = _STATUS.get(d["execution_status"], RunStatus.ERROR)
        return RunInfo(run_id, status, _usage(d.get("stats") or {}))

    async def final_response(self, run_id: str) -> str | None:
        d = await self._req("GET", f"/api/conversations/{run_id}/agent_final_response")
        return (d or {}).get("response")

    async def events(self, run_id: str) -> list[EngineEvent]:
        out: list[EngineEvent] = []
        page: str | None = None
        while True:
            params: dict[str, Any] = {"limit": 100}
            if page:
                params["page_id"] = page
            d = await self._req("GET", f"/api/conversations/{run_id}/events/search", params=params)
            for e in d["items"]:
                out.append(EngineEvent(
                    e["id"], e["kind"], e.get("timestamp", ""), e.get("source", ""),
                    _summarise(e), e,
                ))
            page = d.get("next_page_id")
            if not page:
                return out

    async def send_message(self, run_id: str, text: str, run: bool = True) -> None:
        await self._req("POST", f"/api/conversations/{run_id}/events", json={
            "role": "user", "content": [{"type": "text", "text": text}], "run": run,
        })

    async def pause(self, run_id: str) -> None:
        await self._req("POST", f"/api/conversations/{run_id}/pause")

    async def interrupt(self, run_id: str) -> None:
        await self._req("POST", f"/api/conversations/{run_id}/interrupt")

    async def resume(self, run_id: str) -> None:
        """Continue the run. After a soft pause the server keeps answering 409 ("already
        running") forever (probed on omp), so on a conflict interrupt once, then retry."""
        try:
            await self._req("POST", f"/api/conversations/{run_id}/run")
        except EngineBusy:
            await self.interrupt(run_id)
            await self._req("POST", f"/api/conversations/{run_id}/run")

    async def execute(self, workspace_dir: str, command: str, timeout_seconds: int) -> CommandResult:
        d = await self._req("POST", "/api/bash/execute_bash_command",
                            json={"command": command, "cwd": workspace_dir, "timeout": timeout_seconds},
                            timeout=timeout_seconds + 30)
        code = d.get("exit_code")
        output = (d.get("stdout") or "") + (d.get("stderr") or "")
        # The server reports a timed-out command as exit code -1 with no output.
        return CommandResult(-1 if code is None else code, output, timed_out=code in (None, -1))

    async def start_background(self, workspace_dir: str, command: str) -> str:
        d = await self._req("POST", "/api/bash/start_bash_command",
                            json={"command": command, "cwd": workspace_dir, "timeout": 24 * 3600})
        return d["id"]

    async def stop_background(self, handle: str) -> str:
        """The agent server reports a process's output once it has stopped."""
        await self._req("POST", f"/api/bash/bash_commands/{handle}/stop")
        out = ""
        for _ in range(10):
            d = await self._req("GET", "/api/bash/bash_events/search",
                                params={"command_id__eq": handle, "limit": 100})
            out = "".join((e.get("stdout") or "") + (e.get("stderr") or "") for e in d["items"])
            if d["items"]:
                break
            await asyncio.sleep(0.3)
        return out

    async def find_background(self, command_contains: str) -> list[str]:
        found, page = [], None
        while True:
            params: dict[str, Any] = {"kind__eq": "BashCommand", "limit": 100}
            if page:
                params["page_id"] = page
            d = await self._req("GET", "/api/bash/bash_events/search", params=params)
            found += [e["id"] for e in d["items"] if command_contains in e.get("command", "")]
            page = d.get("next_page_id")
            if not page:
                return found
