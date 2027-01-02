import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict

import os

from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .config import Settings, load_settings
from . import feedback, importer, retention
from .backup import Backup, BackupError
from .db import Database
from .engine import Engine, EngineBusy, EngineError, Profile, create_engine
from .orchestrator import CHAT_KINDS, Orchestrator, OrchestratorBusy
from .redact import Redactor
from .runner import Runner
from .notify import Notifier
from . import product as product_mod, views
from .github import GitHubClient, GitHubError, GitHubForRepos, PullRequests
from .store import Store
from .tickets_plan import CLARITIES, KINDS, RISKS, SIZES, parse_ticket_set


class StartRun(BaseModel):
    profile: Profile
    workspace_dir: str
    prompt: str


class Message(BaseModel):
    text: str
    run: bool = True


class NewFeature(BaseModel):
    idea: str = Field(min_length=1, max_length=4000)
    product_id: int | None = None  # omitted: the only Product, when there is exactly one


class ParallelLimit(BaseModel):
    max_running_tickets: int = Field(ge=1, le=16)


class NewProduct(BaseModel):
    repo: str = Field(min_length=1, max_length=200)  # owner/name
    name: str = Field(default="", max_length=100)
    branch: str = Field(default="main", min_length=1, max_length=200)
    clone_url: str = Field(default="", max_length=500)
    push_url: str = Field(default="", max_length=500)
    install_command: str = Field(default="", max_length=500)
    build_command: str = Field(default="", max_length=500)
    test_command: str = Field(default="", max_length=500)
    run_command: str = Field(default="", max_length=500)
    pull_requests: str = "github"


