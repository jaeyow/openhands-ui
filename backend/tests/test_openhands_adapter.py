"""Contract tests: the OpenHands adapter against a stand-in for the agent server's REST API."""
import json

import httpx
import pytest

from factory.engine import EngineBusy, EngineError, OpenHandsEngine, Profile, RunStatus

PROFILES = {"profiles": [
    {"id": "id-default", "name": "default"},
    {"id": "id-claude", "name": "Claude-code"},
    {"id": "id-omp", "name": "Oh-My-Pi"},
]}


class FakeAgentServer:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.status = "running"
        self.stats = {"usage_to_metrics": {}}
        self.resume_conflicts = 0
        self.pages = [[], None]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, method = request.url.path, request.method
        if path == "/alive":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/api/agent-profiles":
            return httpx.Response(200, json=PROFILES)
        if path == "/api/conversations" and method == "POST":
            return httpx.Response(200, json={"id": "conv-1", "execution_status": "idle"})
        if path == "/api/conversations/conv-1" and method == "GET":
            return httpx.Response(200, json={"id": "conv-1", "execution_status": self.status, "stats": self.stats})
        if path.endswith("/agent_final_response"):
            return httpx.Response(200, json={"response": "DONE"})
        if path.endswith("/events/search"):
            items, nxt = self.pages[int(request.url.params.get("page_id", "0"))]
            return httpx.Response(200, json={"items": items, "next_page_id": nxt})
        if path.endswith("/run"):
            if self.resume_conflicts > 0:
                self.resume_conflicts -= 1
                return httpx.Response(409, json={"detail": "Conversation already running."})
            return httpx.Response(200, json={"success": True})
        if method == "POST":
            return httpx.Response(200, json={"success": True})
        return httpx.Response(404)


@pytest.fixture
def server():
    return FakeAgentServer()


def engine_for(server, token="tok"):
    client = httpx.AsyncClient(transport=httpx.MockTransport(server.handler))
    return OpenHandsEngine("http://agent:8000", claude_code_token=token, client=client)


def body(request):
    return json.loads(request.content)


async def test_default_profile_start_has_no_secrets(server):
    run_id = await engine_for(server).start_run(Profile.DEFAULT, "/ws/a", "hi")
    assert run_id == "conv-1"
    sent = body(next(r for r in server.requests if r.url.path == "/api/conversations"))
    assert sent["agent_profile_id"] == "id-default"
    assert sent["workspace"] == {"working_dir": "/ws/a"}
    assert sent["initial_message"]["run"] is True
    assert sent["initial_message"]["content"] == [{"type": "text", "text": "hi"}]
    assert "secrets" not in sent


async def test_claude_start_passes_the_token_explicitly(server):
    await engine_for(server, token="sk-ant-secret").start_run(Profile.CLAUDE_CODE, "/ws", "hi")
    sent = body(next(r for r in server.requests if r.url.path == "/api/conversations"))
    assert sent["agent_profile_id"] == "id-claude"
    assert sent["secrets"]["CLAUDE_CODE_OAUTH_TOKEN"] == {"kind": "StaticSecret", "value": "sk-ant-secret"}


async def test_claude_without_token_fails_before_calling_the_server(server):
    with pytest.raises(EngineError, match="Claude Code token"):
        await engine_for(server, token="").start_run(Profile.CLAUDE_CODE, "/ws", "hi")


async def test_missing_profile_is_a_clear_error(server):
    server.handler = lambda r: httpx.Response(200, json={"profiles": []}) if r.url.path == "/api/agent-profiles" else httpx.Response(404)
    with pytest.raises(EngineError, match="not configured"):
        await engine_for(server).start_run(Profile.OMP, "/ws", "hi")


async def test_status_mapping_and_usage_sums_every_bucket_including_cache(server):
    server.status = "finished"
    server.stats = {"usage_to_metrics": {
        "acp-managed": {"accumulated_cost": 0.1003, "accumulated_token_usage": {
            "prompt_tokens": 4, "completion_tokens": 88, "cache_read_tokens": 45867, "cache_write_tokens": 23248}},
        "condenser": {"accumulated_cost": 0.0, "accumulated_token_usage": {"prompt_tokens": 10}},
    }}
    info = await engine_for(server).get_run("conv-1")
    assert info.status is RunStatus.FINISHED
    assert info.usage.prompt_tokens == 14
    assert info.usage.total_tokens == 14 + 88 + 45867 + 23248
    assert info.usage.cost_usd == pytest.approx(0.1003)


async def test_final_response(server):
    assert await engine_for(server).final_response("conv-1") == "DONE"


async def test_events_are_followed_across_pages_and_summarised(server):
    msg = {"id": "1", "kind": "MessageEvent", "timestamp": "t1", "source": "user",
           "llm_message": {"role": "user", "content": [{"type": "text", "text": "hello"}]}}
    tool = {"id": "2", "kind": "ACPToolCallEvent", "timestamp": "t2", "source": "agent", "title": "$ ls"}
    server.pages = [([msg], "1"), ([tool], None)]
    events = await engine_for(server).events("conv-1")
    assert [(e.event_id, e.kind, e.summary) for e in events] == [
        ("1", "MessageEvent", "user: hello"), ("2", "ACPToolCallEvent", "$ ls")]


async def test_controls_hit_the_right_endpoints(server):
    eng = engine_for(server)
    await eng.pause("conv-1")
    await eng.interrupt("conv-1")
    await eng.resume("conv-1")
    await eng.send_message("conv-1", "more")
    paths = [r.url.path for r in server.requests]
    assert paths == [f"/api/conversations/conv-1/{p}" for p in ("pause", "interrupt", "run", "events")]
    assert body(server.requests[-1]) == {"role": "user", "content": [{"type": "text", "text": "more"}], "run": True}


async def test_resume_after_a_soft_pause_interrupts_once_then_continues(server):
    server.resume_conflicts = 1
    await engine_for(server).resume("conv-1")
    assert [r.url.path.rsplit("/", 1)[1] for r in server.requests] == ["run", "interrupt", "run"]


async def test_resume_that_still_conflicts_is_reported_as_busy(server):
    server.resume_conflicts = 99
    with pytest.raises(EngineBusy):
        await engine_for(server).resume("conv-1")


async def test_ping_false_when_unreachable():
    def boom(request):
        raise httpx.ConnectError("down")
    eng = OpenHandsEngine("http://x", client=httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    assert await eng.ping() is False
    with pytest.raises(EngineError, match="unreachable"):
        await eng.get_run("c")
