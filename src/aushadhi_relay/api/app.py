"""The HTTP API. Humans act through here; the acting identity always comes from the token.

Agents never use this API: they call `CaseService` directly with an AGENT actor, and the
machine refuses any decision from them. The API has no endpoint that lets a caller choose
who they are.
"""

import asyncio
import contextlib
import hmac
import logging
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from aushadhi_relay.agents.driver import AgentModels
from aushadhi_relay.agents.factory import build_hooks
from aushadhi_relay.api.accounts import install as install_accounts
from aushadhi_relay.api.guards import GuardMiddleware, LoginGuard, SlidingWindow
from aushadhi_relay.api.validation import Payload, Reason, ShortId
from aushadhi_relay.auth import Grants, InvalidToken, User, issue_token, load_users, verify_token
from aushadhi_relay.cases import (
    TRANSITIONS,
    Action,
    ActorKind,
    Case,
    CaseEvent,
    CaseState,
    GuardFailed,
    IllegalTransition,
    NotAuthorised,
    available_actions,
)
from aushadhi_relay.cases.deadlines import deadline_for
from aushadhi_relay.cases.reporting import as_dict, build_report
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.chat.dispatcher import chat_observer
from aushadhi_relay.chat.model import ChatMessage, MessageStatus
from aushadhi_relay.config import Settings
from aushadhi_relay.core.availability import district_availability
from aushadhi_relay.db.case_store import CaseNotFound, ConcurrentUpdate
from aushadhi_relay.db.chat_store import ChatStore, MessageNotFound
from aushadhi_relay.db.health import check_database
from aushadhi_relay.db.inputs import UnknownReference, load_case_inputs
from aushadhi_relay.db.models import LlmCallRow
from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.domain import Facility, Medicine, Role
from aushadhi_relay.observability import build_tracer, tracing_context
from aushadhi_relay.policy import Policy, load_policy

Clock = Callable[[], datetime]


class LoginBody(BaseModel):
    user_id: ShortId
    password: Annotated[str, StringConstraints(max_length=256)] | None = None


class DetectBody(BaseModel):
    recipient_id: ShortId
    medicine_id: ShortId


class ActionBody(BaseModel):
    action: Action
    reason: Reason = ""
    payload: Payload = Field(default_factory=dict)


class ReplyBody(BaseModel):
    choice: ShortId
    quantity: int | None = Field(default=None, ge=0)


class CaseView(BaseModel):
    case: Case
    my_actions: list[Action]
    plan: dict[str, Any] | None = None
    events: list[CaseEvent] | None = None
    # latest agent commentary by kind: investigation, plan_choice, briefing, agent_fallback
    insights: dict[str, dict[str, Any]] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)  # model calls made for this case
    # who the case is waiting on and until when; overdue ones have been reminded (D-048)
    waiting_on: dict[str, Any] | None = None