class ProductEdit(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    branch: str | None = Field(default=None, min_length=1, max_length=200)
    clone_url: str | None = Field(default=None, max_length=500)
    push_url: str | None = Field(default=None, max_length=500)
    install_command: str | None = Field(default=None, max_length=500)
    build_command: str | None = Field(default=None, max_length=500)
    test_command: str | None = Field(default=None, max_length=500)
    run_command: str | None = Field(default=None, max_length=500)
    pull_requests: str | None = None


class SendBack(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)


class InspectRepository(BaseModel):
    repo: str = Field(min_length=1, max_length=200)
    branch: str | None = Field(default=None, max_length=200)


class CreateRepository(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    private: bool = True
    description: str = Field(default="", max_length=300)
    stack: str = "none"  # suggests install, build, test and run commands: node, python or none
    pull_requests: str = "github"
    starter_files: dict[str, str] = Field(default_factory=dict)  # path -> text; empty = a README only


class ImportRequest(BaseModel):
    folder: str = Field(min_length=1, max_length=300)
    title: str | None = Field(default=None, max_length=200)


class Abandon(BaseModel):
    reason: str = Field(default="", max_length=500)


class RouteOverride(BaseModel):
    profile: Profile | None = None  # null clears the override
    reason: str = Field(default="", max_length=500)


class NewTicket(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    what_to_build: str = Field(min_length=1, max_length=8000)
    acceptance: list[str] = Field(default_factory=list, max_length=30)
    blocked_by: list[int] = Field(default_factory=list, max_length=30)
    kind: str = "code"
    risk: str = "none"
    size: str = "medium"
    clarity: str = "unclear"


class TicketEdit(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    what_to_build: str | None = Field(default=None, min_length=1, max_length=8000)
    acceptance: list[str] | None = Field(default=None, max_length=30)
    blocked_by: list[int] | None = Field(default=None, max_length=30)


class TicketOrder(BaseModel):
    order: list[int] = Field(max_length=200)


class ChatMessage(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


def create_app(settings: Settings | None = None, engine: Engine | None = None,
               github: PullRequests | None = None, notify_transport=None,
               repos: product_mod.Repositories | None = None) -> FastAPI:
    """Build the app. Tests pass a fake engine; production builds the real one from config."""
    settings = settings or load_settings()
    engine = engine or create_engine(
        settings.agent_server_url, settings.claude_code_oauth_token.get_secret_value()
    )

    secrets = [settings.claude_code_oauth_token.get_secret_value(), settings.github_token.get_secret_value(),
               settings.notify_token.get_secret_value(), settings.notify_url]
    redactor = Redactor(secrets)
    store = Store(Database(settings.database_path), redactor)
    backup = Backup(store, settings, redactor)
    orchestrator = Orchestrator(store, engine, settings)
    products = product_mod.ProductStore(store.db)
    if (saved_product := products.get()):
        product_mod.adopt(settings, saved_product)  # the Owner's choice, kept in the database, wins over config
    product_list = product_mod.Products(store.db)
    product_list.migrate_from_settings(settings)  # first start after ADR 0007: the env-defined Product becomes a record
    github_for = (lambda repo: github) if github else GitHubForRepos(settings.github_token.get_secret_value())
    repos = repos or product_mod.GitHubRepositories(settings.github_token.get_secret_value())
    runner = Runner(store, engine, settings, github_for=github_for)
    notifier = Notifier(store, settings, redactor, notify_transport)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        housekeeping = {"next": 0.0}

        async def housekeeping_pass():
            """Raw-log retention every 6 hours, and the backup schedule (cheap to check, so often)."""
            import time
            now = time.monotonic()
            if now >= housekeeping["next"]:
                housekeeping["next"] = now + 30
                if now >= housekeeping.get("purge_at", 0):
                    housekeeping["purge_at"] = now + 6 * 3600
                    retention.purge(store, settings.log_retention_days)
                await backup.tick()

        async def work():
            while True:
                for step in (orchestrator.sync, runner.tick, notifier.tick, housekeeping_pass):
                    try:
                        await step()
                    except Exception:  # keep the worker alive; the next pass retries
                        pass
                await asyncio.sleep(settings.engine_poll_seconds)

        try:
            await runner.recover()
        except Exception:  # recovery is best effort; the normal passes repair the rest
            pass
        worker = asyncio.create_task(work())
        yield
        worker.cancel()

    app = FastAPI(title="Software Factory", lifespan=lifespan)
    app.state.store = store
    app.state.runner = runner
    app.state.orchestrator = orchestrator
    app.state.backup = backup

    allowed = {x.strip().lower() for x in settings.tailnet_allowed_logins.split(",") if x.strip()}

    def tailnet_login(request: Request) -> str | None:
        """Who Tailscale says is calling (it sets this header on requests it forwards), or None."""
        return request.headers.get("tailscale-user-login")

    def permitted(request: Request) -> bool:
        login = tailnet_login(request)
        return bool(login) and (not allowed or login.lower() in allowed)

    extra_origins = {x.strip().lower() for x in settings.allowed_origins.split(",") if x.strip()}

    def cross_site(request: Request) -> bool:
        """Is this a state-changing request that a page on another website could have caused?

        The browser attaches Origin (and Sec-Fetch-Site) to such requests and a page cannot forge or remove them.
        The Owner's own screens send our own origin; curl, tests and the server-side proxy send none."""
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return False
        site = request.headers.get("sec-fetch-site")
        if site and site not in ("same-origin", "none"):
            return True
        origin = request.headers.get("origin")
        if origin is None:
            return False
        host = (urlparse(origin).netloc or "").lower()
        mine = {request.headers.get(h, "").lower() for h in ("x-factory-public-host", "x-forwarded-host", "host")}
        return not host or (host not in mine and origin.lower() not in extra_origins)

    @app.middleware("http")
    async def no_cross_site_changes(request: Request, call_next):
        if cross_site(request):
            return JSONResponse({"detail": "Refused: this looks like a cross-site request."}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def only_the_tailnet(request: Request, call_next):
        """Everything except the bare health check needs a tailnet identity (and, if set, an allowed login)."""
        if settings.require_tailnet and request.url.path != "/api/health" and not permitted(request):
            return JSONResponse({"detail": "This app is only reachable over the owner's tailnet."}, status_code=403)
        return await call_next(request)

    @app.get("/api/health")
    async def health(request: Request):
        if settings.require_tailnet and not permitted(request):
            return {"status": "ok"}  # the container health check: no details for anyone outside the tailnet
        return {
            "status": "ok",
            "products": [{"id": p["id"], "repo": p["repo"], "branch": p["branch"]} for p in product_list.list()],
            "engine": {"reachable": await engine.ping()},
            "backup": backup.status(),
        }

    # Diagnostic access to the raw engine. OFF by default: these start agents with any prompt in any folder.
    def _diagnostics():
        if not settings.enable_diagnostics:
            raise HTTPException(404, "Not found")

    def _translate(exc: EngineError) -> HTTPException:
        return HTTPException(409 if isinstance(exc, EngineBusy) else 502, str(exc))

    @app.post("/api/engine/runs", status_code=201)
    async def start_run(body: StartRun):
        _diagnostics()
        try:
            return {"run_id": await engine.start_run(body.profile, body.workspace_dir, body.prompt)}
        except EngineError as exc:
            raise _translate(exc)

    @app.get("/api/engine/runs/{run_id}")
    async def get_run(run_id: str):
        _diagnostics()
        try:
            info = await engine.get_run(run_id)
            final = await engine.final_response(run_id)
        except EngineError as exc:
            raise _translate(exc)
        usage = asdict(info.usage) | {"total_tokens": info.usage.total_tokens}
        return {"run_id": run_id, "status": info.status, "usage": usage, "final_response": final}

    @app.get("/api/engine/runs/{run_id}/events")
    async def run_events(run_id: str):
        _diagnostics()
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
        _diagnostics()
        try:
            await engine.send_message(run_id, body.text, body.run)
        except EngineError as exc:
            raise _translate(exc)

    for action in ("pause", "interrupt", "resume"):
        def make(action: str):
            async def handler(run_id: str):
                _diagnostics()
                try:
                    await getattr(engine, action)(run_id)
                except EngineError as exc:
                    raise _translate(exc)
            return handler
        app.add_api_route(f"/api/engine/runs/{{run_id}}/{action}", make(action),
                          methods=["POST"], status_code=202, name=action)

    # --- features and the Orchestrator chat ------------------------------------------------
    def _feature(feature_id: int) -> dict:
        feature = store.get_feature(feature_id)
        if feature is None:
            raise HTTPException(404, "no such feature")
        return feature

    async def _send(feature_id: int, text: str) -> None:
        try:
            await orchestrator.owner_message(feature_id, text)
        except OrchestratorBusy:
            raise HTTPException(409, "The Orchestrator is still replying; wait for its answer.")
        except EngineError:
            pass  # recorded as a chat.error event; the Owner sees it in the chat

    @app.post("/api/features", status_code=201)
    async def create_feature(body: NewFeature):
        title = " ".join(body.idea.split())[:80]
        if body.product_id is None:
            live = product_list.list()
            if len(live) != 1:
                raise HTTPException(422, "Choose a Product for this Feature." if live else
                                    "Add a Product first: there is nothing to build yet.")
            product_id = live[0]["id"]
        else:
            chosen = product_list.get(body.product_id)
            if not chosen:
                raise HTTPException(404, "No such Product.")
            if chosen["archived_at"]:
                raise HTTPException(409, "That Product is archived. Choose another, or add it again.")
            product_id = chosen["id"]
        feature = store.create_feature(title, product_id)
        await _send(feature["id"], body.idea)
        return feature

    @app.get("/api/features")
    async def list_features():
        return store.list_features()

    @app.get("/api/features/{feature_id}")
    async def get_feature(feature_id: int):
        return _feature(feature_id)

    @app.get("/api/features/{feature_id}/chat")
    async def get_chat(feature_id: int):
        _feature(feature_id)
        await orchestrator.sync(feature_id)
        return {
            "messages": [
                {"id": e["id"], "ts": e["ts"], "from": e["actor"], "kind": e["kind"], "text": e["data"]["text"]}
                for e in store.list_events(feature_id, CHAT_KINDS)
            ],
            "pending": bool(store.pending_turns(feature_id)),
        }

    @app.post("/api/features/{feature_id}/messages", status_code=202)
    async def post_message(feature_id: int, body: ChatMessage):
        _feature(feature_id)
        await _send(feature_id, body.text)

    @app.get("/api/features/{feature_id}/spec")
    async def get_spec(feature_id: int):
        _feature(feature_id)
        spec = store.latest_spec(feature_id)
        if spec is None:
            raise HTTPException(404, "no spec yet")
        return spec

    def _pending_spec(feature_id: int) -> dict:
        feature, spec = _feature(feature_id), store.latest_spec(feature_id)
        if feature["step"] != "spec_review" or spec is None or spec["status"] != "pending":
            raise HTTPException(409, "There is no Spec waiting for your decision.")
        return spec

    @app.post("/api/features/{feature_id}/spec/approve")
    async def approve_spec(feature_id: int):
        spec = _pending_spec(feature_id)
        store.set_spec_status(spec["id"], "approved")
        store.add_approval(feature_id, "spec", "approved")
        store.set_step(feature_id, "tickets_drafting", "active")
        store.add_event("spec.approved", "owner", {"version": spec["version"]}, feature_id=feature_id)
        try:
            await orchestrator.spec_approved(feature_id)  # asks the Orchestrator for the Ticket set
        except (EngineError, OrchestratorBusy):
            pass  # recorded as a chat.error event; the Owner can ask it in the chat
        return store.get_feature(feature_id)

    @app.post("/api/features/{feature_id}/spec/send-back")
    async def send_back_spec(feature_id: int, body: SendBack):
        spec = _pending_spec(feature_id)
        if store.pending_turns(feature_id):  # check first so a refusal changes nothing
            raise HTTPException(409, "The Orchestrator is still replying; try again in a moment.")
        store.set_spec_status(spec["id"], "sent_back")
        store.add_approval(feature_id, "spec", "sent_back", body.reason)
        store.set_step(feature_id, "interview", "active")
        store.add_event("spec.sent_back", "owner", {"version": spec["version"], "reason": body.reason},
                        feature_id=feature_id)
        try:
            await orchestrator.spec_sent_back(feature_id, body.reason)
        except EngineError:
            pass  # recorded as a chat.error event
        return store.get_feature(feature_id)

    # --- ticket set -------------------------------------------------------------------------
    def _set_view(ts: dict) -> dict:
        planned = parse_ticket_set(ts["markdown"])
        # More tickets for a feature that already has some continue the numbering (an approved set already has).
        offset = store.max_ticket_seq(ts["feature_id"]) if ts["status"] == "pending" else min(
            (t["seq"] for t in store.list_tickets(ts["feature_id"]) if t["set_id"] == ts["id"]), default=1) - 1
        out = []
        for t in planned:
            d = asdict(t)
            d["seq"] += offset
            d["blocked_by"] = [b + offset for b in d["blocked_by"]]
            out.append(d)
        return {"id": ts["id"], "version": ts["version"], "status": ts["status"], "offset": offset, "tickets": out}

    @app.get("/api/features/{feature_id}/ticket-set")
    async def get_ticket_set(feature_id: int):
        _feature(feature_id)
        ts = store.latest_ticket_set(feature_id)
        if ts is None:
            raise HTTPException(404, "no ticket set yet")
        return _set_view(ts)

    def _pending_set(feature_id: int) -> dict:
        feature, ts = _feature(feature_id), store.latest_ticket_set(feature_id)
        if feature["step"] != "tickets_review" or ts is None or ts["status"] != "pending":
            raise HTTPException(409, "There is no Ticket set waiting for your decision.")
        return ts

    @app.post("/api/features/{feature_id}/ticket-set/approve")
    async def approve_ticket_set(feature_id: int):
        ts = _pending_set(feature_id)
        store.create_tickets(feature_id, ts["id"], parse_ticket_set(ts["markdown"]))
        store.set_ticket_set_status(ts["id"], "approved")
        store.add_approval(feature_id, "tickets", "approved")
        store.set_step(feature_id, "building", "active")
        store.add_event("tickets.approved", "owner", {"version": ts["version"]}, feature_id=feature_id)
        return store.get_feature(feature_id)

    @app.post("/api/features/{feature_id}/ticket-set/send-back")
    async def send_back_ticket_set(feature_id: int, body: SendBack):
        ts = _pending_set(feature_id)
        if store.pending_turns(feature_id):
            raise HTTPException(409, "The Orchestrator is still replying; try again in a moment.")
        store.set_ticket_set_status(ts["id"], "sent_back")
        store.add_approval(feature_id, "tickets", "sent_back", body.reason)
        store.set_step(feature_id, "tickets_drafting", "active")
        store.add_event("tickets.sent_back", "owner", {"version": ts["version"], "reason": body.reason},
                        feature_id=feature_id)
        try:
            await orchestrator.tickets_sent_back(feature_id, body.reason)
        except EngineError:
            pass
        return store.get_feature(feature_id)

    @app.post("/api/features/{feature_id}/tickets", status_code=201)
    async def add_ticket(feature_id: int, body: NewTicket):
        """The Owner adds a ticket while the feature is still being built. It takes the next number and runs
        after the tickets already planned; the whole-feature check then covers it too."""
        _feature(feature_id)
        for value, allowed, name in ((body.kind, KINDS, "kind"), (body.risk, RISKS, "risk"),
                                     (body.size, SIZES, "size"), (body.clarity, CLARITIES, "clarity")):
            if value not in allowed:
                raise HTTPException(422, f"{name} must be one of {', '.join(allowed)}.")
        known = {t["seq"] for t in store.list_tickets(feature_id)}
        if not set(body.blocked_by) <= known:
            raise HTTPException(422, f"blocked_by must be existing tickets: {sorted(known)}.")
        fields = dict(title=" ".join(body.title.split()), body=body.what_to_build.strip(),
                      acceptance=[c.strip() for c in body.acceptance if c.strip()],
                      blocked_by=sorted(set(body.blocked_by)),
                      kind=body.kind, risk=body.risk, size=body.size, clarity=body.clarity)
        try:
            return await runner.add_ticket(feature_id, fields)
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    async def _change_ticket(feature_id: int, action):
        _feature(feature_id)
        try:
            return await action
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.put("/api/features/{feature_id}/tickets/{seq}")
    async def edit_ticket(feature_id: int, seq: int, body: TicketEdit):
        changes: dict = {}
        if body.title is not None:
            changes["title"] = " ".join(body.title.split())
        if body.what_to_build is not None:
            changes["body"] = body.what_to_build.strip()
        if body.acceptance is not None:
            changes["acceptance"] = [c.strip() for c in body.acceptance if c.strip()]
        if body.blocked_by is not None:
            known = {t["seq"] for t in store.list_tickets(feature_id)} - {seq}
            if not set(body.blocked_by) <= known:
                raise HTTPException(422, f"blocked_by must be other existing tickets: {sorted(known)}.")
            changes["blocked_by"] = sorted(set(body.blocked_by))
        return await _change_ticket(feature_id, runner.edit_ticket(feature_id, seq, changes))

    @app.post("/api/features/{feature_id}/tickets/reorder")
    async def reorder_tickets(feature_id: int, body: TicketOrder):
        await _change_ticket(feature_id, runner.reorder_tickets(feature_id, body.order))
        return store.list_tickets(feature_id)

    @app.delete("/api/features/{feature_id}/tickets/{seq}")
    async def delete_ticket(feature_id: int, seq: int):
        await _change_ticket(feature_id, runner.delete_ticket(feature_id, seq))
        return store.get_feature(feature_id)

    @app.post("/api/features/{feature_id}/tickets/{seq}/retry")
    async def retry_ticket(feature_id: int, seq: int):
        feature = _feature(feature_id)
        if feature["step"] != "building" or feature["status"] != "waiting_on_me":
            raise HTTPException(409, "Nothing is stopped on this feature.")
        try:
            await runner.retry(feature_id, seq)
        except ValueError as exc:
            raise HTTPException(404, str(exc))
        return store.get_feature(feature_id)

    # --- control: pause, resume, cancel, abandon, raise a cap ------------------------------------
    async def _control(feature_id: int, action):
        _feature(feature_id)
        try:
            await action
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        except EngineError as exc:
            raise _translate(exc)
        return store.get_feature(feature_id)

    @app.post("/api/features/{feature_id}/pause")
    async def pause_feature(feature_id: int):
        return await _control(feature_id, runner.pause(feature_id))

    @app.post("/api/features/{feature_id}/resume")
    async def resume_feature(feature_id: int):
        return await _control(feature_id, runner.resume(feature_id))

    @app.post("/api/features/{feature_id}/abandon")
    async def abandon_feature(feature_id: int, body: Abandon):
        return await _control(feature_id, runner.abandon(feature_id, body.reason))

    @app.post("/api/features/{feature_id}/tickets/{seq}/cancel")
    async def cancel_ticket(feature_id: int, seq: int):
        return await _control(feature_id, runner.cancel_ticket(feature_id, seq))

    @app.post("/api/features/{feature_id}/caps/raise")
    async def raise_cap(feature_id: int):
        return await _control(feature_id, runner.raise_cap(feature_id))

    @app.put("/api/features/{feature_id}/tickets/{seq}/route")
    async def set_route(feature_id: int, seq: int, body: RouteOverride):
        ticket = _ticket_by_seq(feature_id, seq)
        if ticket["stage"] == "completed":
            raise HTTPException(409, "This ticket is already completed.")
        store.set_route_override(ticket["id"], body.profile.value if body.profile else None,
                                 body.reason or None)
        store.add_event("ticket.route_override", "owner",
                        {"profile": body.profile.value if body.profile else None, "reason": body.reason},
                        feature_id=feature_id, ticket_id=ticket["id"])
        applies = ("when the ticket starts" if ticket["stage"] == "todo"
                   else "if the ticket is retried or escalated; the running agent is not changed")
        return {"profile": body.profile.value if body.profile else None, "applies": applies}

    @app.get("/api/features/{feature_id}/tickets")
    async def list_tickets(feature_id: int, system: bool = False):
        _feature(feature_id)
        return store.list_tickets(feature_id, include_system=system)

    # --- proof ---------------------------------------------------------------------------------
    def _ticket_by_seq(feature_id: int, seq: int) -> dict:
        _feature(feature_id)
        ticket = next((t for t in store.list_tickets(feature_id, include_system=True) if t["seq"] == seq), None)
        if ticket is None:
            raise HTTPException(404, "no such ticket")
        return ticket

    @app.get("/api/features/{feature_id}/tickets/{seq}/proof")
    async def get_proof(feature_id: int, seq: int):
        ticket = _ticket_by_seq(feature_id, seq)
        preview = store.latest_preview(ticket["id"])
        verdicts = [e for e in store.list_events(feature_id, ("ticket.verified",)) if e["ticket_id"] == ticket["id"]]
        return {
            "ticket": {"seq": ticket["seq"], "title": ticket["title"], "stage": ticket["stage"]},
            "preview": preview and {
                "status": preview["status"], "port": preview["port"],
                "url": settings.preview_public_url_template.format(port=preview["port"])},
            "verdict": verdicts[-1]["data"] if verdicts else None,
            "items": [{"id": p["id"], "kind": p["kind"], "name": p["name"], "url": f"/api/proof/{p['id']}/file"}
                      for p in store.list_proofs(ticket["id"])],
        }

    @app.get("/api/features/{feature_id}/tickets/{seq}/activity")
    async def ticket_activity(feature_id: int, seq: int):
        return await views.activity(store, engine, _ticket_by_seq(feature_id, seq))

    @app.get("/api/features/{feature_id}/tickets/{seq}/changes")
    async def ticket_changes(feature_id: int, seq: int):
        ticket = _ticket_by_seq(feature_id, seq)
        return await views.changes(store, ticket, runner._ticket_dir(feature_id, seq))

    @app.get("/api/features/{feature_id}/tickets/{seq}/stats")
    async def ticket_stats(feature_id: int, seq: int):
        return views.stats(store, _ticket_by_seq(feature_id, seq))

    @app.get("/api/features/{feature_id}/tickets/{seq}/logs")
    async def ticket_logs(feature_id: int, seq: int):
        return await views.logs(store, engine, _ticket_by_seq(feature_id, seq))

    @app.get("/api/proof/{proof_id}/file")
    async def get_proof_file(proof_id: int):
        proof = store.get_proof(proof_id)
        root = os.path.realpath(settings.workspaces_dir)
        path = os.path.realpath(proof["path"]) if proof else ""
        if proof and proof.get("purged_at"):
            raise HTTPException(410, f"This raw log was removed after the {settings.log_retention_days}-day retention period.")
        if not proof or not path.startswith(root + os.sep) or not os.path.isfile(path):
            raise HTTPException(404, "no such proof file")
        if proof.get("purged_at"):
            raise HTTPException(410, f"This raw log was removed after the {settings.log_retention_days}-day retention period.")
        if proof["kind"] == "screenshot":
            return FileResponse(path)
        with open(path, errors="replace") as f:  # text proof is redacted again on the way out
            return PlainTextResponse(store.redact(f.read()))

    # --- the pull request ---------------------------------------------------------------------------
    @app.get("/api/features/{feature_id}/pr")
    async def get_pr(feature_id: int):
        feature = _feature(feature_id)
        return await views.pr_summary(store, runner, settings, feature)

    @app.get("/api/features/{feature_id}/pr/feedback")
    async def get_pr_feedback(feature_id: int):
        """CI checks and review comments, read from GitHub now. The screen still loads if GitHub does not answer."""
        feature = _feature(feature_id)
        pr = store.get_pr(feature_id)
        if pr is None:
            return {"checks": [], "comments": [], "error": None}
        got = await feedback.fetch(runner, runner.github_for(feature["id"]), feature, pr["number"])
        return {"checks": feedback.checks_view(got["checks"], store.redact),
                "comments": feedback.comments_view(got["comments"], store.redact), "error": got["error"]}

    class FeedbackItem(BaseModel):
        item: str = Field(min_length=1, max_length=40)  # "check-<id>" or "<review|inline|issue>-<id>"

    @app.post("/api/features/{feature_id}/pr/feedback-ticket", status_code=201)
    async def feedback_ticket(feature_id: int, body: FeedbackItem):
        """Turn one failing check or one comment into a ticket. The text is read from GitHub again here, never taken
        from the browser, so a ticket always says what GitHub says."""
        feature = _feature(feature_id)
        pr = store.get_pr(feature_id)
        if feature["step"] != "pr_review" or pr is None:
            raise HTTPException(409, "There is no pull request waiting for your decision.")
        got = await feedback.fetch(runner, runner.github_for(feature["id"]), feature, pr["number"])
        if got["error"]:
            raise HTTPException(502, got["error"])
        check = next((c for c in got["checks"] if feedback.check_key(c) == body.item), None)
        comment = next((c for c in got["comments"] if feedback.comment_key(c) == body.item), None)
        if check is not None:
            if feedback.check_state(check) != "failing":
                raise HTTPException(409, "That check is not failing.")
            fields = feedback.ticket_from_check(check, store.redact)
        elif comment is not None:
            fields = feedback.ticket_from_comment(comment, store.redact)
        else:
            raise HTTPException(404, "GitHub no longer lists that check or comment.")
        fields.update(blocked_by=[], kind="code", risk="none", size="medium", clarity="unclear")
        try:
            return await runner.add_feedback_ticket(feature_id, fields, body.item)
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.post("/api/features/{feature_id}/pr/approve")
    async def approve_pr(feature_id: int):
        _feature(feature_id)
        try:
            await runner.approve_pr(feature_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        except GitHubError as exc:
            raise HTTPException(502, str(exc))
        return store.get_feature(feature_id)

    @app.post("/api/features/{feature_id}/pr/send-back")
    async def send_back_pr(feature_id: int, body: SendBack):
        feature = _feature(feature_id)
        if feature["step"] == "pr_review" and store.pending_turns(feature_id):
            raise HTTPException(409, "The Orchestrator is still replying; try again in a moment.")

        async def relay(fid, reason):
            try:
                await orchestrator.pr_sent_back(fid, reason)
            except (EngineError, OrchestratorBusy):
                pass  # recorded as a chat.error event

        try:
            await runner.send_back_pr(feature_id, body.reason, relay)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return store.get_feature(feature_id)

    @app.post("/api/features/{feature_id}/pr/preview")
    async def restart_pr_preview(feature_id: int):
        feature = _feature(feature_id)
        if feature["step"] != "pr_review":
            raise HTTPException(409, "There is no pull request under review.")
        try:
            await runner.ensure_review_preview(feature)
        except EngineError as exc:
            raise _translate(exc)
        return await views.pr_summary(store, runner, settings, feature)

    @app.post("/api/features/{feature_id}/pr/retry-publish")
    async def retry_publish(feature_id: int):
        return await _control(feature_id, runner.retry_publish(feature_id))

    @app.post("/api/features/{feature_id}/replan")
    async def replan(feature_id: int):
        feature = _feature(feature_id)
        att = feature["attention"]
        if store.pending_turns(feature_id):
            raise HTTPException(409, "The Orchestrator is still replying; try again in a moment.")

        async def relay(fid, message):
            try:
                await orchestrator.feature_check_failed(fid, message)
            except (EngineError, OrchestratorBusy):
                pass

        try:
            await runner.replan(feature_id, relay)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return store.get_feature(feature_id)

    # --- how many tickets run at once, across every Product (ADR 0007) -----------------------------------
    @app.get("/api/settings/parallel")
    async def get_parallel_limit():
        return {"max_running_tickets": runner.max_running_tickets()}

    @app.put("/api/settings/parallel")
    async def set_parallel_limit(body: ParallelLimit):
        store.set_setting("max_running_tickets", str(body.max_running_tickets))
        store.add_event("settings.parallel_changed", "owner", {"max_running_tickets": body.max_running_tickets})
        return {"max_running_tickets": runner.max_running_tickets()}

    # --- the Products (ADR 0007) ---------------------------------------------------------------------
    _PRODUCT_STATUS = {"invalid": 400, "missing": 404, "duplicate": 409, "in_use": 409}

    def _product_error(exc: product_mod.ProductError) -> HTTPException:
        return HTTPException(_PRODUCT_STATUS.get(exc.kind, 400), str(exc))

    @app.get("/api/products")
    async def list_products(include_archived: bool = False):
        return product_list.list(include_archived)

    @app.post("/api/products", status_code=201)
    async def add_product(body: NewProduct):
        try:
            made = product_list.create(**body.model_dump())
        except product_mod.ProductError as exc:
            raise _product_error(exc)
        store.add_event("product.added", "owner", {"repo": made["repo"], "product_id": made["id"]})
        return made

    @app.get("/api/products/{product_id}")
    async def get_product_by_id(product_id: int):
        found = product_list.get(product_id)
        if not found:
            raise HTTPException(404, "No such Product.")
        return found

    @app.patch("/api/products/{product_id}")
    async def edit_product(product_id: int, body: ProductEdit):
        try:
            return product_list.update(product_id, body.model_dump(exclude_none=True))
        except product_mod.ProductError as exc:
            raise _product_error(exc)

    @app.post("/api/products/{product_id}/archive")
    async def archive_product(product_id: int):
        try:
            made = product_list.archive(product_id)
        except product_mod.ProductError as exc:
            raise _product_error(exc)
        store.add_event("product.archived", "owner", {"repo": made["repo"], "product_id": made["id"]})
        return made

    @app.get("/api/github/repositories")
    async def list_github_repositories():
        try:
            return await repos.list_repositories()
        except product_mod.RepoError as exc:
            raise HTTPException({"no_permission": 403, "no_token": 400}.get(exc.kind, 502), str(exc))

    @app.post("/api/products/inspect")
    async def inspect_repository(body: InspectRepository):
        """Look at an existing repository before adding it: does the branch have a commit, and which commands fit."""
        try:
            return await product_mod.inspect_repository(repos, body.repo, body.branch)
        except product_mod.ProductError as exc:
            raise _product_error(exc)
        except product_mod.RepoError as exc:
            raise HTTPException({"no_permission": 403, "no_token": 400, "not_found": 404}.get(exc.kind, 502), str(exc))

    @app.post("/api/products/new-repository", status_code=201)
    async def create_product_repository(body: CreateRepository):
        """Create a new GitHub repository with a first commit and add it as a Product, next to the others."""
        try:
            name = product_mod.check_name(body.name)
            files = product_mod.check_files(body.starter_files)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if body.stack not in product_mod.STACKS:
            raise HTTPException(400, f"Stack must be one of: {', '.join(product_mod.STACKS)}.")
        try:
            made = await product_mod.create_product(repos, name, body.private, body.description, files)
        except product_mod.RepoError as exc:
            raise HTTPException({"no_permission": 403, "name_taken": 409, "no_token": 400}.get(exc.kind, 502), str(exc))
        try:
            added = product_list.create(made["full_name"], branch=made["default_branch"], clone_url=made["clone_url"],
                                        private=made["private"], pull_requests=body.pull_requests,
                                        **product_mod.STACKS[body.stack])
        except product_mod.ProductError as exc:
            raise _product_error(exc)
        store.add_event("product.created", "owner", {"repo": made["full_name"], "private": made["private"],
                                                     "product_id": added["id"]})
        return added

    # --- importing ticket files ---------------------------------------------------------------------
    @app.post("/api/import/tickets")
    async def import_tickets(body: ImportRequest):
        try:
            return importer.import_folder(store, settings.import_root, body.folder, body.title)
        except importer.ImportError_ as exc:
            raise HTTPException(400, str(exc))

    @app.post("/api/features/{feature_id}/start")
    async def start_imported(feature_id: int):
        return await _control(feature_id, runner.start_imported(feature_id))

    # --- backups ---------------------------------------------------------------------------------
    @app.get("/api/backups")
    async def list_backups():
        return {"status": backup.status(), "backups": store.list_backups()}

    @app.post("/api/backups/run", status_code=202)
    async def run_backup_now():
        try:
            result = await backup.run("manual")
        except BackupError as exc:
            raise HTTPException(409 if not backup.configured() else 502, str(exc))
        except Exception as exc:
            raise HTTPException(502, f"The backup failed: {exc}")
        return result

    @app.get("/api/needs-you")
    async def needs_you():
        kinds = {"spec_review": "spec", "tickets_review": "tickets", "pr_review": "pr"}
        return [{"feature_id": f["id"], "title": f["title"], "kind": kinds.get(f["step"], "attention"),
                 "step": f["step"], "summary": (f["attention"] or {}).get("message", ""),
                 "attention": (f["attention"] or {}).get("kind")} for f in store.features_waiting()]

    @app.get("/api/features/{feature_id}/runs")
    async def get_runs(feature_id: int):
        _feature(feature_id)
        return [dict(r) for r in store.db.query(
            "SELECT * FROM agent_runs WHERE feature_id=? ORDER BY id", (feature_id,))]

    @app.get("/api/features/{feature_id}/events")
    async def get_events(feature_id: int):
        _feature(feature_id)
        return store.list_events(feature_id)

    return app
