"""Reusable tenant-scoping dependency (ADR-010).

Resolves the tenant from the path, verifies active membership, and hands
services a ``TenantContext``. Hidden resources return 404 — never 403 —
so a guessed tenant id reveals nothing.
"""

from dataclasses import dataclass, replace
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.orm import Session as OrmSession

from app.auth.cookies import get_current_user
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.permissions import (
    CLIENT_OWNED_PERMISSION_OVERRIDES,
    TENANT_ROUTE_PERMISSIONS,
    client_owned_permission,
)
from app.db.models import Membership, Tenant, User
from app.db.session import get_session
from app.identity.access import Access, resolve_access
from app.identity.roles import (
    CLIENT_OWNED_GRANTS,
    ORG_TO_LEGACY_ROLE,
    ROLE_PERMISSIONS,
    STAFF_PERMISSIONS,
    org_role_of,
)

ROLE_LEVELS: dict[str, int] = {"viewer": 1, "editor": 2, "admin": 3}
ROLES = tuple(ROLE_LEVELS)


def role_at_least(role: str, minimum: str) -> bool:
    if role not in ROLE_LEVELS or minimum not in ROLE_LEVELS:
        raise ApiError(500, "INTERNAL_ERROR", "Unknown role referenced.")
    return ROLE_LEVELS[role] >= ROLE_LEVELS[minimum]


@dataclass
class TenantContext:
    """Validated caller context for one tenant-scoped request."""

    db: OrmSession
    user: User
    tenant: Tenant
    membership: Membership | None
    # Identity v2 (set only while IDENTITY_V2_ENABLED is on; see get_tenant_context).
    org_role: str | None = None
    permissions: frozenset[str] | None = None
    location_ids: frozenset[UUID] | None = None  # None = unrestricted
    via_agency: UUID | None = None
    via_agency_name: str | None = None
    # The request's settings (set by the dependency), so flag checks follow the app's overrides.
    settings: Settings | None = None

    @property
    def role(self) -> str:
        """The legacy role name this caller counts as in ``require_role`` checks.

        With identity v2 on it follows the effective organization role, which also covers
        agency access (no membership row, capped by the grant).
        """
        if self.permissions is not None and self.org_role in ORG_TO_LEGACY_ROLE:
            return ORG_TO_LEGACY_ROLE[self.org_role]
        return self.membership.role if self.membership else "platform_staff"

    @property
    def effective_org_role(self) -> str | None:
        if self.org_role is not None:
            return self.org_role
        if self.membership is not None:
            return org_role_of(self.membership.role, self.membership.org_role)
        return None

    def has_permission(self, permission: str) -> bool:
        if self.permissions is not None:
            return permission in self.permissions
        if self.user.is_platform_staff:
            return permission in STAFF_PERMISSIONS
        if self.client_owned_enabled:
            # Legacy roles have no Manager: the stored legacy role decides (Admin and up).
            legacy_role = (
                org_role_of(self.membership.role, None) if self.membership is not None else None
            )
            return legacy_role is not None and (
                permission in ROLE_PERMISSIONS[legacy_role]
                or permission in CLIENT_OWNED_GRANTS.get(legacy_role, frozenset())
            )
        role = self.effective_org_role
        return role is not None and permission in ROLE_PERMISSIONS[role]

    @property
    def client_owned_enabled(self) -> bool:
        return bool((self.settings or get_settings()).client_owned_bots_enabled)

    def require_client_permission(
        self, permission: str, message: str = "Only platform staff can control the bot."
    ) -> None:
        """Staff always; a client only while CLIENT_OWNED_BOTS_ENABLED is on and the role holds
        ``permission``. Flag off: the same 403 as ``require_operator``."""
        if self.user.is_platform_staff:
            return
        if not self.client_owned_enabled:
            raise ApiError(403, "FORBIDDEN", message)
        self.require_permission(permission)
        if self.permissions is not None:
            self.require_every_location()

    def require_permission(self, permission: str) -> None:
        if not self.has_permission(permission):
            raise ApiError(403, "FORBIDDEN", "You do not have permission for this action.")

    def require_role(self, minimum: str) -> None:
        """Raise 403 unless the caller holds at least `minimum` (docs/06 matrix)."""
        if not self.user.is_platform_staff and not role_at_least(self.role, minimum):
            raise ApiError(
                403,
                "FORBIDDEN",
                f"This action requires the {minimum} role or higher.",
            )

    def require_operator(self) -> None:
        if not self.user.is_platform_staff:
            raise ApiError(403, "FORBIDDEN", "Only platform staff can control the bot.")

    def require_verified_email(self) -> None:
        """W1.2: an unverified user cannot start a costly action. Off unless the flag is on."""
        from app.identity.email_verification import require_verified

        require_verified(self.settings or get_settings(), self.user)

    def require_every_location(self) -> None:
        """Organization-wide data and changes are closed to location-limited access."""
        if self.location_ids is not None:
            raise ApiError(403, "FORBIDDEN", "This needs access to every location.")

    def require_knowledge_editor(self) -> None:
        """Staff only while identity v2 is off; with it on, ``knowledge.write`` (D5)."""
        if self.permissions is None and not self.client_owned_enabled:
            self.require_operator()
            self.require_verified_email()
            return
        self.require_permission("knowledge.write")
        # Uploads, ingestion and publishing change the bot's knowledge for every location.
        self.require_every_location()
        self.require_verified_email()

    # Convenience for services that need ids as primitives.
    @property
    def tenant_id(self) -> UUID:
        return self.tenant.id


