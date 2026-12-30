"""A person's access tokens, and each organization's AI access switch."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session as OrmSession

from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.tenancy import CurrentUserDep, TenantContextDep
from app.db.models import ApiToken, Tenant
from app.db.session import get_session
from app.mcp_access import tokens
from app.mcp_access.gate import McpOn

router = APIRouter(tags=["mcp"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
_TOKENS = "/api/v1/account/tokens"
_ACCESS = "/api/v1/tenants/{tenant_id}/mcp-access"


Area = Literal["bots", "channels", "campaigns", "inbox", "team"]


class TokenCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    access_level: Literal["read", "write", "owner"]
    tenant_ids: list[UUID] = Field(min_length=1, max_length=100)
    areas: list[Area] = Field(default_factory=list, max_length=10)
    expires_days: int = Field(
        default=tokens.DEFAULT_LIFETIME_DAYS, ge=1, le=tokens.MAX_LIFETIME_DAYS
    )


class TokenOut(BaseModel):
    id: UUID
    name: str
    prefix: str
    access_level: str
    areas: list[str]
    tenant_ids: list[UUID]
    expires_at: datetime
    created_at: datetime
    last_used_at: datetime | None


class TokenCreatedOut(TokenOut):
    token: str  # shown this once


class McpAccessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    blocked: bool
    blocked_areas: list[Area] | None = None  # None on write: leave them as they are


def _out(row: ApiToken, tenant_ids: list[UUID]) -> TokenOut:
    return TokenOut(
        id=row.id,
        name=row.name,
        prefix=row.prefix,
        access_level=row.access_level,
        areas=row.areas,
        tenant_ids=tenant_ids,
        expires_at=row.expires_at,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
    )


@router.get(_TOKENS, response_model=list[TokenOut])
def list_tokens(_on: McpOn, db: DbSession, user: CurrentUserDep) -> list[TokenOut]:
    return [_out(row, ids) for row, ids in tokens.list_tokens(db, user.id)]


@router.post(_TOKENS, response_model=TokenCreatedOut, status_code=201)
def create_token(
    _on: McpOn,
    body: TokenCreateRequest,
    response: Response,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUserDep,
    _csrf: CsrfOk,
) -> TokenCreatedOut:
    row, raw = tokens.create_token(
        db,
        settings,
        user,
        name=body.name,
        access_level=body.access_level,
        tenant_ids=body.tenant_ids,
        expires_days=body.expires_days,
        areas=[str(a) for a in body.areas],
    )
    response.headers["Cache-Control"] = "no-store"
    return TokenCreatedOut(**_out(row, sorted(set(body.tenant_ids))).model_dump(), token=raw)


@router.delete(_TOKENS + "/{token_id}", status_code=204)
def revoke_token(
    _on: McpOn, token_id: UUID, db: DbSession, user: CurrentUserDep, _csrf: CsrfOk
) -> Response:
    tokens.revoke_token(db, user, token_id)
    return Response(status_code=204)


def _access(tenant: Tenant) -> McpAccessBody:
    return McpAccessBody(
        blocked=tenant.mcp_access_blocked,
        blocked_areas=sorted(tenant.mcp_blocked_areas),  # type: ignore[arg-type]
    )


@router.get(_ACCESS, response_model=McpAccessBody)
def get_mcp_access(_on: McpOn, context: TenantContextDep) -> McpAccessBody:
    return _access(context.tenant)


@router.put(_ACCESS, response_model=McpAccessBody)
def set_mcp_access(
    _on: McpOn, body: McpAccessBody, context: TenantContextDep, _csrf: CsrfOk
) -> McpAccessBody:
    """The organization's Owner (or platform staff) allows or refuses AI access."""
    tenant = context.tenant
    changes: list[tuple[str, dict[str, object]]] = []
    if tenant.mcp_access_blocked != body.blocked:
        tenant.mcp_access_blocked = body.blocked
        changes.append(("mcp.access_blocked" if body.blocked else "mcp.access_allowed", {}))
    if body.blocked_areas is not None:
        areas = sorted(set(body.blocked_areas))
        if areas != sorted(tenant.mcp_blocked_areas):
            tenant.mcp_blocked_areas = list(areas)
            changes.append(("mcp.areas_changed", {"blocked_areas": areas}))
    for action, metadata in changes:
        record_audit(
            context.db,
            action=action,
            tenant_id=context.tenant_id,
            actor_user_id=context.user.id,
            target_type="tenant",
            target_id=str(context.tenant_id),
            metadata=metadata,
        )
    if changes:
        context.db.commit()
    return _access(tenant)
