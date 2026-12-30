import pytest
from fastapi.testclient import TestClient

from factory.app import create_app
from factory.config import Settings
from tests.fake_engine import FakeEngine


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
    )


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def client(settings, engine):
    return TestClient(create_app(settings, engine))
