"""Phase B routes: the tenant entitlement read, the staff lifecycle override and the
provider-neutral billing webhook receiver skeleton.

- ``GET /api/v1/tenants/{tenant_id}/entitlements``: any member; 404 while
  ENTITLEMENTS_ENFORCED is off (checked after authentication, so anonymous callers get 401).
  The web shows lock screens only when this answers.
- ``GET|POST /api/v1/platform/tenants/{tenant_id}/lifecycle``: platform staff only; every
  change is audited. Available whatever the flag says (the state has no effect while it is off).
- ``POST /api/billing/webhook/{provider}``: 404 unless BILLING_WEBHOOK_ENABLED is on and the
  provider is listed in BILLING_WEBHOOK_PROVIDERS. Stores each event once; verifies nothing
  provider-specific yet, charges nothing and calls nothing.
"""

import hashlib
import hmac
import json
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import cookies
from app.billing.entitlements import entitlement_status
from app.billing.lifecycle import (
    AUDIT_ACTION,
    LIFECYCLE_STATES,
    allowed_next,
    change_lifecycle,
    is_locked,
)
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContextDep
from app.db.models import AuditEvent, BillingEvent, Tenant
from app.db.session import get_session
from app.platform.staff import PlatformStaffDep

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]

MAX_WEBHOOK_BYTES = 64 * 1024


def _not_found() -> StarletteHTTPException:
    return StarletteHTTPException(status_code=404, detail="Not Found")


# --- Tenant ---------------------------------------------------------------------------------
router = APIRouter(tags=["billing"])


@router.get("/api/v1/tenants/{tenant_id}/entitlements")
def tenant_entitlements(context: TenantContextDep) -> dict[str, Any]:
    """Plan, lifecycle state and unlocked keys; only while enforcement is on."""
    settings = context.settings or get_settings()
    if not settings.entitlements_enforced:
        raise _not_found()
    return entitlement_status(context.tenant)


# --- Platform staff -------------------------------------------------------------------------
platform_router = APIRouter(prefix="/api/v1/platform", tags=["billing"])


class LifecycleChange(BaseModel):
    state: str = Field(min_length=1, max_length=40)
    reason: str = Field(min_length=3, max_length=500)
    # Staff override: allow a change the transition table does not list.
    force: bool = False

    @field_validator("reason")
    @classmethod
    def reason_has_text(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Reason must contain at least three non-space characters.")
        return cleaned


def _lifecycle_view(db: OrmSession, tenant: Tenant, settings: Settings) -> dict[str, Any]:
    history = db.execute(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == tenant.id, AuditEvent.action == AUDIT_ACTION)
        .order_by(AuditEvent.created_at.desc())
        .limit(20)
    ).scalars()
    return {
        "tenant_id": str(tenant.id),
        "plan_label": tenant.plan_label,
        "lifecycle_state": tenant.lifecycle_state,
        "lifecycle_changed_at": (
            tenant.lifecycle_changed_at.isoformat() if tenant.lifecycle_changed_at else None
        ),
        "locked": is_locked(tenant.lifecycle_state),
        "allowed_next": allowed_next(tenant.lifecycle_state),
        "states": list(LIFECYCLE_STATES),
        "entitlements_enforced": settings.entitlements_enforced,
        "history": [
            {
                "at": event.created_at.isoformat(),
                "actor_user_id": str(event.actor_user_id) if event.actor_user_id else None,
                **{k: event.metadata_json.get(k) for k in ("from", "to", "reason", "forced")},
            }
            for event in history
        ],
    }


@platform_router.get("/tenants/{tenant_id}/lifecycle")
def platform_tenant_lifecycle(
    tenant_id: UUID, staff: PlatformStaffDep, db: DbSession, settings: CurrentSettings
) -> dict[str, Any]:
    del staff
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return _lifecycle_view(db, tenant, settings)