def create_app(
    engine: Engine,
    settings: Settings,
    *,
    policy: Policy | None = None,
    clock: Clock | None = None,
    http: Callable[[], httpx.Client] | None = None,
) -> FastAPI:
    problems = settings.production_problems()
    if problems:
        raise RuntimeError("unsafe production settings: " + "; ".join(problems))
    policy = policy or load_policy()
    users = load_users()
    factory = sessionmaker(engine, expire_on_commit=False)
    if settings.secret_key is not None:
        secret = settings.secret_key.get_secret_value().encode()
    elif settings.demo_mode:
        secret = b"development-only-secret"  # demo personas carry no real authority
    else:
        raise RuntimeError("SECRET_KEY must be set when DEMO_MODE is off")
    if (
        settings.password_login_enabled
        and not settings.demo_mode
        and settings.demo_password is None
    ):
        raise RuntimeError("DEMO_PASSWORD must be set when DEMO_MODE is off")
    if settings.google_enabled and settings.secret_key is None:
        raise RuntimeError("SECRET_KEY must be set for Google sign-in")

    def now() -> datetime:
        if clock is not None:
            return clock()
        return settings.simulated_now or datetime.now(UTC)

    production = settings.environment == "production"
    log = logging.getLogger("aushadhi.sweep")

    def run_sweep() -> dict[str, Any]:
        with factory() as session:
            try:
                report = service(session).sweep(now())
                session.commit()
            except Exception:
                session.rollback()
                raise
        return {
            "checked": report.checked,
            "reminded": report.reminded,
            "advanced": report.advanced,
            "invalidated": report.invalidated,
            "reopened": report.reopened,
            "errors": report.errors,
        }

    async def sweep_forever(every: int) -> None:
        while True:
            await asyncio.sleep(every)
            try:
                result = await asyncio.to_thread(run_sweep)
                if result["reminded"] or result["errors"] or result["invalidated"]:
                    log.info("sweep: %s", result)
            except Exception:  # the watchdog must outlive any single failure
                log.exception("sweep failed")

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        task = None
        if settings.sweep_interval_seconds > 0:
            task = asyncio.create_task(sweep_forever(settings.sweep_interval_seconds))
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            if settings.langfuse_enabled:  # bounded: an unreachable Langfuse cannot hold us up
                await asyncio.to_thread(build_tracer(settings).flush, 5.0)

    app = FastAPI(
        lifespan=lifespan,
        title="Aushadhi Relay",
        description="Decision support for medicine shortages. Synthetic data only.",
        version="0.1.0",
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )
    app.add_middleware(GuardMiddleware, settings=settings, limiter=SlidingWindow())
    login_guard = LoginGuard(settings)

    # ------------------------------------------------------------------ dependencies
    def get_session() -> Iterator[Session]:
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    SessionDep = Annotated[Session, Depends(get_session)]

    def current_user(
        request: Request, authorization: Annotated[str | None, Header()] = None
    ) -> User:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "sign in first")
        try:
            user_id = verify_token(secret, authorization[7:].strip(), now())
        except InvalidToken as exc:
            raise HTTPException(401, f"invalid session: {exc}") from exc
        user = users.get(user_id)
        if user is None and settings.google_enabled:
            with factory() as session:  # a person who was switched off loses access at once
                user = Grants(session).active_user(user_id)
        if user is None:
            raise HTTPException(401, "unknown user")
        request.state.user_id = user.id
        return user

    UserDep = Annotated[User, Depends(current_user)]

    def service(session: Session) -> CaseService:
        return CaseService(
            session,
            policy,
            observers=[chat_observer(session)],
            hooks=build_hooks(settings, session, now),
            tracing=tracing_context(settings, tags=("source:api",)),
        )

    def view(svc: CaseService, case: Case, user: User, *, full: bool = False) -> CaseView:
        all_events = svc.store.events(case.case_id)
        plan_event = next((e for e in reversed(all_events) if e.action is Action.SUBMIT_PLAN), None)
        insights: dict[str, dict[str, Any]] = {}
        for e in all_events:
            if e.action is Action.ANNOTATE:
                insights[str(e.payload["kind"])] = {**e.payload, "by": e.actor.id, "at": e.at}
        waiting = deadline_for(case, all_events, policy)
        waiting_on = None
        if waiting is not None:
            at = now()
            waiting_on = {
                "kind": waiting.kind.value,
                "scope": waiting.scope.value,
                "role": waiting.role.value if waiting.role else None,
                "what": waiting.what,
                "since": waiting.since,
                "due_at": waiting.due_at,
                "overdue": waiting.overdue(at),
                "level": waiting.level(at, policy),
            }
        return CaseView(
            waiting_on=waiting_on,
            case=case,
            my_actions=human_actions(case, user),
            plan=plan_event.payload if plan_event else None,
            events=all_events if full else None,
            insights=insights,
            usage=ai_usage(svc, case.case_id) if full else {},
        )

    def ai_usage(svc: CaseService, case_id: str) -> dict[str, Any]:
        row = svc.session.execute(
            select(
                func.count(LlmCallRow.id),
                func.coalesce(func.sum(LlmCallRow.prompt_tokens + LlmCallRow.completion_tokens), 0),
                func.coalesce(func.sum(LlmCallRow.cost_usd), 0.0),
                func.count(LlmCallRow.id).filter(LlmCallRow.cached.is_(True)),
            ).where(LlmCallRow.case_id == case_id)
        ).one()
        return {
            "calls": row[0],
            "tokens": int(row[1]),
            "cost_usd": float(row[2]),
            "replayed": row[3],
        }

    def human_actions(case: Case, user: User) -> list[Action]:
        return [
            a
            for a in available_actions(case, user.as_actor())
            if ActorKind.HUMAN in TRANSITIONS[(case.state, a)].kinds
        ]

    # ------------------------------------------------------------------ errors
    @app.exception_handler(NotAuthorised)
    def _forbidden(_: Any, exc: NotAuthorised) -> Any:
        return _problem(403, str(exc))

    @app.exception_handler(IllegalTransition)
    def _conflict(_: Any, exc: IllegalTransition) -> Any:
        return _problem(409, str(exc))

    @app.exception_handler(ConcurrentUpdate)
    def _concurrent(_: Any, exc: ConcurrentUpdate) -> Any:
        return _problem(409, "the case changed while you were working; reload and retry")

    @app.exception_handler(GuardFailed)
    def _unprocessable(_: Any, exc: GuardFailed) -> Any:
        return _problem(422, str(exc))

    @app.exception_handler(MessageNotFound)
    def _no_message(_: Any, exc: MessageNotFound) -> Any:
        return _problem(404, f"no such message: {exc}")

    @app.exception_handler(UnknownReference)
    def _unknown_reference(_: Any, exc: UnknownReference) -> Any:
        return _problem(404, "unknown facility or medicine")

    @app.exception_handler(RequestValidationError)
    def _invalid(_: Any, exc: RequestValidationError) -> Any:
        # Never echo the input back: it may hold characters that cannot be encoded in a reply.
        problems = [
            {"loc": [str(x) for x in e["loc"]], "msg": str(e["msg"])[:200], "type": e["type"]}
            for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": problems})

    @app.exception_handler(CaseNotFound)
    def _missing(_: Any, exc: CaseNotFound) -> Any:
        return _problem(404, f"no such case: {exc}")

    static_dir = Path(__file__).resolve().parent.parent / "web" / "static"
    app.mount("/ui", StaticFiles(directory=static_dir, html=True), name="ui")

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/ui/")

    # ------------------------------------------------------------------ open endpoints
    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        """Liveness: the process is up and answering. Says nothing about the database."""
        return {"status": "alive"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> Any:
        """Readiness: the database answers and its schema is the one this code expects."""
        ready, details = check_database(engine)
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ready" if ready else "not_ready", **details},
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "build": settings.build_sha,
            "demo_mode": settings.demo_mode,
            "policy": {
                "id": policy.policy_id,
                "version": policy.version,
                "provenance": "synthetic",
            },
            "data": "synthetic",
            "agents": {
                "enabled": settings.agents_enabled,
                "mode": settings.llm_mode,
                "models": AgentModels().order() if settings.agents_enabled else [],
            },
        }

    @app.get("/auth/personas")
    def personas() -> list[User]:
        if not settings.demo_mode:
            raise HTTPException(404, "not available")
        return list(users.values())

    @app.post("/auth/login")
    def login(body: LoginBody, request: Request) -> Any:
        if not settings.password_login_enabled:
            raise HTTPException(404, "password sign-in is switched off; use Google")
        ip = request.state.client_ip
        wait = login_guard.retry_after(ip, body.user_id)
        if wait:
            return JSONResponse(
                status_code=429,
                content={"detail": "too many failed sign-ins; wait and try again"},
                headers={"Retry-After": str(int(wait))},
            )
        user = users.get(body.user_id)
        if user is None:
            login_guard.failed(ip, body.user_id)
            raise HTTPException(401, "unknown user")
        if not settings.demo_mode:
            expected = settings.demo_password.get_secret_value() if settings.demo_password else ""
            # Compare bytes: str comparison raises on non-ASCII input, which would be a 500.
            offered = (body.password or "").encode()
            if not body.password or not hmac.compare_digest(offered, expected.encode()):
                login_guard.failed(ip, body.user_id)
                raise HTTPException(401, "wrong password")
            login_guard.succeeded(ip, body.user_id)
        ttl = timedelta(minutes=settings.token_ttl_minutes)
        return {"token": issue_token(secret, user.id, now(), ttl), "user": user}

    install_accounts(
        app,
        settings=settings,
        secret=secret,
        now=now,
        factory=factory,
        current_user=current_user,
        http=http,
    )

    # ------------------------------------------------------------------ signed-in endpoints
    @app.get("/auth/me")
    def me(user: UserDep) -> User:
        return user

    @app.get("/facilities")
    def facilities(user: UserDep, session: SessionDep) -> list[Facility]:
        return InventoryRepository(session).list_facilities()

    @app.get("/medicines")
    def medicines(user: UserDep, session: SessionDep) -> list[Medicine]:
        return InventoryRepository(session).list_medicines()

    @app.get("/cases")
    def list_cases(
        user: UserDep, session: SessionDep, live: bool = False, state: CaseState | None = None
    ) -> list[CaseView]:
        svc = service(session)
        cases = svc.store.list_cases([state] if state else None, live_only=live)
        return [view(svc, c, user) for c in cases]

    @app.get("/stats")
    def stats(user: UserDep, session: SessionDep) -> dict[str, Any]:
        """Counts for the overview page. Read-only and cheap."""
        svc = service(session)
        cases = svc.store.list_cases()
        by_state: dict[str, int] = {}
        by_urgency: dict[str, int] = {}
        for c in cases:
            by_state[c.state.value] = by_state.get(c.state.value, 0) + 1
            if not c.is_terminal and c.urgency:
                by_urgency[c.urgency.value] = by_urgency.get(c.urgency.value, 0) + 1
        calls = session.execute(
            select(
                func.count(LlmCallRow.id),
                func.coalesce(func.sum(LlmCallRow.cost_usd), 0.0),
                func.count(LlmCallRow.id).filter(LlmCallRow.cached.is_(True)),
                func.count(LlmCallRow.id).filter(LlmCallRow.ok.is_(False)),
            )
        ).one()
        return {
            "cases": len(cases),
            "live": sum(not c.is_terminal for c in cases),
            "by_state": by_state,
            "live_by_urgency": by_urgency,
            "ai": {
                "calls": calls[0],
                "cost_usd": float(calls[1]),
                "replayed": calls[2],
                "failed": calls[3],
            },
        }

    @app.get("/availability")
    def availability(user: UserDep, session: SessionDep, medicine_id: ShortId) -> dict[str, Any]:
        """Where one medicine is, facility by facility, on the same rules the planner uses."""
        repo = InventoryRepository(session)
        facilities = repo.list_facilities()
        anchor = next((f for f in facilities if f.type.value == "warehouse"), None) or facilities[0]
        inputs = load_case_inputs(session, anchor.id, medicine_id, now())
        rows = district_availability(inputs, policy)
        return {
            "medicine_id": medicine_id,
            "as_of": now(),
            "rows": [r.__dict__ | {"facility_type": r.facility_type.value} for r in rows],
        }

    @app.get("/reports/recurring")
    def recurring(user: UserDep, session: SessionDep, days: int = 90) -> dict[str, Any]:
        """Repeat shortages and how the district handled them. Managers and officers only."""
        if user.role is Role.FACILITY_INCHARGE:
            raise HTTPException(403, "this report is for managers and officers")
        if not 1 <= days <= 3650:
            raise HTTPException(422, "days must be between 1 and 3650")
        svc = service(session)
        items = [(c, svc.store.events(c.case_id)) for c in svc.store.list_cases()]
        return as_dict(build_report(items, now(), policy, days))

    @app.post("/sweep")
    def sweep(user: UserDep) -> dict[str, Any]:
        """Run the watchdog now (the district officer's button; the same code the timer runs)."""
        if user.role is not Role.DISTRICT_OFFICER:
            raise HTTPException(403, "only the district officer can run the sweep")
        return run_sweep()

    @app.get("/inbox")
    def inbox(user: UserDep, session: SessionDep) -> list[CaseView]:
        """Live cases waiting for something this person is allowed to do."""
        svc = service(session)
        out = [view(svc, c, user) for c in svc.store.list_cases(live_only=True)]
        return [v for v in out if v.my_actions]

    @app.get("/cases/{case_id}")
    def get_case(case_id: str, user: UserDep, session: SessionDep) -> CaseView:
        svc = service(session)
        return view(svc, svc.store.get(case_id), user, full=True)

    @app.post("/cases/detect")
    def detect(body: DetectBody, user: UserDep, session: SessionDep) -> CaseView | dict[str, Any]:
        if user.role is not Role.DISTRICT_OFFICER and user.facility_id != body.recipient_id:
            raise HTTPException(403, "you can report shortages only for your own facility")
        svc = service(session)
        case = svc.detect(body.recipient_id, body.medicine_id, now(), user.as_actor())
        if case is None:
            return {"case": None, "message": "no shortage on the current evidence"}
        return view(svc, svc.advance(case.case_id, now()), user, full=True)

    @app.post("/cases/{case_id}/actions")
    def act(case_id: str, body: ActionBody, user: UserDep, session: SessionDep) -> CaseView:
        svc = service(session)
        case = svc.store.get(case_id)
        rule = TRANSITIONS.get((case.state, body.action))
        if rule is not None and ActorKind.HUMAN not in rule.kinds:
            raise HTTPException(403, f"'{body.action.value}' is an automatic step, not a human one")
        actor = user.as_actor()
        if body.action is Action.CONFIRM_RECEIPT:
            lines = body.payload.get("lines")
            if not isinstance(lines, list):
                raise GuardFailed("a receipt needs a list of lines")
            svc.act(
                case_id,
                Action.CONFIRM_RECEIPT,
                actor,
                now(),
                reason=body.reason,
                payload={"lines": lines, "received_qty": _sum(lines)},
            )
            updated = svc.advance(case_id, now())
        else:
            svc.act(case_id, body.action, actor, now(), reason=body.reason, payload=body.payload)
            updated = svc.advance(case_id, now())
        return view(svc, updated, user, full=True)

    # ------------------------------------------------------------------ Field Chat
    @app.get("/chat")
    def chat(user: UserDep, session: SessionDep) -> list[ChatMessage]:
        return ChatStore(session).for_user(user.role, user.facility_id)

    @app.post("/chat/{message_id}/reply")
    def chat_reply(
        message_id: int, body: ReplyBody, user: UserDep, session: SessionDep
    ) -> CaseView:
        """A quick reply is just another way to press a button: same identity, same gate."""
        chats = ChatStore(session)
        message = chats.get(message_id)
        addressed = user.role is Role.DISTRICT_OFFICER or (
            message.to_role is user.role and message.to_facility_id in (None, user.facility_id)
        )
        if not addressed:
            raise HTTPException(403, "this message was not sent to you")
        if message.status is not MessageStatus.OPEN:
            raise HTTPException(
                409, f"this question is {message.status.value}; it can't be answered"
            )
        choice = next((c for c in message.choices if c.id == body.choice), None)
        if choice is None:
            raise HTTPException(422, "unknown choice")
        if choice.needs_quantity and body.quantity is None:
            raise HTTPException(422, "this reply needs a number")
        svc = service(session)
        actor, at = user.as_actor(), now()
        chats.mark_answered(
            message_id, user.id, at, choice.id, body.quantity
        )  # before the case moves
        if choice.action is Action.CONFIRM_RECEIPT:
            lines = (
                [{"batch_no": "unspecified", "quantity": body.quantity}]
                if choice.needs_quantity
                else choice.payload["lines"]
            )
            svc.confirm_receipt(message.case_id, actor, lines, at)
            updated = svc.store.get(message.case_id)
        else:
            svc.act(message.case_id, choice.action, actor, at, reason=choice.reason_en)
            updated = svc.advance(message.case_id, at)
        return view(svc, updated, user, full=True)

    return app


def _sum(lines: list[Any]) -> int:
    total = 0
    for ln in lines:
        q = ln.get("quantity") if isinstance(ln, dict) else None
        if not isinstance(q, int) or isinstance(q, bool):
            raise GuardFailed("receipt quantities must be integers")
        total += q
    return total


def _problem(status: int, detail: str) -> Any:
    return JSONResponse(status_code=status, content={"detail": detail})


__all__ = ["create_app"]
