"""Run one acting tool for a connection: gate it, then do it or queue it for a person."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import anyio.to_thread
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.ratelimit import enforce_or_429
from app.db.models import McpAction, Tenant
from app.db.session import get_session
from app.mcp_access import approvals, permissions, preview, tokens
from app.mcp_access.actions.base import Action, BadArguments, Request, build_request
from app.mcp_access.execute import ToolFailed, perform

WRITES_PER_MINUTE = 30
_MAX_ARGUMENT_BYTES = 100_000
# What a write-only connection may see of an answer.
_WRITE_ONLY_FIELDS = ("id", "name", "status")


def allowed(action: Action, access_level: str, areas: list[str]) -> bool:
    """Reading needs a level that reads; changing needs one that writes; both need the area."""
    needed = ("read", "owner") if action.reads else ("write", "owner")
    return access_level in needed and action.area in areas


def _organization(access: tokens.TokenAccess, args: dict[str, Any]) -> UUID:
    try:
        tenant_id = UUID(str(args.get("organization_id")))
    except ValueError:
        raise ToolFailed("VALIDATION_ERROR", "organization_id must be an ID.") from None
    if tenant_id not in access.tenant_ids:
        raise ToolFailed("NOT_FOUND", "Resource not found.")
    return tenant_id


def _brief(access_level: str, data: Any) -> Any:
    if access_level != "write":
        return data
    if isinstance(data, list):
        return [_brief(access_level, item) for item in data]
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if k in _WRITE_ONLY_FIELDS}
    return None


def _requester_may(
    settings: Settings, access: tokens.TokenAccess, action: Action, tenant_id: UUID
) -> None:
    """Nobody may ask for what they could not do themselves."""
    with contextmanager(get_session)() as db:
        tenant = db.get(Tenant, tenant_id)
        if tenant is None or action.area in tenant.mcp_blocked_areas:
            raise ToolFailed(
                "AREA_BLOCKED", "The organization's Owner has not turned this on for assistants."
            )
        try:
            permissions.require_route(db, settings, access.user.id, tenant_id, action)
        except ApiError as error:
            raise ToolFailed(error.code, error.message) from None


def _prepare(
    access: tokens.TokenAccess,
    action: Action,
    tenant_id: UUID,
    args: dict[str, Any],
    key: str | None,
    web: str,
    seen: tuple[dict[str, Any] | None, str | None],
) -> tuple[UUID | None, dict[str, Any] | None]:
    """Returns (row to finish, ready answer). Commits."""
    with contextmanager(get_session)() as db:
        tenant = db.get(Tenant, tenant_id)
        if tenant is None or action.area in tenant.mcp_blocked_areas:
            raise ToolFailed(
                "AREA_BLOCKED", "The organization's Owner has not turned this on for assistants."
            )
        if action.reads:
            return None, None
        if key is not None:
            earlier = db.scalar(
                select(McpAction).where(
                    McpAction.token_id == access.token.id, McpAction.idempotency_key == key
                )
            )
            if earlier is not None:
                same = (earlier.tool, earlier.tenant_id, earlier.arguments) == (
                    action.name,
                    tenant_id,
                    args,
                )
                if not same:
                    raise ToolFailed("CONFLICT", "This idempotency_key was used for another call.")
                if earlier.result is None:
                    raise ToolFailed(
                        earlier.result_code or "CONFLICT", "The first call did not finish."
                    )
                return None, earlier.result
        try:
            enforce_or_429(
                db,
                key=f"mcp-write:{access.token.id}",
                limit=WRITES_PER_MINUTE,
                window_seconds=60,
                message="Too many changes for this connection. Try again in a minute.",
            )
        except ApiError as error:
            raise ToolFailed(error.code, error.message) from None
        now = datetime.now(UTC)
        if action.approval:
            waiting = db.scalar(
                select(func.count())
                .select_from(McpAction)
                .where(
                    McpAction.token_id == access.token.id,
                    McpAction.status == "pending",
                    McpAction.expires_at > now,
                )
            )
            if (waiting or 0) >= approvals.MAX_PENDING_PER_CONNECTION:
                raise ToolFailed("CONFLICT", "Too many requests are waiting for approval.")
        row = McpAction(
            id=uuid4(),
            token_id=access.token.id,
            user_id=access.user.id,
            tenant_id=tenant_id,
            tool=action.name,
            arguments=args,
            approval=action.approval,
            preview=seen[0],
            fingerprint=seen[1],
            status="pending" if action.approval else "running",
            idempotency_key=key,
            expires_at=now + approvals.PENDING_LIFETIME,
        )
        answer = None
        if action.approval:
            answer = {
                "status": "waiting_for_approval",
                "approval_id": str(row.id),
                "approve_at": f"{web}/account/ai-approvals",
                "note": "Nothing has happened yet. A person must approve it in Business Mind.",
            }
            row.result = answer
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            raise ToolFailed("CONFLICT", "The same request is already being handled.") from None
        return (None if action.approval else row.id), answer


def _finish(row_id: UUID, status: str, code: str | None, result: Any) -> None:
    with contextmanager(get_session)() as db:
        row = db.get(McpAction, row_id)
        if row is not None:
            row.status, row.result_code, row.result = status, code, result
            db.commit()


async def run(
    app: FastAPI,
    settings: Settings,
    access: tokens.TokenAccess,
    action: Action,
    args: dict[str, Any],
) -> Any:
    tenant_id = _organization(access, args)
    try:
        request: Request = build_request(action, tenant_id, args)
    except BadArguments as problem:
        raise ToolFailed("VALIDATION_ERROR", str(problem)) from None
    stored = {k: v for k, v in args.items() if k != "idempotency_key"}
    if len(json.dumps(stored)) > _MAX_ARGUMENT_BYTES:
        raise ToolFailed("VALIDATION_ERROR", "The request is too large.")
    key = args.get("idempotency_key")
    if key is not None and not (isinstance(key, str) and 1 <= len(key) <= 100):
        raise ToolFailed("VALIDATION_ERROR", "idempotency_key is 1 to 100 characters.")
    web = settings.public_base_url.rstrip("/")
    seen: tuple[dict[str, Any] | None, str | None] = (None, None)
    if action.approval:
        await anyio.to_thread.run_sync(_requester_may, settings, access, action, tenant_id)
        seen = await preview.snapshot(app, access.user.id, action, tenant_id, stored)
    row_id, answer = await anyio.to_thread.run_sync(
        _prepare, access, action, tenant_id, stored, key, web, seen
    )
    if answer is not None:
        return answer
    try:
        data = _brief(access.token.access_level, await perform(app, access.user.id, request))
    except ToolFailed as failed:
        if row_id is not None:
            await anyio.to_thread.run_sync(_finish, row_id, "failed", failed.code, None)
        raise
    result = data if isinstance(data, dict) else {"result": data}
    if row_id is not None:
        await anyio.to_thread.run_sync(_finish, row_id, "done", None, result)
    return result
