"""Only the owner's tailnet gets in (ADR 0005)."""
import pytest
from fastapi.testclient import TestClient

from factory.app import create_app
from factory.config import _derive
from tests.fake_engine import FakeEngine


def app_with(settings, **kw):
    for k, v in kw.items():
        setattr(settings, k, v)
    return TestClient(create_app(settings, FakeEngine()))


ID = {"Tailscale-User-Login": "owner@example.com", "Tailscale-User-Name": "The Owner"}


def test_without_the_requirement_everything_is_open_for_local_development(settings):
    c = app_with(settings)
    assert c.get("/api/features").status_code == 200
    assert c.get("/api/health").json()["products"][0]["repo"] == "jaeyow/factory-sandbox"


@pytest.mark.parametrize("method,path", [
    ("get", "/api/features"), ("get", "/api/needs-you"), ("post", "/api/features"),
    ("get", "/api/features/1"), ("post", "/api/features/1/pause"), ("get", "/api/proof/1/file"),
    ("post", "/api/engine/runs"), ("get", "/api/features/1/pr"), ("get", "/anything-else"),
])
def test_a_request_with_no_tailnet_identity_is_refused_everywhere(settings, method, path):
    r = getattr(app_with(settings, require_tailnet=True), method)(path)
    assert r.status_code == 403 and "tailnet" in r.json()["detail"]


def test_a_request_through_the_tailnet_is_served(settings):
    c = app_with(settings, require_tailnet=True)
    assert c.get("/api/features", headers=ID).status_code == 200
    assert c.post("/api/features", headers=ID, json={"idea": "x"}).status_code == 201


def test_the_health_check_works_without_identity_but_reveals_nothing(settings):
    c = app_with(settings, require_tailnet=True)
    assert c.get("/api/health").json() == {"status": "ok"}
    assert c.get("/api/health", headers=ID).json()["products"][0]["repo"] == "jaeyow/factory-sandbox"


def test_an_allow_list_narrows_it_to_named_logins(settings):
    c = app_with(settings, require_tailnet=True, tailnet_allowed_logins="Owner@Example.com, other@example.com")
    assert c.get("/api/features", headers=ID).status_code == 200            # case-insensitive match
    stranger = {"Tailscale-User-Login": "stranger@example.com"}
    assert c.get("/api/features", headers=stranger).status_code == 403     # on the tailnet but not allowed
    assert c.get("/api/features").status_code == 403


def test_an_empty_identity_header_does_not_count(settings):
    c = app_with(settings, require_tailnet=True)
    assert c.get("/api/features", headers={"Tailscale-User-Login": ""}).status_code == 403


def test_previews_are_served_on_the_tailnet_host_once_the_tailnet_is_named(settings):
    settings.tailnet_name = "tail1234.ts.net"
    assert _derive(settings).preview_public_url_template == "https://factory.tail1234.ts.net:{port}"
    settings.preview_public_url_template = "https://custom.example:{port}"   # an explicit choice is respected
    assert _derive(settings).preview_public_url_template == "https://custom.example:{port}"
