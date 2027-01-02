"""Adding Products from the app: an existing GitHub repository, or a new one (ADR 0007, ticket 27).
Seam: the HTTP API, a fake engine, a fake GitHub."""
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


def new_repo(client, **body):
    return client.post("/api/products/new-repository", json={"name": "shop", **body})


# --- a new repository ---------------------------------------------------------------------------------

def test_a_new_repository_is_added_as_a_product_next_to_the_others(app_client, repos):
    r = new_repo(app_client, private=True)
    assert r.status_code == 201
    assert r.json()["repo"] == "owner/shop" and r.json()["branch"] == "main" and r.json()["private"] is True
    assert repos.repos["owner/shop"]["private"] is True
    assert [p["repo"] for p in app_client.get("/api/products").json()] == ["jaeyow/factory-sandbox", "owner/shop"]


def test_an_empty_repository_gets_an_initial_commit_with_a_readme(app_client, repos):
    new_repo(app_client, description="A tiny shop")
    files, commits = head_files(repos, "owner/shop")
    assert files == ["README.md"] and commits == 1
    assert "# shop" in open(repos.repos["owner/shop"]["path"] + "/README.md").read()


def test_starter_files_are_the_initial_commit(app_client, repos):
    r = new_repo(app_client, starter_files={"README.md": "# My shop\n", "src/index.js": "console.log(1)\n"})
    assert r.status_code == 201
    files, _ = head_files(repos, "owner/shop")
    assert files == ["README.md", "src/index.js"]


def test_the_chosen_stack_suggests_the_commands(app_client):
    node = new_repo(app_client, stack="node").json()
    assert node["install_command"].startswith("npm install") and node["test_command"] == "npm test"
    py = new_repo(app_client, name="pyshop", stack="python").json()
    assert py["test_command"] == "python -m unittest discover" and py["run_command"] == "python app.py"
    assert new_repo(app_client, name="bare").json()["build_command"] == ""
    assert new_repo(app_client, name="odd", stack="cobol").status_code == 400


@pytest.mark.parametrize("path", ["../escape.txt", "/abs.txt", ".git/config", "a/../../b", "a//b", "a?b.txt", "a#b.txt",
                                  "a%2e%2e/b", "has space.txt", "x\nnewline"])
def test_starter_files_cannot_escape_the_repository(app_client, repos, path):
    r = new_repo(app_client, starter_files={path: "x"})
    assert r.status_code == 400 and repos.calls == []


@pytest.mark.parametrize("name", ["has space", "a/b", "..", "", "x" * 101, "repo.git"])
def test_a_bad_repository_name_is_refused_before_github_is_called(app_client, repos, name):
    r = app_client.post("/api/products/new-repository", json={"name": name})
    assert r.status_code in (400, 422) and repos.calls == []


def test_a_token_that_cannot_create_repositories_gets_a_clear_message_and_nothing_is_added(app_client, repos):
    repos.deny = True
    r = new_repo(app_client)
    assert r.status_code == 403 and "403" in r.json()["detail"]
    assert len(app_client.get("/api/products").json()) == 1


def test_a_name_that_is_taken_gets_a_clear_message_and_nothing_is_added(app_client, repos):
    repos.taken.add("shop")
    r = new_repo(app_client)
    assert r.status_code == 409 and "taken" in r.json()["detail"]
    assert len(app_client.get("/api/products").json()) == 1


def test_a_failed_first_commit_does_not_add_the_product(app_client, repos, monkeypatch):
    from factory.product import RepoError

    async def boom(*a, **k):
        raise RepoError("other", "GitHub refused a starter file (500)")
    monkeypatch.setattr(repos, "create_file", boom)
    r = new_repo(app_client)
    assert r.status_code == 502 and "owner/shop was created" in r.json()["detail"]
    assert len(app_client.get("/api/products").json()) == 1


def test_creating_a_product_does_not_disturb_features_in_progress(app_client):
    fid = app_client.post("/api/features", json={"idea": "dark mode"}).json()["id"]
    assert new_repo(app_client).status_code == 201
    assert app_client.get(f"/api/features/{fid}").json()["product_id"] == 1


# --- an existing repository ---------------------------------------------------------------------------

