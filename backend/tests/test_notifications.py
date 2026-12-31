"""Telling the Owner when something needs them: a fake notification receiver (an httpx transport) stands in for ntfy."""
import time

import httpx
import pytest
from pydantic import SecretStr
from fastapi.testclient import TestClient

from factory.app import create_app
from tests.test_runner import (  # noqa: F401  (shared fixtures and helpers)
    approved_feature, github, live_settings, product_url, push_remote, wait_for,
)
from tests.test_pr import build_all
from tests.test_runner import next_dev_run, play_developer
from tests.test_tickets import GOOD, SPEC, block

URL = "https://ntfy.example.net/factory-secret-topic"
PUBLIC = "https://factory.example.ts.net"


class Receiver:
    """Records what the factory posts; can be told to fail."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.fail = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            return httpx.Response(503, text="down")
        return httpx.Response(200, json={"id": "x"})

    @property
    def bodies(self):
        return [r.content.decode() for r in self.requests]


@pytest.fixture
def receiver():
    return Receiver()


@pytest.fixture
def notify_settings(live_settings):
    return live_settings.model_copy(update={"notify_url": URL, "public_url": PUBLIC})


def running(settings, engine, github, receiver):
    return TestClient(create_app(settings, engine, github, notify_transport=httpx.MockTransport(receiver)))


def propose_spec(client, engine, title="Dark mode"):
    fid = client.post("/api/features", json={"idea": "dark mode"}).json()["id"]
    wait_for(lambda: engine.runs.get("run-1"), "orchestrator run")
    engine.finish("run-1", f'ok\n<factory-action name="propose_spec" title="{title}">\n{SPEC}\n</factory-action>')
    wait_for(lambda: client.get(f"/api/features/{fid}").json()["step"] == "spec_review", "spec proposed")
    return fid


def test_a_new_spec_to_review_sends_one_message_with_a_link_to_the_spec_screen(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        fid = propose_spec(c, engine)
        wait_for(lambda: receiver.requests, "a notification")
    [req] = receiver.requests
    assert str(req.url) == URL and req.method == "POST"
    assert req.headers["click"] == f"{PUBLIC}/features/{fid}/spec"
    assert "spec" in req.headers["title"].lower()
    assert "dark mode" in req.content.decode()


def titles(receiver):
    return [r.headers["title"] for r in receiver.requests]


def test_a_ticket_set_to_review_sends_one_message_linking_to_the_tickets_screen(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        fid = propose_spec(c, engine)
        c.post(f"/api/features/{fid}/spec/approve")
        engine.finish("run-1", block(GOOD))
        wait_for(lambda: c.get(f"/api/features/{fid}").json()["step"] == "tickets_review", "tickets proposed")
        wait_for(lambda: any(r.headers["click"].endswith(f"/features/{fid}/tickets") for r in receiver.requests), "tickets message")
    assert sum("Tickets" in t for t in titles(receiver)) == 1


def test_the_same_need_is_not_sent_again_while_it_stays_open(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        propose_spec(c, engine)
        wait_for(lambda: receiver.requests, "a notification")
        time.sleep(0.4)  # many worker passes
    assert len(receiver.requests) == 1


def test_a_restart_does_not_repeat_a_message_that_was_already_sent(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        propose_spec(c, engine)
        wait_for(lambda: receiver.requests, "a notification")
    with running(notify_settings, engine, github, receiver) as c:
        time.sleep(0.4)
        assert c.get("/api/needs-you").json() != []  # still waiting
    assert len(receiver.requests) == 1


def test_a_new_need_on_the_same_feature_sends_a_new_message(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        fid = propose_spec(c, engine)
        wait_for(lambda: receiver.requests, "first notification")
        c.post(f"/api/features/{fid}/spec/send-back", json={"reason": "more detail"})
        engine.finish("run-1", f'again\n<factory-action name="propose_spec" title="Dark mode v2">\n{SPEC}\n</factory-action>')
        wait_for(lambda: len(receiver.requests) == 2, "a message for the second spec")


def test_a_stopped_ticket_sends_a_message_linking_to_that_ticket_without_agent_output(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        fid = approved_feature(c, engine)
        play_developer(engine, next_dev_run(engine, []), "x", commit=False)
        wait_for(lambda: any("decision" in t for t in titles(receiver)), "the stopped message")
    req = next(r for r in receiver.requests if "decision" in r.headers["title"])
    assert req.headers["click"] == f"{PUBLIC}/features/{fid}/tickets/1"
    assert "Ticket 1 stopped" in req.content.decode()
    assert "committing" not in req.content.decode()  # the factory's reason text is not copied in
    assert req.headers["priority"] == "high"


def test_a_retry_that_stops_again_is_a_new_need(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        fid = approved_feature(c, engine)
        first = next_dev_run(engine, [])
        play_developer(engine, first, "x", commit=False)
        wait_for(lambda: any("decision" in t for t in titles(receiver)), "first stop")
        assert c.post(f"/api/features/{fid}/tickets/1/retry").status_code == 200
        play_developer(engine, next_dev_run(engine, [first]), "y", commit=False)
        wait_for(lambda: sum("decision" in t for t in titles(receiver)) == 2, "second stop")


def test_a_pull_request_ready_for_review_sends_a_message_linking_to_the_pr_screen(notify_settings, engine, github, receiver):
    with running(notify_settings, engine, github, receiver) as c:
        fid = build_all(c, engine)
        wait_for(lambda: any("Pull request" in t for t in titles(receiver)), "the pull request message")
    req = next(r for r in receiver.requests if "Pull request" in r.headers["title"])
    assert req.headers["click"] == f"{PUBLIC}/features/{fid}/pr"
    assert "#1" in req.content.decode()


def test_with_no_target_configured_nothing_is_sent_and_nothing_fails(live_settings, engine, github, receiver):
    assert live_settings.notify_url == ""
    with running(live_settings, engine, github, receiver) as c:
        fid = propose_spec(c, engine)
        time.sleep(0.3)
        assert c.get(f"/api/features/{fid}").json()["step"] == "spec_review"
    assert receiver.requests == []


def test_a_failed_message_is_recorded_without_the_secret_url_and_retried_until_it_arrives(notify_settings, engine, github, receiver):
    receiver.fail = True
    settings = notify_settings.model_copy(update={"notify_retry_seconds": 0.1})
    with running(settings, engine, github, receiver) as c:
        fid = propose_spec(c, engine)
        wait_for(lambda: "notify.failed" in kinds(c, fid), "a failure event")
        receiver.fail = False
        wait_for(lambda: "notify.sent" in kinds(c, fid), "a retry that works")
        assert URL not in str(c.get(f"/api/features/{fid}/events").json())  # the secret topic is never recorded


def kinds(c, fid):
    return [e["kind"] for e in c.get(f"/api/features/{fid}/events").json()]


def test_a_target_that_refuses_connections_is_swallowed(notify_settings, engine, github):
    def refuse(request):
        raise httpx.ConnectError(f"connection refused to {URL}", request=request)
    with TestClient(create_app(notify_settings, engine, github, notify_transport=httpx.MockTransport(refuse))) as c:
        fid = approved_feature(c, engine)
        wait_for(lambda: "notify.failed" in kinds(c, fid), "a failure event")
        assert c.get(f"/api/features/{fid}").json()["step"] == "building"
        assert URL not in str(c.get(f"/api/features/{fid}/events").json())


def test_messages_are_redacted_and_the_token_goes_in_a_header(notify_settings, engine, github, receiver):
    settings = notify_settings.model_copy(update={"notify_token": SecretStr("tk_supersecrettoken123")})
    with running(settings, engine, github, receiver) as c:
        c.post("/api/features", json={"idea": "use ghp_abcdefghijklmnopqrstuvwxyz0123456789 to deploy"})
        wait_for(lambda: engine.runs.get("run-1"), "orchestrator run")
        engine.finish("run-1", f'ok\n<factory-action name="propose_spec" title="T">\n{SPEC}\n</factory-action>')
        wait_for(lambda: receiver.requests, "a notification")
    [req] = receiver.requests
    assert "ghp_abcdefghij" not in req.content.decode() and "[REDACTED]" in req.content.decode()
    assert req.headers["authorization"] == "Bearer tk_supersecrettoken123"
    assert "tk_supersecrettoken123" not in req.content.decode()


def test_a_pull_request_that_returns_to_review_after_github_feedback_is_announced_again(notify_settings, engine, github, receiver):
    from tests.test_github_feedback import check
    from tests.test_runner import next_run, review, runs_of, verify
    with running(notify_settings, engine, github, receiver) as c:
        fid = build_all(c, engine)
        wait_for(lambda: sum("Pull request" in t for t in titles(receiver)) == 1, "the first message")
        github.checks = [check(11, "unit-tests", "failure", summary="boom")]
        assert c.post(f"/api/features/{fid}/pr/feedback-ticket", json={"item": "check-11"}).status_code == 201
        dev = next_run(engine, "developer", list(runs_of(engine, "developer"))[:2])
        play_developer(engine, dev, "fix.py", "fix ci")
        review(engine, already=list(runs_of(engine, "reviewer")))
        verify(engine, already=list(runs_of(engine, "verifier")))
        wait_for(lambda: c.get(f"/api/features/{fid}/tickets").json()[2]["stage"] == "completed", "ticket 3")
        verify(engine, already=list(runs_of(engine, "verifier")))
        wait_for(lambda: sum("Pull request" in t for t in titles(receiver)) == 2, "the second message")
