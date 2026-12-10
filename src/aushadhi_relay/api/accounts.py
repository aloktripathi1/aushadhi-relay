"""Who is signed in and who may sign in: Google OpenID Connect and the admin allow-list (D-051).

Google answers "who is this?". The allow-list in our database answers "may they come in, and as
what?". A person with no grant is told so and gets nothing, whatever Google says.
"""

import hashlib
import hmac
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session, sessionmaker

from aushadhi_relay.auth import Grant, GrantError, Grants, User, issue_token
from aushadhi_relay.auth import google as g
from aushadhi_relay.config import Settings
from aushadhi_relay.domain import Role

log = logging.getLogger("aushadhi.auth")

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class GrantBody(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)]
    name: Text = ""
    role: Role
    facility_id: Annotated[str, StringConstraints(max_length=64)] | None = None
    active: bool = True


def _who(email: str) -> str:
    return hashlib.sha256(email.encode()).hexdigest()[:10]


def install(
    app: FastAPI,
    *,
    settings: Settings,
    secret: bytes,
    now: Callable[[], datetime],
    factory: sessionmaker[Session],
    current_user: Callable[..., User],
    http: Callable[[], httpx.Client] | None = None,
) -> None:
    secure = settings.public_base_url.startswith("https://")
    client = http or (lambda: httpx.Client())
    UserDep = Annotated[User, Depends(current_user)]

    @app.get("/auth/config")
    def auth_config() -> dict[str, bool]:
        """What the sign-in screen may offer. Public: it reveals no secret."""
        return {
            "demo": settings.demo_mode,
            "google": settings.google_enabled,
            "password": settings.password_login_enabled and not settings.demo_mode,
        }

    def land(fragment: str, *, clear: bool = True) -> Response:
        resp = RedirectResponse(f"/ui/#{fragment}", status_code=303)
        if clear:
            resp.delete_cookie(g.FLOW_COOKIE, path="/auth/google")
        return resp

    @app.get("/auth/google/start")
    def google_start() -> Response:
        if not settings.google_enabled:
            raise HTTPException(404, "Google sign-in is not set up")
        flow = g.new_flow()
        resp = RedirectResponse(
            g.authorize_url(settings.google_client_id, settings.public_base_url, flow),
            status_code=303,
        )
        resp.set_cookie(
            g.FLOW_COOKIE,
            g.seal_flow(secret, flow, now()),
            max_age=g.FLOW_SECONDS,
            path="/auth/google",
            httponly=True,
            secure=secure,
            samesite="lax",  # Google returns the browser by a top-level GET
        )
        return resp

    @app.get("/auth/google/callback")
    def google_callback(
        request: Request,
        code: Annotated[str | None, Field(max_length=2048)] = None,
        state: Annotated[str | None, Field(max_length=256)] = None,
        error: Annotated[str | None, Field(max_length=64)] = None,
    ) -> Response:
        if not settings.google_enabled or settings.google_client_secret is None:
            raise HTTPException(404, "Google sign-in is not set up")
        try:
            if error:
                raise g.GoogleSignInError(
                    "google_denied" if error == "access_denied" else "google_error"
                )
            if not code or not state:
                raise g.GoogleSignInError("bad_request", "missing code or state")
            flow = g.open_flow(secret, request.cookies.get(g.FLOW_COOKIE), now())
            if not hmac.compare_digest(state, flow.state):
                raise g.GoogleSignInError("state_mismatch", "state does not match this browser")
            with client() as http_client:
                claims = g.exchange_code(
                    http_client,
                    client_id=settings.google_client_id,
                    client_secret=settings.google_client_secret.get_secret_value(),
                    base_url=settings.public_base_url,
                    code=code,
                    flow=flow,
                )
            who = g.verify_claims(
                claims, client_id=settings.google_client_id, nonce=flow.nonce, now=now()
            )
            with factory() as session:
                user = Grants(session).sign_in(
                    who.email, who.name, settings.bootstrap_admins(), now()
                )
                session.commit()
            if user is None:
                log.warning("google sign-in refused: no active grant (%s)", _who(who.email))
                raise g.GoogleSignInError("not_granted", "no active grant")
        except g.GoogleSignInError as exc:
            log.warning("google sign-in failed: %s (%s)", exc.code, exc)
            return land(f"auth_error={exc.code}")
        log.info("google sign-in ok: %s as %s", user.id, user.role.value)
        ttl = timedelta(minutes=settings.token_ttl_minutes)
        return land("token=" + issue_token(secret, user.id, now(), ttl))

    # ------------------------------------------------------------------ administration
    def officer(user: UserDep) -> User:
        if not settings.google_enabled:
            raise HTTPException(404, "not available")
        if user.role is not Role.DISTRICT_OFFICER:
            raise HTTPException(403, "only a district officer manages access")
        return user

    OfficerDep = Annotated[User, Depends(officer)]

    def session_dep() -> Any:
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    SessionDep = Annotated[Session, Depends(session_dep)]

    @app.get("/admin/access")
    def list_access(user: OfficerDep, session: SessionDep) -> list[Grant]:
        return Grants(session).list()

    @app.put("/admin/access")
    def put_access(body: GrantBody, user: OfficerDep, session: SessionDep) -> Grant:
        try:
            grant = Grants(session).upsert(
                email=body.email,
                name=body.name,
                role=body.role,
                facility_id=body.facility_id,
                active=body.active,
                by=f"{user.name} ({user.id})"[:320],
                now=now(),
            )
        except GrantError as exc:
            raise HTTPException(422, str(exc)) from exc
        log.info(
            "access changed by %s: %s now %s active=%s",
            user.id,
            grant.id,
            grant.role.value,
            grant.active,
        )
        return grant

    @app.delete("/admin/access/{grant_id}")
    def remove_access(grant_id: str, user: OfficerDep, session: SessionDep) -> Grant:
        try:
            grant = Grants(session).deactivate(
                grant_id, by=f"{user.name} ({user.id})"[:320], now=now()
            )
        except GrantError as exc:
            raise HTTPException(422, str(exc)) from exc
        log.info("access removed by %s: %s", user.id, grant.id)
        return grant
