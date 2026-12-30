"""The engine seen through the factory's HTTP API, with the scripted fake engine."""
import pytest

from factory.engine import Usage


def start(client, profile="default", prompt="do it"):
    r = client.post("/api/engine/runs", json={"profile": profile, "workspace_dir": "/ws/t1", "prompt": prompt})
    assert r.status_code == 201, r.text
    return r.json()["run_id"]


@pytest.mark.parametrize("profile", ["default", "claude-code", "omp"])
def test_each_profile_can_start_and_report_status(client, engine, profile):
    run_id = start(client, profile)
    assert client.get(f"/api/engine/runs/{run_id}").json()["status"] == "running"
    engine.finish(run_id, "DONE", Usage(prompt_tokens=4, completion_tokens=88, cache_read_tokens=45867,
                                        cache_write_tokens=23248, cost_usd=0.10))
    body = client.get(f"/api/engine/runs/{run_id}").json()
    assert body["status"] == "finished"
    assert body["final_response"] == "DONE"
    assert body["usage"]["total_tokens"] == 4 + 88 + 45867 + 23248
    assert body["usage"]["cost_usd"] == 0.10
    assert engine.calls[0][1].value == profile


def test_unknown_profile_is_rejected(client):
    r = client.post("/api/engine/runs", json={"profile": "gpt", "workspace_dir": "/w", "prompt": "x"})
    assert r.status_code == 422


def test_events_are_listed_oldest_first_and_follow_up_messages_are_added(client):
    run_id = start(client, prompt="hello")
    client.post(f"/api/engine/runs/{run_id}/messages", json={"text": "again"})
    events = client.get(f"/api/engine/runs/{run_id}/events").json()
    assert [e["summary"] for e in events] == ["user: hello", "user: again"]


def test_resume_that_the_engine_refuses_is_reported_as_conflict(client, engine):
    run_id = start(client)
    assert client.post(f"/api/engine/runs/{run_id}/pause").status_code == 202
    assert client.get(f"/api/engine/runs/{run_id}").json()["status"] == "paused"
    engine.wind_down(run_id, polls=2)
    assert client.post(f"/api/engine/runs/{run_id}/resume").status_code == 409
    assert client.post(f"/api/engine/runs/{run_id}/resume").status_code == 409
    assert client.post(f"/api/engine/runs/{run_id}/resume").status_code == 202
    assert client.get(f"/api/engine/runs/{run_id}").json()["status"] == "running"


def test_interrupt_stops_immediately_and_allows_resume(client, engine):
    run_id = start(client)
    engine.wind_down(run_id, polls=5)
    client.post(f"/api/engine/runs/{run_id}/interrupt")
    assert client.get(f"/api/engine/runs/{run_id}").json()["status"] == "paused"
    assert client.post(f"/api/engine/runs/{run_id}/resume").status_code == 202


def test_engine_down_gives_a_clear_error(client, engine):
    engine.reachable = False
    r = client.post("/api/engine/runs", json={"profile": "default", "workspace_dir": "/w", "prompt": "x"})
    assert r.status_code == 502 and "unreachable" in r.json()["detail"]


def test_unknown_run_is_an_error(client):
    assert client.get("/api/engine/runs/nope").status_code == 502
