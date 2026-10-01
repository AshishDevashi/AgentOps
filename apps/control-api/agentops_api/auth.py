"""Browser sessions and database-backed team authorizations."""

from collections.abc import Collection
from dataclasses import dataclass, field
from hmac import compare_digest
from secrets import token_urlsafe
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text

from agentops_api.oidc import OIDC, Settings, token_digest
from agentops_api.problems import Problem
from database.connection import set_scope, transaction

SESSION_COOKIE = "__Host-agentops-session"
LOGIN_COOKIE = "__Host-agentops-login"
SESSION_SECONDS = 3600
router = APIRouter(prefix="/api/v1")


@dataclass(frozen=True)
class Services:
    engine: Engine
    settings: Settings
    oidc: OIDC


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    display_name: str
    csrf: str = field(repr=False)
    session_hash: bytes = field(repr=False)


def services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


ServicesDep = Annotated[Services, Depends(services)]


def authenticated(request: Request, svc: ServicesDep) -> Principal:
    cookie = request.cookies.get(SESSION_COOKIE, "")
    if not 32 <= len(cookie) <= 128 or not cookie.isascii():
        raise Problem(401, "unauthenticated", "Sign in to continue.")
    hashed = token_digest(cookie)
    with transaction(svc.engine) as conn:
        row = conn.execute(
            text(
                "SELECT u.id, u.display_name FROM agentops.web_sessions s "
                "JOIN agentops.users u ON u.id=s.user_id "
                "WHERE s.token_hash=:digest AND s.expires_at>statement_timestamp() AND u.active"
            ),
            {"digest": hashed},
        ).one_or_none()
    if row is None:
        raise Problem(401, "unauthenticated", "Sign in to continue.")
    return Principal(
        row.id, row.display_name, svc.settings.bind("csrf", cookie), hashed
    )


PrincipalDep = Annotated[Principal, Depends(authenticated)]


def protected_write(
    request: Request, principal: PrincipalDep, svc: ServicesDep
) -> Principal:
    token = request.headers.get("x-csrf-token", "")
    if (
        request.headers.get("origin") != svc.settings.origin
        or len(token) > 128
        or not token.isascii()
        or not compare_digest(token, principal.csrf)
    ):
        raise Problem(403, "csrf_denied", "Origin or CSRF validation failed.")
    return principal


WriteDep = Annotated[Principal, Depends(protected_write)]


def require_team(
    conn: Connection,
    principal: Principal,
    team_id: UUID,
    allowed_roles: Collection[str],
    *,
    inaccessible: int = 403,
    meter: bool = True,
) -> None:
    roles = conn.execute(
        text(
            "SELECT m.role FROM agentops.memberships m JOIN agentops.users u ON u.id=m.user_id "
            "WHERE m.team_id=:team AND m.user_id=:actor AND m.active AND u.active"
        ),
        {"team": team_id, "actor": principal.user_id},
    ).scalars()
    if not any(role in allowed_roles for role in roles):
        raise Problem(
            inaccessible,
            "team_access_denied",
            "The requested team resource is unavailable.",
        )

    if (
        meter
        and conn.execute(
            text("SELECT agentops.consume_request_quota(:team)"), {"team": team_id}
        ).scalar_one()
        is not True
    ):
        raise Problem(429, "request_quota", "Team request quota is reached.")


class UserView(BaseModel):
    id: UUID
    display_name: str


class MembershipView(BaseModel):
    team_id: UUID
    team_name: str
    role: str


class CurrentUser(BaseModel):
    user: UserView
    memberships: list[MembershipView]
    csrf_token: str


