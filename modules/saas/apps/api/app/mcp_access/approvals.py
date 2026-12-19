"""Actions waiting for a person, idempotent retries, and each organization's AI activity."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session as OrmSession
from starlette.concurrency import run_in_threadpool

from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import ApiToken, ApiTokenTenant, AuditEvent, McpAction, Tenant, User
from app.identity.roles import org_role_of
from app.mcp_access import permissions, preview, tokens
from app.mcp_access.actions import ACTIONS
from app.mcp_access.actions.base import BadArguments, build_request
from app.mcp_access.execute import ToolFailed, perform
from app.mcp_access.gate import McpOn

router = APIRouter(tags=["mcp"])

PENDING_LIFETIME = timedelta(hours=24)
MAX_PENDING_PER_CONNECTION = 50
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
_ACTIONS = "/api/v1/tenants/{tenant_id}/mcp-actions"


class ActionOut(BaseModel):
    id: UUID
    tool: str
    description: str
    arguments: dict[str, Any]
    preview: dict[str, Any] | None
    status: str
    result_code: str | None
    connection: str
    requested_by: str
    created_at: datetime
    expires_at: datetime


class ActivityOut(BaseModel):
    at: datetime
    who: str | None
    connection: str | None
    tool: str
    result: str


def _sees_all(context: TenantContext) -> bool:
    """The organization's Owner or Admin (or staff) sees every member's requests."""
    if context.user.is_platform_staff:
        return True
    membership = context.membership
    if membership is None:
        return False
    return org_role_of(membership.role, membership.org_role) in ("owner", "admin")


@router.get(_ACTIONS, response_model=list[ActionOut])
def list_actions(_on: McpOn, context: TenantContextDep) -> list[ActionOut]:
    query = (
        select(McpAction, ApiToken.name, User.email)
        .join(ApiToken, ApiToken.id == McpAction.token_id)
        .join(User, User.id == McpAction.user_id)
        .where(McpAction.tenant_id == context.tenant_id, McpAction.approval.is_(True))
        .order_by(McpAction.created_at.desc())
        .limit(100)
    )
    if not _sees_all(context):
        query = query.where(McpAction.user_id == context.user.id)
    now = datetime.now(UTC)
    return [
        ActionOut(
            id=row.id,
            tool=row.tool,
            description=ACTIONS[row.tool].description if row.tool in ACTIONS else row.tool,
            arguments=row.arguments,
            preview=row.preview,
            status="expired" if row.status == "pending" and row.expires_at <= now else row.status,
            result_code=row.result_code,
            connection=name,
            requested_by=email,
            created_at=row.created_at,
            expires_at=row.expires_at,
        )
        for row, name, email in context.db.execute(query).all()
    ]


def _claim(db: OrmSession, context: TenantContext, action_id: UUID, status: str) -> McpAction:
    """Move one pending action on, exactly once. Commits."""
    # populate_existing: the row may already be loaded; decide on what is locked, not on that.
    row = db.get(McpAction, action_id, with_for_update=True, populate_existing=True)
    if row is None or row.tenant_id != context.tenant_id or not row.approval:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    if row.user_id != context.user.id and not _sees_all(context):
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    if row.status != "pending" or row.expires_at <= datetime.now(UTC):
        raise ApiError(409, "ALREADY_DECIDED", "This request was already decided or expired.")
    row.status = status
    row.decided_by = context.user.id
    row.decided_at = datetime.now(UTC)
    record_audit(
        db,
        action=f"mcp.action_{'approved' if status == 'running' else 'rejected'}",
        tenant_id=context.tenant_id,
        actor_user_id=context.user.id,
        target_type="mcp_action",
        target_id=str(row.id),
        metadata={"tool": row.tool},
    )
    db.commit()
    return row


def _still_allowed(db: OrmSession, settings: Settings, row: McpAction) -> bool:
    """The connection and the organization still permit what was asked."""
    token = db.get(ApiToken, row.token_id)
    tenant = db.get(Tenant, row.tenant_id)
    action = ACTIONS.get(row.tool)
    if token is None or tenant is None or action is None or token.revoked_at is not None:
        return False
    if token.expires_at <= datetime.now(UTC) or tenant.mcp_access_blocked:
        return False
    # The person who connected it must still be there, and still be allowed to.
    requester = db.get(User, row.user_id)
    if requester is None or not requester.is_active:
        return False
    covered = tenant.id in tokens.usable_tenants(db, settings, requester, {tenant.id})
    covered = covered and db.get(ApiTokenTenant, (token.id, tenant.id)) is not None
    try:
        permissions.require_route(db, settings, row.user_id, row.tenant_id, action)
    except ApiError:
        return False
    return covered and action.area not in tenant.mcp_blocked_areas and action.area in token.areas


@router.post(_ACTIONS + "/{action_id}/approve")
async def approve_action(
    _on: McpOn,
    action_id: UUID,
    request: Request,
    context: TenantContextDep,
    _csrf: CsrfOk,
) -> dict[str, Any]:
    """Carry it out now, with the approver's own permissions."""
    db = context.db
    user_id = context.user.id
    settings = context.settings
    assert settings is not None  # always set by get_tenant_context

    def waiting() -> McpAction | None:
        row = db.get(McpAction, action_id)
        if row is None or row.tenant_id != context.tenant_id or row.status != "pending":
            return None
        if row.user_id != user_id and not _sees_all(context):
            return None
        return row

    pending = await run_in_threadpool(waiting)
    if pending is not None and pending.fingerprint is not None and pending.tool in ACTIONS:
        try:
            _, now_seen = await preview.snapshot(
                request.app,
                pending.user_id,
                ACTIONS[pending.tool],
                pending.tenant_id,
                pending.arguments,
            )
        except ToolFailed:
            now_seen = None
        if now_seen != pending.fingerprint:
            raise ApiError(
                409,
                "TARGET_CHANGED",
                "It changed after the assistant asked. Reject this and ask again.",
            )

    def start() -> McpAction:
        row = db.get(McpAction, action_id)
        if (
            row is not None
            and row.tenant_id == context.tenant_id
            and not _still_allowed(db, settings, row)
        ):
            raise ApiError(409, "NO_LONGER_ALLOWED", "This connection may no longer do that.")
        return _claim(db, context, action_id, "running")

    row = await run_in_threadpool(start)
    code: str | None = None
    data: Any = None
    try:
        built = build_request(ACTIONS[row.tool], row.tenant_id, row.arguments)
        data = await perform(request.app, user_id, built)
        status = "done"
    except ToolFailed as failed:
        status, code = "failed", failed.code
    except BadArguments:
        status, code = "failed", "VALIDATION_ERROR"

    def finish() -> None:
        db.execute(
            update(McpAction)
            .where(McpAction.id == action_id)
            .values(status=status, result_code=code)
        )
        db.commit()

    await run_in_threadpool(finish)
    # Shown to the person who approved (an invitation link, a case still open); the
    # assistant never sees it.
    return {"status": status, "result_code": code, "result": data}