def get_tenant_context(
    tenant_id: UUID,
    request: Request,
    db: Annotated[OrmSession, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TenantContext:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active":
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    membership = (
        db.query(Membership)
        .filter(
            Membership.tenant_id == tenant_id,
            Membership.user_id == user.id,
            Membership.status == "active",
        )
        .one_or_none()
    )
    if settings.identity_v2_enabled:
        return _identity_v2_context(request, db, user, tenant, membership, settings)
    if membership is None and not user.is_platform_staff:
        # Do not reveal the tenant exists: a hidden resource looks like a 404.
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    context = TenantContext(
        db=db, user=user, tenant=tenant, membership=membership, settings=settings
    )
    minimum = request.scope["route"].openapi_extra["x-minimum-role"]
    route = request.scope["route"]
    inbox_action = request.method != "GET" and (
        "/inbox/" in route.path
        or route.path.startswith("/api/v1/tenants/{tenant_id}/conversations/")
    )
    if minimum == "editor" and membership is None and inbox_action:
        raise ApiError(403, "FORBIDDEN", "Inbox actions require an active tenant membership.")
    if minimum == "platform_staff_only":
        client_permission = (
            client_owned_permission(request.method, route.path)
            if settings.client_owned_bots_enabled
            else None
        )
        if client_permission is not None and not user.is_platform_staff:
            context.require_permission(client_permission)
        else:
            context.require_operator()
    else:
        context.require_role(minimum)
    return context


def with_client_grants(settings: Settings, user: User, access: Access) -> Access:
    """W2: with the flag on, a client Owner or Admin also holds ``bots.configure``. Never for
    platform staff (they hold everything), agency people or any other role."""
    if (
        settings.client_owned_bots_enabled
        and access.via_agency is None
        and not user.is_platform_staff
        and access.org_role in CLIENT_OWNED_GRANTS
    ):
        return replace(
            access, permissions=access.permissions | CLIENT_OWNED_GRANTS[access.org_role]
        )
    return access


def _identity_v2_context(
    request: Request,
    db: OrmSession,
    user: User,
    tenant: Tenant,
    membership: Membership | None,
    settings: Settings,
) -> TenantContext:
    """Permission-table authorization (design section 5); only reached with the flag on."""
    access = resolve_access(db, user=user, tenant=tenant, membership=membership)
    if access is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    access = with_client_grants(settings, user, access)
    context = TenantContext(
        db=db,
        user=user,
        tenant=tenant,
        membership=membership,
        org_role=access.org_role,
        permissions=access.permissions,
        location_ids=access.location_ids,
        via_agency=access.via_agency,
        via_agency_name=access.via_agency_name,
        settings=settings,
    )
    route = request.scope["route"]
    key = (request.method, route.path)
    permission = TENANT_ROUTE_PERMISSIONS.get(key)
    if settings.client_owned_bots_enabled:
        permission = CLIENT_OWNED_PERMISSION_OVERRIDES.get(key, permission)
    if permission is None or permission == "authenticated":
        # No reviewed declaration for this route and method: fail closed.
        raise ApiError(403, "FORBIDDEN", "You do not have permission for this action.")
    context.require_permission(permission)
    inbox_action = request.method != "GET" and (
        "/inbox/" in route.path
        or route.path.startswith("/api/v1/tenants/{tenant_id}/conversations/")
    )
    if permission == "inbox.reply" and membership is None and inbox_action:
        raise ApiError(403, "FORBIDDEN", "Inbox actions require an active tenant membership.")
    return context


TenantContextDep = Annotated[TenantContext, Depends(get_tenant_context)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
