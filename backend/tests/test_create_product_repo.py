"""Creating the Product's GitHub repository from the app. Seam: the HTTP API, a fake engine, a fake GitHub."""
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from factory.app import create_app
from tests.conftest import sh
from tests.fake_github import FakeGitHub, FakeGitHubRepos


@pytest.fixture
def repos(tmp_path):
    return FakeGitHubRepos(tmp_path)


@pytest.fixture
def app_client(settings, engine, repos):
    with TestClient(create_app(settings, engine, FakeGitHub(), repos=repos)) as c:
        yield c


def head_files(repos, full_name):
    path = repos.repos[full_name]["path"]
    return (sorted(sh("git", "ls-tree", "-r", "--name-only", "HEAD", cwd=path).splitlines()),
            int(sh("git", "rev-list", "--count", "HEAD", cwd=path)))


def test_the_owner_creates_a_repository_and_it_becomes_the_product(app_client, repos):
    r = app_client.post("/api/product/repository", json={"name": "shop", "private": True})
    assert r.status_code == 201
    assert r.json()["repo"] == "owner/shop" and r.json()["branch"] == "main"
    assert repos.repos["owner/shop"]["private"] is True
    assert app_client.get("/api/product").json()["repo"] == "owner/shop"
    assert app_client.get("/api/health").json()["product"]["repo"] == "owner/shop"


def test_an_empty_repository_gets_an_initial_commit_with_a_readme(app_client, repos):
    app_client.post("/api/product/repository", json={"name": "shop", "description": "A tiny shop"})
    files, commits = head_files(repos, "owner/shop")
    assert files == ["README.md"] and commits == 1
    assert "# shop" in open(repos.repos["owner/shop"]["path"] + "/README.md").read()


def test_starter_files_are_the_initial_commit(app_client, repos):
    r = app_client.post("/api/product/repository", json={
        "name": "shop", "starter_files": {"README.md": "# My shop\n", "src/index.js": "console.log(1)\n"}})
    assert r.status_code == 201
    files, _ = head_files(repos, "owner/shop")
    assert files == ["README.md", "src/index.js"]
    assert open(repos.repos["owner/shop"]["path"] + "/README.md").read() == "# My shop\n"


@pytest.mark.parametrize("path", ["../escape.txt", "/abs.txt", ".git/config", "a/../../b", "a//b", "a?b.txt", "a#b.txt",
                                  "a%2e%2e/b", "has space.txt", "x\nnewline"])
def test_starter_files_cannot_escape_the_repository(app_client, repos, path):
    r = app_client.post("/api/product/repository", json={"name": "shop", "starter_files": {path: "x"}})
    assert r.status_code == 400 and repos.calls == []


@pytest.mark.parametrize("name", ["has space", "a/b", "..", "", "x" * 101, "repo.git"])
def test_a_bad_repository_name_is_refused_before_github_is_called(app_client, repos, name):
    r = app_client.post("/api/product/repository", json={"name": name})
    assert r.status_code in (400, 422) and repos.calls == []


def test_a_token_that_cannot_create_repositories_gets_a_clear_message_and_nothing_changes(app_client, repos):
    repos.deny = True
    r = app_client.post("/api/product/repository", json={"name": "shop"})
    assert r.status_code == 403
    assert "403" in r.json()["detail"]
    assert app_client.get("/api/product").json()["repo"] == "jaeyow/factory-sandbox"


def test_a_name_that_is_taken_gets_a_clear_message_and_nothing_changes(app_client, repos):
    repos.taken.add("shop")
    r = app_client.post("/api/product/repository", json={"name": "shop"})
    assert r.status_code == 409 and "taken" in r.json()["detail"]
    assert app_client.get("/api/product").json() == {
        "repo": "jaeyow/factory-sandbox", "branch": "main", "source": "config", "private": None, "can_create": False}


def test_an_existing_product_is_untouched_until_the_owner_creates_one(app_client):
    p = app_client.get("/api/product").json()
    assert p["repo"] == "jaeyow/factory-sandbox" and p["source"] == "config"


def test_the_chosen_product_survives_a_restart_and_wins_over_config(settings, engine, repos):
    with TestClient(create_app(settings, engine, FakeGitHub(), repos=repos)) as c:
        c.post("/api/product/repository", json={"name": "shop"})
    fresh = settings.model_copy(update={"product_repo": "jaeyow/factory-sandbox"})
    with TestClient(create_app(fresh, engine, FakeGitHub(), repos=repos)) as c:
        p = c.get("/api/product").json()
        assert p["repo"] == "owner/shop" and p["source"] == "created"


def test_the_token_is_never_returned(settings, engine, repos):
    secret = "ghp_SECRETSECRETSECRET1234567890"
    s = settings.model_copy(update={"github_token": SecretStr(secret)})
    with TestClient(create_app(s, engine, FakeGitHub(), repos=repos)) as c:
        bodies = [c.get("/api/product").text, c.get("/api/health").text,
                  c.post("/api/product/repository", json={"name": "shop"}).text, c.get("/api/product").text]
        repos.deny = True
        bodies.append(c.post("/api/product/repository", json={"name": "other"}).text)
        assert c.get("/api/product").json()["can_create"] is True
    assert not any(secret in b for b in bodies)


def test_a_failed_first_commit_does_not_make_the_repository_the_product(app_client, repos, monkeypatch):
    from factory.product import RepoError

    async def boom(*a, **k):
        raise RepoError("other", "GitHub refused a starter file (500)")
    monkeypatch.setattr(repos, "create_file", boom)
    r = app_client.post("/api/product/repository", json={"name": "shop"})
    assert r.status_code == 502 and "owner/shop was created" in r.json()["detail"]
    assert app_client.get("/api/product").json()["repo"] == "jaeyow/factory-sandbox"


@pytest.fixture
def live_with_repos(live_settings, engine, github, repos):
    with TestClient(create_app(live_settings, engine, github, repos=repos)) as c:
        yield c


def test_the_product_cannot_be_switched_while_a_feature_is_in_progress(live_with_repos, repos):
    live_with_repos.post("/api/features", json={"idea": "dark mode"})
    r = live_with_repos.post("/api/product/repository", json={"name": "shop"})
    assert r.status_code == 409 and repos.calls == []


def test_features_are_built_in_a_clone_of_the_new_product(live_with_repos, engine):
    from tests.test_runner import approved_feature, next_dev_run
    live_with_repos.post("/api/product/repository", json={"name": "shop", "starter_files": {"README.md": "# shop\n"}})
    approved_feature(live_with_repos, engine)
    run = next_dev_run(engine, [])
    assert "owner/shop" in engine.runs[run]["prompt"]
    ws = engine.runs[run]["workspace"]
    assert open(ws + "/README.md").read() == "# shop\n"          # cloned from the new repository, not the old one
    assert sh("git", "branch", "--show-current", cwd=ws) == "ticket-1"