@platform_router.post("/tenants/{tenant_id}/lifecycle")
def platform_change_lifecycle(
    tenant_id: UUID,
    payload: LifecycleChange,
    staff: PlatformStaffDep,
    _: CsrfOk,
    db: DbSession,
    settings: CurrentSettings,
) -> dict[str, Any]:
    """Staff override of the lifecycle state, audited as platform.tenant.lifecycle_changed."""
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    change_lifecycle(
        db,
        tenant,
        payload.state.strip().lower(),
        actor_user_id=staff.id,
        reason=payload.reason,
        force=payload.force,
        source="staff",
    )
    db.commit()
    db.refresh(tenant)
    return _lifecycle_view(db, tenant, settings)


# --- Billing webhook skeleton ---------------------------------------------------------------
webhook_router = APIRouter(tags=["billing"])


def _enabled_providers(settings: Settings) -> set[str]:
    return {p.strip().lower() for p in settings.billing_webhook_providers.split(",") if p.strip()}


def _too_large() -> ApiError:
    return ApiError(413, "PAYLOAD_TOO_LARGE", "The event is too large.")


async def _read_capped(request: Request) -> bytes:
    """Read the body without buffering more than MAX_WEBHOOK_BYTES."""
    declared = request.headers.get("content-length")
    if declared:
        try:
            if int(declared) > MAX_WEBHOOK_BYTES:
                raise _too_large()
        except ValueError:
            raise _too_large() from None
    parts: list[bytes] = []
    size = 0
    async for part in request.stream():
        size += len(part)
        if size > MAX_WEBHOOK_BYTES:
            raise _too_large()
        parts.append(part)
    return b"".join(parts)


def _signature_ok(settings: Settings, body: bytes, header: str | None) -> bool:
    """`sha256=<hex>` HMAC of the raw body under BILLING_WEBHOOK_SECRET; no secret refuses all."""
    secret = settings.billing_webhook_secret
    if secret is None or not secret.get_secret_value() or not header:
        return False
    scheme, sep, received = header.partition("=")
    if not sep or scheme != "sha256" or not received:
        return False
    expected = hmac.new(secret.get_secret_value().encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(received.encode("utf-8"), expected.encode("utf-8"))


@webhook_router.post("/api/billing/webhook/{provider}")
async def billing_webhook(
    provider: str, request: Request, db: DbSession, settings: CurrentSettings
) -> dict[str, Any]:
    """Store one provider event once. Answers 404 while the receiver is off."""
    if not settings.billing_webhook_enabled:
        raise _not_found()
    name = provider.strip().lower()
    if name not in _enabled_providers(settings):
        raise _not_found()
    body = await _read_capped(request)
    if not _signature_ok(settings, body, request.headers.get("x-billing-signature")):
        raise ApiError(403, "FORBIDDEN", "Forbidden.")
    try:
        payload = json.loads(body or b"null")
    except ValueError as exc:
        raise ApiError(400, "INVALID_JSON", "The event body is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ApiError(422, "VALIDATION_ERROR", "The event must be a JSON object.")
    event_id = payload.get("id")
    event_type = payload.get("type")
    if not isinstance(event_id, str) or not 1 <= len(event_id) <= 200:
        raise ApiError(422, "VALIDATION_ERROR", "The event needs a string id.")
    if event_type is not None and (not isinstance(event_type, str) or len(event_type) > 200):
        raise ApiError(422, "VALIDATION_ERROR", "The event type must be a short string.")
    stored = await run_in_threadpool(_store_event, db, name, event_id, event_type, payload)
    return {"status": "received" if stored else "duplicate"}


def _store_event(
    db: OrmSession, provider: str, event_id: str, event_type: str | None, payload: dict[str, Any]
) -> bool:
    """Insert the event unless (provider, event id) is already stored; True when new."""
    inserted = db.execute(
        insert(BillingEvent)
        .values(
            id=uuid4(),
            provider=provider,
            external_event_id=event_id,
            event_type=event_type,
            payload=payload,
            status="received",
        )
        .on_conflict_do_nothing(index_elements=["provider", "external_event_id"])
        .returning(BillingEvent.id)
    ).scalar_one_or_none()
    db.commit()
    return inserted is not None
