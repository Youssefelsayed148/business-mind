"""Create, list, revoke and check MCP access tokens (docs/PLAN-MCP-ACCESS.md).

A token never grants more than its person holds: the organizations it covers are
re-checked on every use against active membership and the organization's block.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.auth.security import generate_session_token, hash_token
from app.core.audit import record_audit
from app.core.config import Settings
from app.core.errors import ApiError
from app.db.models import ApiToken, ApiTokenTenant, Membership, Tenant, User
from app.identity.email_verification import require_verified
from app.identity.mailer import MailMessage, get_mailer
from app.identity.mfa import mfa_required
from app.identity.roles import org_role_of

logger = logging.getLogger(__name__)
ACCESS_LEVELS = ("read", "write", "owner")
DEFAULT_LIFETIME_DAYS = 30
MAX_LIFETIME_DAYS = 90
MAX_LIVE_TOKENS = 20
TOKEN_MARKER = "bm_"
_TOUCH_INTERVAL = timedelta(minutes=1)


@dataclass(frozen=True)
class TokenAccess:
    token: ApiToken
    user: User
    tenant_ids: frozenset[UUID]


def _live(user_id: UUID) -> tuple:  # type: ignore[type-arg]
    return (
        ApiToken.user_id == user_id,
        ApiToken.revoked_at.is_(None),
        ApiToken.expires_at > datetime.now(UTC),
    )


def _memberships(db: OrmSession, user_id: UUID) -> dict[UUID, tuple[Membership, Tenant]]:
    rows = db.execute(
        select(Membership, Tenant)
        .join(Tenant, Tenant.id == Membership.tenant_id)
        .where(
            Membership.user_id == user_id,
            Membership.status == "active",
            Tenant.status == "active",
        )
    ).all()
    return {tenant.id: (membership, tenant) for membership, tenant in rows}


def _mfa_missing(settings: Settings, user: User, membership: Membership) -> bool:
    """This organization role needs two-step sign-in and the person has not set it up."""
    role = org_role_of(membership.role, membership.org_role)
    return (
        settings.identity_v2_enabled
        and user.mfa_enrolled_at is None
        and mfa_required(settings, user, role=role, membership=membership)
    )


def check_grant(
    db: OrmSession, settings: Settings, user: User, access_level: str, tenant_ids: list[UUID]
) -> set[UUID]:
    """May this person give this access? Returns the organizations; locks against the limit."""
    if user.is_platform_staff:
        raise ApiError(403, "FORBIDDEN", "Platform staff accounts cannot create access tokens.")
    require_verified(settings, user)
    wanted = set(tenant_ids)
    if access_level not in ACCESS_LEVELS or not wanted:
        raise ApiError(422, "VALIDATION_ERROR", "Access level and organizations are needed.")
    # Serialize per user so two requests cannot both pass the limit.
    db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    live = db.scalar(select(func.count()).select_from(ApiToken).where(*_live(user.id)))
    if (live or 0) >= MAX_LIVE_TOKENS:
        raise ApiError(409, "TOKEN_LIMIT", "Revoke a token before creating another.")
    mine = _memberships(db, user.id)
    for tenant_id in wanted:
        if tenant_id not in mine:
            raise ApiError(404, "NOT_FOUND", "Resource not found.")
        membership, tenant = mine[tenant_id]
        if tenant.mcp_access_blocked:
            raise ApiError(403, "AI_ACCESS_BLOCKED", f"{tenant.name} does not allow AI access.")
        if _mfa_missing(settings, user, membership):
            raise ApiError(403, "MFA_REQUIRED", "Set up two-step sign-in first.")
    return wanted


def notify_new_connection(settings: Settings, user: User, name: str, access_level: str) -> None:
    """Tell the person about a new connection. A mail failure never undoes it."""
    try:
        get_mailer(settings).send(
            MailMessage(
                kind="assistant_connected",
                to=user.email,
                subject="A new AI assistant connection",
                body=(
                    f'"{name}" was connected to your account with {access_level} access. '
                    "If this was not you, revoke it on the Account page and change your password."
                ),
            )
        )
    except Exception:
        logger.exception("could not send the new connection notice")


def create_token(
    db: OrmSession,
    settings: Settings,
    user: User,
    *,
    name: str,
    access_level: str,
    tenant_ids: list[UUID],
    expires_days: int = DEFAULT_LIFETIME_DAYS,
    areas: list[str] | None = None,
) -> tuple[ApiToken, str]:
    """Returns the row and the raw token; the raw value is never stored. Commits."""
    name = name.strip()
    if not name:
        raise ApiError(422, "VALIDATION_ERROR", "A name is needed.")
    if not 1 <= expires_days <= MAX_LIFETIME_DAYS:
        raise ApiError(422, "VALIDATION_ERROR", f"Expiry is 1 to {MAX_LIFETIME_DAYS} days.")
    wanted = check_grant(db, settings, user, access_level, tenant_ids)
    raw = TOKEN_MARKER + generate_session_token()
    row = ApiToken(
        user_id=user.id,
        name=name,
        token_hash=hash_token(raw),
        prefix=raw[:10],
        access_level=access_level,
        areas=sorted(set(areas or [])),
        expires_at=datetime.now(UTC) + timedelta(days=expires_days),
    )
    db.add(row)
    db.flush()
    db.add_all([ApiTokenTenant(token_id=row.id, tenant_id=tenant_id) for tenant_id in wanted])
    for tenant_id in wanted:
        record_audit(
            db,
            action="mcp.token_created",
            tenant_id=tenant_id,
            actor_user_id=user.id,
            target_type="api_token",
            target_id=str(row.id),
            metadata={"access_level": access_level, "expires_days": expires_days},
        )
    db.commit()
    notify_new_connection(settings, user, name, access_level)
    return row, raw


def list_tokens(db: OrmSession, user_id: UUID) -> list[tuple[ApiToken, list[UUID]]]:
    """The person's unexpired, unrevoked tokens, newest first."""
    rows = db.scalars(
        select(ApiToken).where(*_live(user_id)).order_by(ApiToken.created_at.desc())
    ).all()
    covered: dict[UUID, list[UUID]] = {}
    for token_id, tenant_id in db.execute(
        select(ApiTokenTenant.token_id, ApiTokenTenant.tenant_id)
        .where(ApiTokenTenant.token_id.in_([row.id for row in rows]))
        .order_by(ApiTokenTenant.tenant_id)
    ):
        covered.setdefault(token_id, []).append(tenant_id)
    return [(row, covered.get(row.id, [])) for row in rows]


