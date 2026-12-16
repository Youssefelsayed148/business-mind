"""W1.4 setup wizard API: read the derived state, skip or reopen a step, dismiss or reopen.

Mounted at ``/api/v1/onboarding/{tenant_id}`` and NOT under ``/api/v1/tenants``: the tenant route
matrix (every declared tenant route, role by role) stays exactly as reviewed. The same checks
run here by hand: the flag, an active tenant, and an active admin membership of that tenant (or
platform staff). Everything else answers 404 so a guessed id reveals nothing. Off by default.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.auth import cookies
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.db.models import Membership, Tenant, User
from app.db.session import get_session
from app.onboarding import service

router = APIRouter(prefix="/api/v1/onboarding", tags=["onboarding"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CurrentUser = Annotated[User, Depends(cookies.get_current_user)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]


def _tenant_for(db: OrmSession, settings: Settings, user: User, tenant_id: UUID) -> Tenant:
    not_found = ApiError(404, "NOT_FOUND", "Resource not found.")
    if not settings.onboarding_wizard_enabled:
        raise not_found
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active":
        raise not_found
    if not user.is_platform_staff:
        membership = db.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user.id,
                Membership.status == "active",
                Membership.role == "admin",
            )
        )
        if membership is None:
            raise not_found
    return tenant


@router.get("/{tenant_id}")
def get_onboarding(
    tenant_id: UUID, db: DbSession, settings: CurrentSettings, user: CurrentUser
) -> dict[str, object]:
    tenant = _tenant_for(db, settings, user, tenant_id)
    return service.build_view(db, tenant, user, settings)


def _step_or_422(step: str) -> str:
    if step not in service.STEP_KEYS and step not in service.CHECK_KEYS:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown setup step.")
    return step


def _change(
    db: OrmSession, settings: Settings, user: User, tenant_id: UUID, action: str, step: str | None
) -> dict[str, object]:
    tenant = _tenant_for(db, settings, user, tenant_id)
    if action in ("skip", "unskip"):
        assert step is not None
        service.set_skipped(db, tenant_id, step, skipped=action == "skip")
    else:
        service.set_dismissed(db, tenant_id, dismissed=action == "dismiss")
    record_audit(
        db,
        action=f"onboarding.{action}",
        tenant_id=tenant_id,
        actor_user_id=user.id,
        target_type="tenant",
        target_id=str(tenant_id),
        metadata={"step": step} if step else None,
    )
    db.commit()
    return service.build_view(db, tenant, user, settings)


@router.post("/{tenant_id}/steps/{step}/skip")
def skip_step(
    tenant_id: UUID,
    step: str,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _: CsrfOk,
) -> dict[str, object]:
    return _change(db, settings, user, tenant_id, "skip", _step_or_422(step))


@router.delete("/{tenant_id}/steps/{step}/skip")
def unskip_step(
    tenant_id: UUID,
    step: str,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _: CsrfOk,
) -> dict[str, object]:
    return _change(db, settings, user, tenant_id, "unskip", _step_or_422(step))


@router.post("/{tenant_id}/dismiss")
def dismiss(
    tenant_id: UUID, db: DbSession, settings: CurrentSettings, user: CurrentUser, _: CsrfOk
) -> dict[str, object]:
    return _change(db, settings, user, tenant_id, "dismiss", None)


@router.post("/{tenant_id}/reopen")
def reopen(
    tenant_id: UUID, db: DbSession, settings: CurrentSettings, user: CurrentUser, _: CsrfOk
) -> dict[str, object]:
    return _change(db, settings, user, tenant_id, "reopen", None)
