import pytest
from fastapi.testclient import TestClient

from factory.app import create_app
from factory.config import Settings


class FakeEngine:
    """Scripted stand-in for the agent engine; later tickets extend it."""

    def __init__(self, reachable: bool = True):
        self.reachable = reachable

    async def ping(self) -> bool:
        return self.reachable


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
def client(settings):
    return TestClient(create_app(settings, FakeEngine()))
