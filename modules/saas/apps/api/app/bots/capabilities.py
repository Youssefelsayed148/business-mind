"""W2: what the caller may do with the bot screens of one organization.

Mounted at ``/api/v1/capabilities/{tenant_id}``, outside ``/api/v1/tenants`` like the setup
wizard, so the tenant route matrix stays as reviewed. It only reports; every action is still
checked by its own route. A stranger or unknown organization gets 404.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.auth import cookies
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContext, with_client_grants
from app.db.models import Membership, Tenant, User
from app.db.session import get_session
from app.identity.access import resolve_access

router = APIRouter(prefix="/api/v1/capabilities", tags=["bots"])


def _context(db: OrmSession, settings: Settings, user: User, tenant_id: UUID) -> TenantContext:
    not_found = ApiError(404, "NOT_FOUND", "Resource not found.")
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active":
        raise not_found
    membership = db.scalar(
        select(Membership).where(
            Membership.tenant_id == tenant_id,
            Membership.user_id == user.id,
            Membership.status == "active",
        )
    )
    if settings.identity_v2_enabled:
        access = resolve_access(db, user=user, tenant=tenant, membership=membership)
        if access is None:
            raise not_found
        access = with_client_grants(settings, user, access)
        return TenantContext(
            db=db,
            user=user,
            tenant=tenant,
            membership=membership,
            org_role=access.org_role,
            permissions=access.permissions,
            location_ids=access.location_ids,
            via_agency=access.via_agency,
            settings=settings,
        )
    if membership is None and not user.is_platform_staff:
        raise not_found
    return TenantContext(db=db, user=user, tenant=tenant, membership=membership, settings=settings)


@router.get("/{tenant_id}")
def get_capabilities(
    tenant_id: UUID,
    db: Annotated[OrmSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    user: Annotated[User, Depends(cookies.get_current_user)],
) -> dict[str, bool]:
    context = _context(db, settings, user, tenant_id)
    staff = user.is_platform_staff
    flag = settings.client_owned_bots_enabled

    def can(permission: str) -> bool:
        return staff or (flag and context.has_permission(permission))

    return {
        "client_owned": flag,
        "manage_bots": can("bots.configure"),
        "view_tone": can("bots.configure"),
        "edit_knowledge": can("knowledge.write"),
        "use_playground": can("knowledge.write"),
        "view_readiness": can("knowledge.write"),
    }
