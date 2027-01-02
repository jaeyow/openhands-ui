"""Products are database records the Owner manages in the app (ADR 0007, ticket 25)."""
import sqlite3

from fastapi.testclient import TestClient

from factory.app import create_app
from factory.config import Settings
from factory.db import MIGRATIONS


def _new(client, repo="jaeyow/second", **extra):
    return client.post("/api/products", json={"repo": repo, **extra})


def test_env_product_becomes_the_first_product_on_start(client, settings):
    products = client.get("/api/products").json()
    assert [p["repo"] for p in products] == [settings.product_repo]
    first = products[0]
    assert first["build_command"] == "npm run build" and first["branch"] == "main"
    assert first["name"] == "factory-sandbox"


def test_migration_runs_once_and_restart_does_not_duplicate(settings, engine):
    create_app(settings, engine)
    again = TestClient(create_app(settings, engine))
    assert len(again.get("/api/products").json()) == 1


def test_a_database_without_the_old_variables_starts_with_no_products(tmp_path, engine):
    s = Settings(agent_server_url="http://agent:8000", database_path=str(tmp_path / "f.db"),
                 workspaces_dir=str(tmp_path / "ws"))
    c = TestClient(create_app(s, engine))
    assert c.get("/api/products").json() == []
    r = c.post("/api/features", json={"idea": "anything"})
    assert r.status_code == 422 and "Add a Product" in r.json()["detail"]


def test_add_get_edit_and_list(client):
    made = _new(client, name="Second", branch="develop", build_command="make")
    assert made.status_code == 201
    body = made.json()
    assert body["name"] == "Second" and body["branch"] == "develop" and body["archived_at"] is None
    assert client.get(f"/api/products/{body['id']}").json()["repo"] == "jaeyow/second"
    edited = client.patch(f"/api/products/{body['id']}", json={"test_command": "make test", "branch": "main"})
    assert edited.json()["test_command"] == "make test" and edited.json()["build_command"] == "make"
    assert len(client.get("/api/products").json()) == 2


def test_bad_input_is_refused_with_a_clear_message(client):
    assert _new(client, repo="not a repo").status_code == 400
    assert _new(client, pull_requests="merge").status_code == 400
    assert client.patch("/api/products/1", json={"pull_requests": "merge"}).status_code == 400
    assert client.get("/api/products/999").status_code == 404
    assert client.patch("/api/products/999", json={"name": "x"}).status_code == 404


def test_the_same_repository_cannot_be_added_twice(client, settings):
    r = _new(client, repo=settings.product_repo)
    assert r.status_code == 409 and "already a Product" in r.json()["detail"]


def test_feature_needs_a_product_when_there_are_several(client):
    assert client.post("/api/features", json={"idea": "one"}).status_code == 201  # only one Product: used
    second = _new(client).json()
    r = client.post("/api/features", json={"idea": "two"})
    assert r.status_code == 422 and "Choose a Product" in r.json()["detail"]
    ok = client.post("/api/features", json={"idea": "two", "product_id": second["id"]})
    assert ok.status_code == 201 and ok.json()["product_id"] == second["id"]
    assert client.post("/api/features", json={"idea": "x", "product_id": 999}).status_code == 404


def test_archive_keeps_history_and_frees_the_repository(client, settings):
    first = client.get("/api/products").json()[0]
    second = _new(client).json()
    fid = client.post("/api/features", json={"idea": "on second", "product_id": second["id"]}).json()["id"]
    busy = client.post(f"/api/products/{second['id']}/archive")
    assert busy.status_code == 409 and "in progress" in busy.json()["detail"]
    client.post(f"/api/features/{fid}/abandon", json={"reason": "done"})
    archived = client.post(f"/api/products/{second['id']}/archive")
    assert archived.status_code == 200 and archived.json()["archived_at"]
    assert [p["id"] for p in client.get("/api/products").json()] == [first["id"]]
    assert len(client.get("/api/products", params={"include_archived": True}).json()) == 2
    assert client.get(f"/api/features/{fid}").json()["product_id"] == second["id"]  # history stays attached
    assert _new(client).status_code == 201  # the repository can be added again
    r = client.post("/api/features", json={"idea": "y", "product_id": second["id"]})
    assert r.status_code == 409 and "archived" in r.json()["detail"]


def test_an_old_database_is_migrated_and_its_features_attached(tmp_path, engine):
    """A database from before ADR 0007 (migrations 1 to 18) with a Feature in it."""
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    for i, script in enumerate(MIGRATIONS[:18], start=1):
        conn.executescript("BEGIN;" + script + f"PRAGMA user_version={i};COMMIT;")
    conn.execute("INSERT INTO features (title) VALUES ('old feature')")
    conn.commit()
    conn.close()
    s = Settings(product_repo="jaeyow/legacy", build_command="b", test_command="t", run_command="r",
                 agent_server_url="http://agent:8000", database_path=path, workspaces_dir=str(tmp_path / "ws"))
    c = TestClient(create_app(s, engine))
    products = c.get("/api/products").json()
    assert [p["repo"] for p in products] == ["jaeyow/legacy"]
    assert c.get("/api/features/1").json()["product_id"] == products[0]["id"]
