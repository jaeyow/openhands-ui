from fastapi.testclient import TestClient

from factory.app import create_app
from tests.fake_engine import FakeEngine


def test_health_reports_products_and_engine(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["products"] == [{"id": 1, "repo": "jaeyow/factory-sandbox", "branch": "main"}]
    assert body["engine"] == {"reachable": True}


def test_health_shows_engine_down_without_failing(settings):
    c = TestClient(create_app(settings, FakeEngine(reachable=False)))
    r = c.get("/api/health")
    assert r.status_code == 200
    assert r.json()["engine"] == {"reachable": False}
