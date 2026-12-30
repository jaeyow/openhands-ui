from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .config import Settings, load_settings
from .engine import Engine, EngineBusy, EngineError, Profile, create_engine


class StartRun(BaseModel):
    profile: Profile
    workspace_dir: str
    prompt: str


class Message(BaseModel):
    text: str
    run: bool = True


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    """Build the app. Tests pass a fake engine; production builds the real one from config."""
    settings = settings or load_settings()
    engine = engine or create_engine(
        settings.agent_server_url, settings.claude_code_oauth_token.get_secret_value()
    )

    app = FastAPI(title="Software Factory")

    @app.get("/api/health")
    async def health():
        return {
            "status": "ok",
            "product": {"repo": settings.product_repo, "branch": settings.product_branch},
            "engine": {"reachable": await engine.ping()},
        }

    # Diagnostic access to the engine; later tickets drive it from the workflow, not from here.
    def _translate(exc: EngineError) -> HTTPException:
        return HTTPException(409 if isinstance(exc, EngineBusy) else 502, str(exc))

    @app.post("/api/engine/runs", status_code=201)
    async def start_run(body: StartRun):
        try:
            return {"run_id": await engine.start_run(body.profile, body.workspace_dir, body.prompt)}
        except EngineError as exc:
            raise _translate(exc)

    @app.get("/api/engine/runs/{run_id}")
    async def get_run(run_id: str):
        try:
            info = await engine.get_run(run_id)
            final = await engine.final_response(run_id)
        except EngineError as exc:
            raise _translate(exc)
        usage = asdict(info.usage) | {"total_tokens": info.usage.total_tokens}
        return {"run_id": run_id, "status": info.status, "usage": usage, "final_response": final}

    @app.get("/api/engine/runs/{run_id}/events")
    async def run_events(run_id: str):
        try:
            events = await engine.events(run_id)
        except EngineError as exc:
            raise _translate(exc)
        return [
            {"id": e.event_id, "kind": e.kind, "timestamp": e.timestamp,
             "source": e.source, "summary": e.summary}
            for e in events
        ]

    @app.post("/api/engine/runs/{run_id}/messages", status_code=202)
    async def send_message(run_id: str, body: Message):
        try:
            await engine.send_message(run_id, body.text, body.run)
        except EngineError as exc:
            raise _translate(exc)

    for action in ("pause", "interrupt", "resume"):
        def make(action: str):
            async def handler(run_id: str):
                try:
                    await getattr(engine, action)(run_id)
                except EngineError as exc:
                    raise _translate(exc)
            return handler
        app.add_api_route(f"/api/engine/runs/{{run_id}}/{action}", make(action),
                          methods=["POST"], status_code=202, name=action)

    return app
