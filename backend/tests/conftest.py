import subprocess

import pytest
from fastapi.testclient import TestClient

from factory.app import create_app
from factory.config import Settings
from tests.fake_engine import FakeEngine
from tests.fake_github import FakeGitHub


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        product_repo="jaeyow/factory-sandbox",
        build_command="npm run build",
        test_command="npm test",
        run_command="npm run dev",
        agent_server_url="http://agent:8000",
        database_path=str(tmp_path / "factory.db"),
        workspaces_dir=str(tmp_path / "ws"),
        enable_diagnostics=True,
        max_parallel_tickets=1,  # the factory default is 4; most tests want one ticket at a time
    )


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def client(settings, engine):
    return TestClient(create_app(settings, engine))


def sh(*cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def product_url(tmp_path):
    """A local 'GitHub': a repository with one commit on main."""
    work = tmp_path / "seed"
    sh("git", "init", "-q", "-b", "main", str(work))
    (work / "README.md").write_text("product\n")
    sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "add", ".", cwd=work)
    sh("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init", cwd=work)
    return str(work)


@pytest.fixture
def push_remote(tmp_path):
    """A bare repository standing in for GitHub, so the factory's push is a real git push."""
    remote = tmp_path / "remote.git"
    sh("git", "init", "-q", "--bare", "-b", "main", str(remote))
    return str(remote)


@pytest.fixture
def github():
    return FakeGitHub()


@pytest.fixture
def live_settings(tmp_path, product_url, push_remote) -> Settings:
    return Settings(
        product_repo="jaeyow/factory-sandbox", product_clone_url=product_url, product_push_url=push_remote,
        build_command="npm run build", test_command="npm test", run_command="npm run dev",
        agent_server_url="http://agent:8000", database_path=str(tmp_path / "f.db"),
        workspaces_dir=str(tmp_path / "ws"), engine_poll_seconds=0.02,
        max_parallel_tickets=1,
    )


@pytest.fixture
def live(live_settings, engine, github):
    """A running factory: lifespan on, so the background worker is active."""
    with TestClient(create_app(live_settings, engine, github)) as c:
        c.github = github
        yield c


