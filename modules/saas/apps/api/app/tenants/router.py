"""Tenants, members and invitations routers (docs/05 phase-1 frozen contract).

`GET /api/v1/me` lives in the auth router; this module adds tenants,
memberships and the one-time-link invitation flow of docs/14 s19.
"""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.auth import cookies, signup_guards
from app.auth.schemas import MembershipOut, MeResponse
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import client_ip
from app.core.tenancy import CurrentUserDep, TenantContextDep
from app.db.models import User
from app.db.session import get_session
from app.identity import team as team_service
from app.identity.gate import identity_v2_only
from app.tenants.payloads import invitation_payload
from app.tenants.schemas import (
    AcceptInvitationRequest,
    InvitationCreatedOut,
    InvitationCreateRequest,
    InvitationOut,
    MemberOut,
    MemberRoleUpdateRequest,
    TenantCreateRequest,
    TenantOut,
    TenantSummaryOut,
    TenantUpdateRequest,
)
from app.tenants.service import TenantService, require_organization_room

router = APIRouter(tags=["tenants"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
CurrentSettingsDep = Annotated[Settings, Depends(get_settings)]


@router.get("/api/v1/tenants/{tenant_id}/quota")
def quota_status(context: TenantContextDep) -> dict[str, object]:
    """Viewer-accessible current usage and PLACEHOLDER plan limits."""
    from app.quotas.service import usage_snapshot

    return usage_snapshot(context.db, context.tenant)


@router.get("/api/v1/tenants/{tenant_id}/bots/{bot_id}/quota")
def bot_quota_status(bot_id: UUID, context: TenantContextDep) -> dict[str, object]:
    from app.db.models import Bot
    from app.quotas.service import usage_snapshot

    bot = context.db.execute(
        select(Bot).where(Bot.id == bot_id, Bot.tenant_id == context.tenant_id)
    ).scalar_one_or_none()
    if bot is None:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    return usage_snapshot(context.db, context.tenant, bot_id=bot.id)


@router.post("/api/v1/tenants", response_model=TenantOut, status_code=201)
def create_tenant(
    body: TenantCreateRequest,
    request: Request,
    db: DbSession,
    user: CurrentUserDep,
    settings: CurrentSettingsDep,
    _: CsrfOk,
) -> TenantOut:
    """Create an organization; the creator becomes its Owner (decision D3), or only its
    admin when SIGNUP_CREATOR_OWNER is off (docs/06)."""
    if not settings.self_serve_signup:
        raise ApiError(403, "FORBIDDEN", "Self-service signup is disabled.")
    # A6: the same per-IP organization budget as /provisioning/self-service (guards flag only).
    signup_guards.enforce_provision_limit(db, settings, ip=client_ip(request))
    if not user.is_platform_staff:
        require_organization_room(db, user.id)
    service = TenantService(db)
    tenant = service.create_tenant(
        user,
        body.name,
        body.slug,
        # A client's own organization starts on the free plan, as sign-up used to.
        plan_label=None if user.is_platform_staff else "free",
        creator_owner=settings.signup_creator_owner,
    )
    return TenantOut.model_validate(tenant)


@router.get("/api/v1/tenants/{tenant_id}/summary", response_model=TenantSummaryOut)
def tenant_summary(
    _: Annotated[None, Depends(identity_v2_only)], context: TenantContextDep
) -> TenantSummaryOut:
    """Who am I here: organization name, effective role and cap, and whether via an agency.

    Read-only and held by every role including agency access (permission org.summary).
    It exposes no other organization data.
    """
    via_agency = context.via_agency is not None
    return TenantSummaryOut(
        organization_id=context.tenant.id,
        organization_name=context.tenant.name,
        role=context.effective_org_role or "platform_staff",
        role_cap=context.org_role if via_agency else None,
        via_agency=via_agency,
    )


@router.get("/api/v1/tenants/{tenant_id}", response_model=TenantOut)
def get_tenant(context: TenantContextDep) -> TenantOut:
    return TenantOut.model_validate(context.tenant)


@router.patch("/api/v1/tenants/{tenant_id}", response_model=TenantOut, status_code=200)
def update_tenant(
    body: TenantUpdateRequest,
    context: TenantContextDep,
    _: CsrfOk,
) -> TenantOut:
    """Tenant settings (P4-04): retention window (admin only, audited)."""
    context.require_role("admin")
    context.require_every_location()  # retention applies to the whole organization
    service = TenantService(context.db)
    if "name" in body.model_fields_set:
        service.rename_tenant(context, body.name)
        if "retention_days" not in body.model_fields_set:
            return TenantOut.model_validate(context.tenant)  # a name-only change keeps retention
    tenant = service.update_tenant(context, body.retention_days)
    return TenantOut.model_validate(tenant)


# --- members (admin+) -------------------------------------------------------


@router.get("/api/v1/tenants/{tenant_id}/members", response_model=list[MemberOut])
def list_members(context: TenantContextDep) -> list[MemberOut]:
    context.require_role("admin")
    service = TenantService(context.db)
    return [
        MemberOut(
            user_id=member.id,
            email=member.email,
            role=membership.role,
            status=membership.status,
            joined_at=membership.created_at,
        )
        for membership, member in service.members_of(context.tenant_id)
    ]


@router.patch("/api/v1/tenants/{tenant_id}/members/{user_id}", response_model=MemberOut)
def change_member_role(
    user_id: UUID, body: MemberRoleUpdateRequest, context: TenantContextDep, _: CsrfOk
) -> MemberOut:
    context.require_role("admin")
    if context.permissions is None:
        membership = TenantService(context.db).change_role(context, user_id, body.role)
    else:  # identity v2: the team rules apply on this older route too
        membership = team_service.change_legacy_role(context, user_id, body.role)
    member = context.db.get(User, membership.user_id)
    if member is None:  # pragma: no cover - FK guarantees presence
        raise ApiError(404, "NOT_FOUND", "Member not found.")
    return MemberOut(
        user_id=member.id,
        email=member.email,
        role=membership.role,
        status=membership.status,
        joined_at=membership.created_at,
    )


@router.delete("/api/v1/tenants/{tenant_id}/members/{user_id}", status_code=204)
def remove_member(user_id: UUID, context: TenantContextDep, _: CsrfOk) -> Response:
    context.require_role("admin")
    if context.permissions is None:
        TenantService(context.db).remove_member(context, user_id)
    else:
        team_service.deactivate(context, user_id)
    return Response(status_code=204)


# --- invitations (admin) ----------------------------------------------


@router.post(
    "/api/v1/tenants/{tenant_id}/invitations",
    response_model=InvitationCreatedOut,
    status_code=201,
)
def create_invitation(
    body: InvitationCreateRequest, context: TenantContextDep, _: CsrfOk
) -> InvitationOut:
    """Returns the one-time link once; only its SHA-256 hash is stored."""
    context.require_role("admin")
    context.require_verified_email()
    org_role = None
    if context.permissions is not None:
        org_role = team_service.authorize_new_invitation(context, body.role)
    service = TenantService(context.db)
    invitation, token = service.create_invitation(
        context,
        body.email,
        body.role,
        body.expiry_days,
        org_role=org_role,
        hide_account_existence=context.permissions is not None,
    )
    return invitation_payload(invitation, token)


@router.get("/api/v1/tenants/{tenant_id}/invitations", response_model=list[InvitationOut])
def list_invitations(context: TenantContextDep) -> list[InvitationOut]:
    context.require_role("admin")
    service = TenantService(context.db)
    now = datetime.now(UTC)
    return [
        InvitationOut(
            id=invitation.id,
            email=invitation.email,
            role=invitation.role,
            expires_at=invitation.expires_at,
            created_at=invitation.created_at,
            expired=invitation.expires_at <= now,
        )
        for invitation in service.pending_invitations(context)
    ]


@router.post(
    "/api/v1/tenants/{tenant_id}/invitations/{invitation_id}/resend",
    response_model=InvitationCreatedOut,
)
def resend_invitation(invitation_id: UUID, context: TenantContextDep, _: CsrfOk) -> InvitationOut:
    context.require_role("admin")
    if context.permissions is not None:
        team_service.authorize_invitation_change(context, invitation_id)
    service = TenantService(context.db)
    invitation, token = service.resend_invitation(context, invitation_id, 7)
    return invitation_payload(invitation, token)


@router.delete("/api/v1/tenants/{tenant_id}/invitations/{invitation_id}", status_code=204)
def revoke_invitation(invitation_id: UUID, context: TenantContextDep, _: CsrfOk) -> Response:
    context.require_role("admin")
    if context.permissions is not None:
        team_service.authorize_invitation_change(context, invitation_id)
    TenantService(context.db).revoke_invitation(context, invitation_id)
    return Response(status_code=204)


@router.post(
    "/api/v1/invitations/accept", response_model=MeResponse, response_model_exclude_none=True
)
def accept_invitation(
    body: AcceptInvitationRequest,
    response: Response,
    request: Request,
    db: DbSession,
    settings: CurrentSettingsDep,
    user: CurrentUserDep,
    _: CsrfOk,
) -> MeResponse:
    """Join with the invited role; the session email must match the invitation."""
    cookies.ensure_csrf_cookie(request, response, settings)
    service = TenantService(db)
    service.accept_invitation(db, user, body.token)
    memberships = [
        MembershipOut(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_slug=tenant.slug,
            role=membership.role,
        )
        for membership, tenant in service.memberships_of(user.id)
    ]
    return MeResponse(
        id=user.id,
        email=user.email,
        is_platform_staff=user.is_platform_staff,
        memberships=memberships,
    )