def test_the_accounts_repositories_are_listed(app_client, repos):
    repos.seed("alpha", {"README.md": "a"})
    repos.seed("beta", {"README.md": "b"}, private=False)
    got = app_client.get("/api/github/repositories").json()
    assert [r["full_name"] for r in got] == ["owner/alpha", "owner/beta"] and got[1]["private"] is False


def test_an_existing_node_repository_is_inspected_and_commands_are_suggested(app_client, repos):
    repos.seed("web", {"package.json": '{"scripts": {"build": "x", "test": "y", "dev": "z"}}', "README.md": "w"})
    got = app_client.post("/api/products/inspect", json={"repo": "owner/web"}).json()
    assert got["branch"] == "main" and got["branch_ok"] is True
    assert got["suggested"] == {"stack": "node", "install_command": "npm install --no-audit --no-fund",
                                "build_command": "npm run build", "test_command": "npm test", "run_command": "npm run dev"}
    assert app_client.get("/api/products").json()[-1]["repo"] == "jaeyow/factory-sandbox"  # nothing saved yet


def test_a_python_repository_and_an_unrecognised_one(app_client, repos):
    repos.seed("api", {"pyproject.toml": "[tool.pytest.ini_options]\n# pytest\n", "app.py": "x"})
    py = app_client.post("/api/products/inspect", json={"repo": "owner/api"}).json()["suggested"]
    assert py["stack"] == "python" and py["test_command"] == "python -m pytest -q" and py["run_command"] == "python app.py"
    repos.seed("notes", {"README.md": "n"})
    other = app_client.post("/api/products/inspect", json={"repo": "owner/notes"}).json()
    assert other["suggested"]["stack"] == "none" and other["suggested"]["test_command"] == ""


def test_an_empty_repository_or_missing_repository_is_explained(app_client, repos):
    repos.seed("empty", {})
    assert app_client.post("/api/products/inspect", json={"repo": "owner/empty"}).json()["branch_ok"] is False
    r = app_client.post("/api/products/inspect", json={"repo": "owner/ghost"})
    assert r.status_code == 404 and "no repository" in r.json()["detail"]
    assert app_client.post("/api/products/inspect", json={"repo": "not a repo"}).status_code == 400


def test_after_inspecting_the_owner_adds_it_with_edited_commands(app_client, repos):
    repos.seed("web", {"package.json": '{"scripts": {"test": "y"}}'})
    look = app_client.post("/api/products/inspect", json={"repo": "owner/web"}).json()
    r = app_client.post("/api/products", json={
        "repo": look["repo"], "branch": look["branch"], "clone_url": look["clone_url"], "private": look["private"],
        **{k: v for k, v in look["suggested"].items() if k != "stack"}, "test_command": "npm run test:ci"})
    assert r.status_code == 201 and r.json()["test_command"] == "npm run test:ci"


# --- the token ----------------------------------------------------------------------------------------

def test_the_token_is_never_returned(settings, engine, repos):
    secret = "ghp_SECRETSECRETSECRET1234567890"
    s = settings.model_copy(update={"github_token": SecretStr(secret)})
    with TestClient(create_app(s, engine, FakeGitHub(), repos=repos)) as c:
        bodies = [c.get("/api/health").text, c.get("/api/products").text, new_repo(c).text,
                  c.get("/api/github/repositories").text]
        repos.deny = True
        bodies.append(new_repo(c, name="other").text)
    assert not any(secret in b for b in bodies)


# --- features are built in the chosen repository --------------------------------------------------------

@pytest.fixture
def live_with_repos(live_settings, engine, github, repos):
    with TestClient(create_app(live_settings, engine, github, repos=repos)) as c:
        yield c


def test_features_are_built_in_a_clone_of_the_new_product(live_with_repos, engine):
    from tests.test_runner import next_dev_run, wait_for
    from tests.test_two_products import start_feature
    made = live_with_repos.post("/api/products/new-repository", json={
        "name": "shop", "starter_files": {"README.md": "# shop\n"}}).json()
    start_feature(live_with_repos, engine, made["id"], "shop feature")
    run = next_dev_run(engine, [])
    assert "owner/shop" in engine.runs[run]["prompt"]
    ws = engine.runs[run]["workspace"]
    assert open(ws + "/README.md").read() == "# shop\n"          # cloned from the new repository, not the old one
    assert sh("git", "branch", "--show-current", cwd=ws) == "ticket-1"
