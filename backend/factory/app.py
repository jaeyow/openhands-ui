from fastapi import FastAPI

from .config import Settings, load_settings
from .engine import Engine, OpenHandsEngine


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    """Build the app. Tests pass a fake engine; production builds the real one from config."""
    settings = settings or load_settings()
    engine = engine or OpenHandsEngine(settings.agent_server_url)

    app = FastAPI(title="Software Factory")

    @app.get("/api/health")
    async def health():
        return {
            "status": "ok",
            "product": {"repo": settings.product_repo, "branch": settings.product_branch},
            "engine": {"reachable": await engine.ping()},
        }

    return app
