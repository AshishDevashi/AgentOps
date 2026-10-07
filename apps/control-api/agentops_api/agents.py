"""Team-scoped declarative agent registry."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from agentops_domain.manifest import (
    MAX_MANIFEST_BYTES,
    Manifest,
    Slug,
    StrictModel,
    parse_manifest,
)
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import Connection, RowMapping, text

from agentops_api.auth import (
    Principal,
    PrincipalDep,
    ServicesDep,
    WriteDep,
    require_team,
)
from agentops_api.problems import Problem
from agentops_api.records import (
    Cursor,
    IdempotencyKey,
    IfMatch,
    Mutation,
    revision_header,
)
from database.connection import set_scope, transaction
from database.events import append_audit

router = APIRouter(prefix="/api/v1/agents")
READ_ROLES = {"viewer", "admin"}
AGENT_COLUMNS = (
    "id, team_id, slug, name, enabled, current_version_id, revision, created_at"
)
VERSION_COLUMNS = "id, team_id, agent_id, environment_id, version, manifest, encode(digest,'hex') AS digest, created_at"


class NewAgent(StrictModel):
    team_id: UUID = Field(strict=False)
    slug: Slug
    name: Annotated[
        str, StringConstraints(min_length=1, max_length=128, strip_whitespace=True)
    ]


class AgentView(BaseModel):
    id: UUID
    team_id: UUID
    slug: str
    name: str
    enabled: bool
    current_version_id: UUID | None
    revision: int
    created_at: datetime


class VersionView(BaseModel):
    id: UUID
    team_id: UUID
    agent_id: UUID
    environment_id: UUID
    version: int
    manifest: Manifest
    digest: str
    created_at: datetime


class AgentDetail(AgentView):
    current_version: VersionView | None


class AgentPage(BaseModel):
    data: list[AgentView]
    next_cursor: str | None


class VersionPage(BaseModel):
    data: list[VersionView]
    next_cursor: str | None


class ManifestPreview(BaseModel):
    digest: str
    manifest: Manifest


class Reason(StrictModel):
    reason: Annotated[
        str, StringConstraints(min_length=1, max_length=1000, strip_whitespace=True)
    ]


async def manifest_body(request: Request) -> Manifest:
    content_type = request.headers.get("content-type", "").split(";")[0]
    if content_type not in {
        "application/json",
        "application/yaml",
        "application/x-yaml",
        "text/yaml",
    }:
        raise Problem(415, "unsupported_media_type", "Send a JSON or YAML manifest.")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_MANIFEST_BYTES:
            raise Problem(413, "manifest_too_large", "Manifest exceeds 64 KiB.")
    try:
        return parse_manifest(bytes(data), request.app.state.model_catalog)
    except ValueError:
        raise Problem(
            422, "invalid_manifest", "Manifest failed validation or catalog checks."
        ) from None


ManifestDep = Annotated[Manifest, Depends(manifest_body)]


def locate(
    conn: Connection, principal: Principal, agent_id: UUID, roles: set[str]
) -> UUID:
    team = conn.execute(
        text("SELECT agentops.locate_agent(:id)"), {"id": agent_id}
    ).scalar_one()
    if not isinstance(team, UUID):
        raise Problem(404, "agent_not_found", "The requested agent is unavailable.")
    set_scope(conn, actor_id=principal.user_id, team_id=team)
    require_team(conn, principal, team, roles)
    return team


def agent_row(conn: Connection, agent_id: UUID, *, lock: bool = False) -> RowMapping:
    stmt = f"SELECT {AGENT_COLUMNS} FROM agentops.agents WHERE id=:id"
    if lock:
        stmt += " FOR UPDATE"
    row = conn.execute(text(stmt), {"id": agent_id}).mappings().one_or_none()
    if row is None:
        raise Problem(404, "agent_not_found", "The requested agent is unavailable.")
    return row


@router.get("")
def list_agents(
    principal: PrincipalDep,
    svc: ServicesDep,
    team_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> AgentPage:
    scope = f"agents:{team_id}"
    page = Cursor.decode(cursor, svc.settings, scope)
    params: dict[str, object] = {"team": team_id, "count": limit + 1}
    statement = f"SELECT {AGENT_COLUMNS} FROM agentops.agents WHERE team_id=:team"
    if page:
        statement += " AND (created_at,id)<(:boundary,:id)"
        params.update(boundary=page.created_at, id=page.id)
    statement += " ORDER BY created_at DESC,id DESC LIMIT :count"
    with transaction(svc.engine, team_id=team_id, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team_id, READ_ROLES)
        rows = conn.execute(text(statement), params).mappings().all()
    data = [AgentView.model_validate(dict(row)) for row in rows[:limit]]
    next_cursor = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(rows) > limit
        else None
    )
    return AgentPage(data=data, next_cursor=next_cursor)


@router.post("", status_code=201)
def create_agent(
    request: Request,
    body: NewAgent,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
) -> AgentView:
    team = body.team_id
    payload = body.model_dump(mode="json")
    pending = Mutation.for_request(
        team, principal.user_id, "agent.create", key, payload
    )
    with transaction(svc.engine, team_id=team, actor_id=principal.user_id) as conn:
        require_team(conn, principal, team, {"developer"})
        past = pending.previous(conn)
        if past is not None:
            return AgentView.model_validate(past)
        row = (
            conn.execute(
                text(
                    "INSERT INTO agentops.agents(team_id,slug,name) VALUES (:team,:slug,:name) "
                    f"ON CONFLICT (team_id,slug) DO NOTHING RETURNING {AGENT_COLUMNS}"
                ),
                {"team": team, "slug": body.slug, "name": body.name},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise Problem(
                409, "agent_slug_exists", "An agent with this slug already exists."
            )
        result = AgentView.model_validate(dict(row))
        append_audit(
            conn,
            action="agent.create",
            resource_type="agent",
            resource_id=result.id,
            trace_id=request.state.request_id,
            metadata={"revision": result.revision},
        )
        pending.save(conn, result.id, result)
        return result


@router.get("/{agent_id}")
def get_agent(agent_id: UUID, principal: PrincipalDep, svc: ServicesDep) -> AgentDetail:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        locate(conn, principal, agent_id, READ_ROLES)
        agent = agent_row(conn, agent_id)
        current = None
        if agent["current_version_id"] is not None:
            version = (
                conn.execute(
                    text(
                        f"SELECT {VERSION_COLUMNS} FROM agentops.agent_versions WHERE agent_id=:agent AND id=:id"
                    ),
                    {"agent": agent_id, "id": agent["current_version_id"]},
                )
                .mappings()
                .one()
            )
            current = VersionView.model_validate(dict(version))
        return AgentDetail(**dict(agent), current_version=current)


@router.get("/{agent_id}/versions")
def versions(
    agent_id: UUID,
    principal: PrincipalDep,
    svc: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> VersionPage:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, agent_id, READ_ROLES)
        scope = f"agent-versions:{team}:{agent_id}"
        page = Cursor.decode(cursor, svc.settings, scope)
        params: dict[str, object] = {"agent": agent_id, "count": limit + 1}
        statement = f"SELECT {VERSION_COLUMNS} FROM agentops.agent_versions WHERE agent_id=:agent"
        if page:
            params.update(boundary=page.created_at, id=page.id)
            statement += " AND (created_at,id)<(:boundary,:id)"
        statement += " ORDER BY created_at DESC,id DESC LIMIT :count"
        entries = conn.execute(text(statement), params).mappings().all()
    data = [VersionView.model_validate(dict(row)) for row in entries[:limit]]
    next_cursor = (
        Cursor(created_at=data[-1].created_at, id=data[-1].id).encode(
            svc.settings, scope
        )
        if len(entries) > limit
        else None
    )
    return VersionPage(data=data, next_cursor=next_cursor)


def resolve_publication(
    conn: Connection, team: UUID, manifest: Manifest
) -> tuple[UUID, UUID, UUID]:
    spec = manifest.spec
    profiles = conn.execute(
        text(
            "SELECT p.id,p.environment_id,p.tool_allowlist FROM agentops.identity_profiles p "
            "JOIN agentops.environments e ON e.id=p.environment_id "
            "WHERE p.team_id=:team AND p.role_alias=:alias AND p.enabled AND e.enabled LIMIT 2"
        ),
        {"team": team, "alias": spec.identity_profile},
    ).all()
    policy = conn.execute(
        text("SELECT id FROM agentops.policies WHERE team_id=:team AND slug=:slug"),
        {"team": team, "slug": spec.policy},
    ).scalar_one_or_none()
    if len(profiles) != 1 or not isinstance(policy, UUID):
        raise Problem(
            422, "unapproved_profile_or_policy", "The profile or policy is unavailable."
        )
    profile = profiles[0]
    requested = {(tool.name, tool.version) for tool in spec.tools}
    approved = {
        (item["name"], item["version"])
        for item in profile.tool_allowlist
        if isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and type(item.get("version")) is int
    }
    installed = {
        (row.slug, row.version)
        for row in conn.execute(
            text(
                "SELECT t.slug,v.version FROM agentops.tool_versions v JOIN agentops.tools t ON t.id=v.tool_id "
                "WHERE t.enabled AND t.slug=ANY(:names) AND v.risk<>'critical'"
            ),
            {"names": [tool.name for tool in spec.tools]},
        )
    }
    if not requested <= (approved & installed):
        raise Problem(
            422, "unapproved_tool", "A requested tool is outside the approved registry."
        )
    return profile.id, profile.environment_id, policy


def validate_publication(
    conn: Connection, team: UUID, agent: RowMapping, manifest: Manifest
) -> tuple[UUID, UUID, UUID]:
    if manifest.metadata.name != agent["slug"] or not agent["enabled"]:
        raise Problem(
            422,
            "invalid_publication",
            "Manifest name or agent state prevents publication.",
        )
    return resolve_publication(conn, team, manifest)


@router.post("/{agent_id}/versions/preview")
def preview(
    agent_id: UUID, manifest: ManifestDep, principal: WriteDep, svc: ServicesDep
) -> ManifestPreview:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, agent_id, {"developer"})
        validate_publication(conn, team, agent_row(conn, agent_id), manifest)
    return ManifestPreview(digest=manifest.digest().hex(), manifest=manifest)


@router.post("/{agent_id}/versions", status_code=201)
def publish(
    request: Request,
    agent_id: UUID,
    manifest: ManifestDep,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
) -> VersionView:
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, agent_id, {"developer"})
        payload = {
            "agent": str(agent_id),
            "manifest": manifest.model_dump(mode="json", by_alias=True),
        }
        pending = Mutation.for_request(
            team, principal.user_id, "agent.publish", key, payload
        )
        past = pending.previous(conn)
        if past is not None:
            return VersionView.model_validate(past)
        agent = agent_row(conn, agent_id, lock=True)
        identity, environment, policy = validate_publication(
            conn, team, agent, manifest
        )
        row = (
            conn.execute(
                text(
                    "INSERT INTO agentops.agent_versions(team_id,agent_id,version,manifest,digest,"
                    "publisher_id,identity_profile_id,environment_id,policy_id) "
                    "SELECT :team,:agent,coalesce(max(version),0)+1,CAST(:manifest AS jsonb),:digest,"
                    ":actor,:profile,:environment,:policy FROM agentops.agent_versions WHERE agent_id=:agent "
                    f"RETURNING {VERSION_COLUMNS}"
                ),
                {
                    "team": team,
                    "agent": agent_id,
                    "manifest": manifest.canonical().decode(),
                    "digest": manifest.digest(),
                    "actor": principal.user_id,
                    "profile": identity,
                    "environment": environment,
                    "policy": policy,
                },
            )
            .mappings()
            .one()
        )
        result = VersionView.model_validate(dict(row))
        conn.execute(
            text(
                "UPDATE agentops.agents SET current_version_id=:version,revision=revision+1,"
                "updated_at=statement_timestamp() WHERE id=:agent"
            ),
            {"version": result.id, "agent": agent_id},
        )
        append_audit(
            conn,
            action="agent.publish",
            resource_type="agent_version",
            resource_id=result.id,
            trace_id=request.state.request_id,
            metadata={"version": result.version},
        )
        pending.save(conn, result.id, result)
        return result


@router.post("/{agent_id}/{action}")
def set_enabled(
    request: Request,
    agent_id: UUID,
    action: Literal["enable", "disable"],
    body: Reason,
    principal: WriteDep,
    svc: ServicesDep,
    key: IdempotencyKey,
    if_match: IfMatch,
) -> AgentView:
    expected = revision_header(if_match)
    with transaction(svc.engine, actor_id=principal.user_id) as conn:
        team = locate(conn, principal, agent_id, {"admin"})
        pending = Mutation.for_request(
            team,
            principal.user_id,
            f"agent.{action}",
            key,
            {
                "agent": str(agent_id),
                "revision": expected,
                "reason": body.reason,
            },
        )
        past = pending.previous(conn)
        if past is not None:
            return AgentView.model_validate(past)
        row = (
            conn.execute(
                text(
                    "UPDATE agentops.agents SET enabled=:enabled,revision=revision+1,updated_at=statement_timestamp() "
                    f"WHERE id=:id AND revision=:revision RETURNING {AGENT_COLUMNS}"
                ),
                {"id": agent_id, "enabled": action == "enable", "revision": expected},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise Problem(409, "stale_revision", "Agent revision has changed.")
        result = AgentView.model_validate(dict(row))
        append_audit(
            conn,
            action=f"agent.{action}",
            resource_type="agent",
            resource_id=result.id,
            trace_id=request.state.request_id,
            metadata={"revision": result.revision},
        )
        pending.save(conn, result.id, result)
        return result