@router.get("/me")
def me(principal: PrincipalDep, svc: ServicesDep) -> CurrentUser:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        rows = conn.execute(
            text(
                "SELECT team_id, role FROM agentops.memberships "
                "WHERE user_id=:id AND active ORDER BY team_id, role"
            ),
            {"id": principal.user_id},
        ).all()
        names: dict[UUID, str] = {}
        memberships = []
        for row in rows:
            if row.team_id not in names:
                set_scope(conn, team_id=row.team_id, actor_id=principal.user_id)
                name = conn.execute(
                    text("SELECT name FROM agentops.teams WHERE id=:team"),
                    {"team": row.team_id},
                ).scalar_one_or_none()
                if not isinstance(name, str):
                    continue
                names[row.team_id] = name
            memberships.append(
                MembershipView(
                    team_id=row.team_id, team_name=names[row.team_id], role=row.role
                )
            )
    return CurrentUser(
        user=UserView(id=principal.user_id, display_name=principal.display_name),
        memberships=memberships,
        csrf_token=principal.csrf,
    )


@router.get("/auth/login")
def login(svc: ServicesDep) -> RedirectResponse:
    state = token_urlsafe(32)
    redirect = RedirectResponse(svc.oidc.authorization_url(state), status_code=303)
    with transaction(svc.engine) as conn:
        conn.exec_driver_sql(
            "DELETE FROM agentops.oidc_attempts WHERE expires_at<=statement_timestamp()"
        )
        conn.execute(
            text(
                "INSERT INTO agentops.oidc_attempts (state_hash,expires_at) "
                "VALUES (:digest,statement_timestamp()+interval '5 minutes')"
            ),
            {"digest": token_digest(state)},
        )
    redirect.set_cookie(
        LOGIN_COOKIE, state, max_age=300, secure=True, httponly=True, samesite="lax"
    )
    return redirect


@router.get("/auth/callback")
def callback(
    request: Request,
    svc: ServicesDep,
    state: Annotated[str, Query(min_length=32, max_length=128)],
    code: Annotated[str, Query(min_length=1, max_length=4096)],
    iss: Annotated[str | None, Query(max_length=2048)] = None,
) -> RedirectResponse:
    cookie = request.cookies.get(LOGIN_COOKIE, "")
    if (
        not state.isascii()
        or not cookie.isascii()
        or not compare_digest(state, cookie)
        or (iss is not None and iss != svc.settings.issuer)
    ):
        raise Problem(401, "invalid_login_state", "Sign in again to continue.")
    with transaction(svc.engine) as conn:
        consumed = conn.execute(
            text(
                "DELETE FROM agentops.oidc_attempts WHERE state_hash=:digest "
                "AND expires_at>statement_timestamp() RETURNING state_hash"
            ),
            {"digest": token_digest(state)},
        ).scalar_one_or_none()
    if consumed is None:
        raise Problem(401, "invalid_login_state", "Sign in again to continue.")
    subject = svc.oidc.exchange(code, state)
    fresh = token_urlsafe(32)
    with transaction(svc.engine) as conn:
        user_id = conn.execute(
            text(
                "SELECT id FROM agentops.users WHERE issuer=:issuer AND subject=:subject AND active"
            ),
            {"issuer": svc.settings.issuer, "subject": subject},
        ).scalar_one_or_none()
        if user_id is None:
            raise Problem(
                403,
                "identity_not_allowed",
                "This identity has no active AgentOps account.",
            )
        old = request.cookies.get(SESSION_COOKIE, "")
        if old and len(old) <= 128:
            conn.execute(
                text("DELETE FROM agentops.web_sessions WHERE token_hash=:hash"),
                {"hash": token_digest(old)},
            )
        conn.execute(
            text(
                "INSERT INTO agentops.web_sessions(token_hash,user_id,expires_at) "
                "VALUES (:hash,:user,statement_timestamp()+interval '1 hour')"
            ),
            {"hash": token_digest(fresh), "user": user_id},
        )
    redirect = RedirectResponse("/", status_code=303)
    redirect.delete_cookie(LOGIN_COOKIE, secure=True, httponly=True, samesite="lax")
    redirect.set_cookie(
        SESSION_COOKIE,
        fresh,
        max_age=SESSION_SECONDS,
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return redirect


@router.post("/auth/logout", status_code=204)
def logout(principal: WriteDep, svc: ServicesDep) -> Response:
    with transaction(svc.engine) as conn:
        conn.execute(
            text("DELETE FROM agentops.web_sessions WHERE token_hash=:hash"),
            {"hash": principal.session_hash},
        )
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax")
    return response