@router.post(_ACTIONS + "/{action_id}/reject")
def reject_action(
    _on: McpOn, action_id: UUID, context: TenantContextDep, _csrf: CsrfOk
) -> dict[str, str | None]:
    _claim(context.db, context, action_id, "rejected")
    return {"status": "rejected", "result_code": None}


@router.get("/api/v1/tenants/{tenant_id}/mcp-activity", response_model=list[ActivityOut])
def activity(_on: McpOn, context: TenantContextDep) -> list[ActivityOut]:
    query = (
        select(AuditEvent, User.email)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(AuditEvent.tenant_id == context.tenant_id, AuditEvent.action == "mcp.tool_call")
        .order_by(AuditEvent.created_at.desc())
        .limit(200)
    )
    if not _sees_all(context):
        query = query.where(AuditEvent.actor_user_id == context.user.id)
    rows = context.db.execute(query).all()
    names = {
        str(token_id): name
        for token_id, name in context.db.execute(
            select(ApiToken.id, ApiToken.name)
            .join(ApiTokenTenant, ApiTokenTenant.token_id == ApiToken.id)
            .where(ApiTokenTenant.tenant_id == context.tenant_id)
        )
    }
    return [
        ActivityOut(
            at=row.created_at,
            who=email,
            connection=names.get(str(row.target_id)),
            tool=str(row.metadata_json.get("tool", "")),
            result=str(row.metadata_json.get("result", "")),
        )
        for row, email in rows
    ]