def revoke_token(db: OrmSession, user: User, token_id: UUID) -> None:
    """Another person's token answers 404. Commits."""
    row = db.get(ApiToken, token_id)
    if row is None or row.user_id != user.id:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
    if row.revoked_at is not None:
        return
    row.revoked_at = datetime.now(UTC)
    for tenant_id in db.scalars(
        select(ApiTokenTenant.tenant_id).where(ApiTokenTenant.token_id == row.id)
    ).all():
        record_audit(
            db,
            action="mcp.token_revoked",
            tenant_id=tenant_id,
            actor_user_id=user.id,
            target_type="api_token",
            target_id=str(row.id),
        )
    db.commit()


def usable_tenants(
    db: OrmSession, settings: Settings, user: User, covered: set[UUID]
) -> frozenset[UUID]:
    """Which covered organizations the person can use right now."""
    return frozenset(
        tenant_id
        for tenant_id, (membership, tenant) in _memberships(db, user.id).items()
        if tenant_id in covered
        and not tenant.mcp_access_blocked
        # Checked on use too: a later promotion or the end of the grace period counts.
        and not _mfa_missing(settings, user, membership)
    )


def authenticate(db: OrmSession, settings: Settings, raw: str) -> TokenAccess:
    """Resolve a raw token, or 401. The caller checks ``MCP_ENABLED``. Commits last use."""
    invalid = ApiError(401, "TOKEN_INVALID", "Access token is invalid, expired or revoked.")
    row = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(raw)))
    now = datetime.now(UTC)
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        raise invalid
    if row.access_expires_at is not None and row.access_expires_at <= now:
        raise invalid
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.is_platform_staff:
        raise invalid
    covered = set(
        db.scalars(select(ApiTokenTenant.tenant_id).where(ApiTokenTenant.token_id == row.id))
    )
    allowed = usable_tenants(db, settings, user, covered)
    if row.last_used_at is None or now - row.last_used_at >= _TOUCH_INTERVAL:
        row.last_used_at = now
        db.commit()
    return TokenAccess(token=row, user=user, tenant_ids=allowed)
