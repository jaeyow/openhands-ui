import pytest
from pydantic import SecretStr
from fastapi.testclient import TestClient

from factory.app import create_app
from factory.engine import RunStatus, Usage
from tests.fake_engine import FakeEngine


def new_feature(client, idea="Add dark mode to the settings page"):
    r = client.post("/api/features", json={"idea": idea})
    assert r.status_code == 201, r.text
    return r.json()


def chat(client, fid):
    return client.get(f"/api/features/{fid}/chat").json()


def test_a_new_feature_appears_and_the_idea_goes_to_the_orchestrator(client, engine):
    f = new_feature(client)
    assert f["status"] == "active" and f["title"] == "Add dark mode to the settings page"
    assert [x["id"] for x in client.get("/api/features").json()] == [f["id"]]
    start = engine.calls[0]
    assert start[1].value == "claude-code"
    assert "Add dark mode to the settings page" in start[3]
    c = chat(client, f["id"])
    assert [(m["from"], m["text"]) for m in c["messages"]] == [("owner", "Add dark mode to the settings page")]
    assert c["pending"] is True


def test_the_reply_is_recorded_when_the_agent_finishes(client, engine):
    f = new_feature(client)
    engine.finish("run-1", "Which pages should it cover?", Usage(prompt_tokens=10, cache_read_tokens=500, cost_usd=0.05))
    c = chat(client, f["id"])
    assert c["pending"] is False
    assert [(m["from"], m["text"]) for m in c["messages"]][-1] == ("orchestrator", "Which pages should it cover?")
    runs = client.get(f"/api/features/{f['id']}/runs").json()
    assert len(runs) == 1
    assert runs[0]["role"] == "orchestrator" and runs[0]["profile"] == "claude-code"
    assert runs[0]["cache_read_tokens"] == 500 and runs[0]["cost_usd"] == 0.05


def test_follow_up_messages_continue_the_same_run(client, engine):
    f = new_feature(client)
    engine.finish("run-1", "Which pages?")
    chat(client, f["id"])
    assert client.post(f"/api/features/{f['id']}/messages", json={"text": "All of them"}).status_code == 202
    assert len(engine.runs) == 1
    engine.finish("run-1", "Understood.")
    texts = [m["text"] for m in chat(client, f["id"])["messages"]]
    assert texts == ["Add dark mode to the settings page", "Which pages?", "All of them", "Understood."]
    assert len(client.get(f"/api/features/{f['id']}/runs").json()) == 1


def test_a_message_while_the_orchestrator_is_replying_is_refused(client):
    f = new_feature(client)
    r = client.post(f"/api/features/{f['id']}/messages", json={"text": "hello?"})
    assert r.status_code == 409


def test_a_stale_finished_status_is_not_mistaken_for_a_reply(client, engine):
    f = new_feature(client)
    engine.finish("run-1", "First answer")
    chat(client, f["id"])
    engine.stale_after_message = True
    client.post(f"/api/features/{f['id']}/messages", json={"text": "next"})
    c = chat(client, f["id"])
    assert c["pending"] is True and c["messages"][-1]["from"] == "owner"
    engine.finish("run-1", "Second answer")
    c = chat(client, f["id"])
    assert c["pending"] is False and c["messages"][-1]["text"] == "Second answer"


def test_engine_down_records_an_error_in_the_chat_and_keeps_the_feature(client, engine):
    engine.reachable = False
    f = new_feature(client)
    c = chat(client, f["id"])
    assert c["messages"][-1]["kind"] == "chat.error" and "unavailable" in c["messages"][-1]["text"]
    assert c["pending"] is False
    engine.reachable = True
    assert client.post(f"/api/features/{f['id']}/messages", json={"text": "retry"}).status_code == 202


def test_an_agent_error_is_reported_in_the_chat(client, engine):
    f = new_feature(client)
    engine.fail("run-1")
    c = chat(client, f["id"])
    assert c["messages"][-1]["kind"] == "chat.error" and c["pending"] is False


def test_validation_and_unknown_feature(client):
    assert client.post("/api/features", json={"idea": ""}).status_code == 422
    assert client.get("/api/features/99/chat").status_code == 404
    assert client.post("/api/features/99/messages", json={"text": "x"}).status_code == 404


def test_every_message_and_creation_is_an_event(client, engine):
    f = new_feature(client)
    engine.finish("run-1", "Which pages?")
    chat(client, f["id"])
    kinds = [e["kind"] for e in client.get(f"/api/features/{f['id']}/events").json()]
    assert kinds == ["feature.created", "chat.owner", "chat.orchestrator"]


def test_secrets_never_reach_storage_or_the_chat(settings, engine):
    settings.claude_code_oauth_token = SecretStr("sk-ant-oat01-ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    client = TestClient(create_app(settings, engine))
    f = new_feature(client, "use token ghp_abcdefghijklmnopqrstuvwxyz0123456789 to push")
    engine.finish("run-1", "I saw sk-ant-oat01-ABCDEFGHIJKLMNOPQRSTUVWXYZ in the logs")
    dump = str(chat(client, f["id"])) + str(client.get(f"/api/features/{f['id']}/events").json())
    assert "ghp_" not in dump and "ABCDEFGHIJKLMNOPQRSTUVWXYZ" not in dump
    assert "[REDACTED]" in dump
    raw = client.app.state.store.db.query("SELECT data FROM events")
    assert not any("ghp_abc" in r["data"] or "oat01" in r["data"] for r in raw)


def test_events_cannot_be_changed_or_deleted(client):
    new_feature(client)
    db = client.app.state.store.db
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("UPDATE events SET kind='x'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("DELETE FROM events")


def test_state_survives_a_restart_and_a_pending_reply_is_still_collected(settings, engine):
    first = TestClient(create_app(settings, engine))
    f = new_feature(first)  # reply still pending when the "server" goes down
    second = TestClient(create_app(settings, engine))  # same database file, same agent server
    assert [x["id"] for x in second.get("/api/features").json()] == [f["id"]]
    engine.finish("run-1", "Which pages?")
    c = chat(second, f["id"])
    assert c["pending"] is False and c["messages"][-1]["text"] == "Which pages?"
    assert len(engine.runs) == 1  # the restart did not start a second run


def test_the_database_schema_is_versioned(client):
    db = client.app.state.store.db
    tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"features", "tickets", "agent_runs", "events", "approvals", "chat_turns", "specs", "ticket_sets"} <= tables
    assert db.one("PRAGMA user_version")[0] == 19


def test_bookkeeping_events_after_a_message_are_not_mistaken_for_the_agents_reply(client, engine):
    """Real bug: the server emits state-update events right after a message while it still reports 'finished'.
    The old reply must not be taken as the answer to the new message."""
    f = new_feature(client)
    engine.finish("run-1", "First answer")
    chat(client, f["id"])
    engine.stale_after_message = True
    engine.noise_after_message = 3
    client.post(f"/api/features/{f['id']}/messages", json={"text": "next question"})
    c = chat(client, f["id"])
    assert c["pending"] is True and c["messages"][-1]["from"] == "owner"  # still waiting, not "First answer" again
    engine.finish("run-1", "Second answer")
    c = chat(client, f["id"])
    assert c["pending"] is False and c["messages"][-1]["text"] == "Second answer"
