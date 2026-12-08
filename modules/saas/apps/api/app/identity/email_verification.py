"""W1.2 email verification: hashed single-use token, generic answers, bounded resend.

A person proves control of an address by opening a link that was mailed to it. Only the
SHA-256 of the token is stored; it lasts ``email_verification_ttl_seconds`` and works once.
The link is built from PUBLIC_BASE_URL, never from a Host header. Confirming is a POST (a
plain GET must not consume the token: mail scanners prefetch links). All behavior sits behind
``email_verification_enabled``; ``email_verification_required`` additionally blocks the costly
actions of an unverified user (see ``require_verified``).
"""

import logging
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session as OrmSession

from app.auth.security import generate_session_token, hash_token
from app.core.audit import record_audit
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.ratelimit import enforce_or_429, rate_limit
from app.db.base import utcnow
from app.db.models import Membership, User
from app.db.models.identity import EmailVerificationToken
from app.identity.login import ip_digest
from app.identity.mailer import MailMessage, get_mailer, link

logger = logging.getLogger(__name__)

VERIFY_PATH = "/verify-email"
SENT_MESSAGE = "A verification email was sent."


def is_verified(user: User) -> bool:
    return user.email_verified_at is not None


def mark_verified(user: User) -> None:
    """For accounts whose address is already vouched for (invitation, staff-created)."""
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()


def require_verified(settings: Settings, user: User) -> None:
    """403 EMAIL_NOT_VERIFIED for an unverified user on a costly action.

    Does nothing unless ``email_verification_required`` is on. Platform staff are exempt:
    they are created by the platform, not by self-service signup.
    """
    if not settings.email_verification_required or user.is_platform_staff:
        return
    if user.email_verified_at is None:
        raise ApiError(403, "EMAIL_NOT_VERIFIED", "Verify your email address to use this feature.")


def tenant_is_verified(db: OrmSession, settings: Settings, tenant_id: UUID) -> bool:
    """True when the check is off, or when an active admin of the tenant is verified.

    A bot's public widget answers only for a tenant with at least one verified admin, so a
    throwaway signup cannot expose a paid-AI endpoint to the internet.
    """
    if not settings.email_verification_required:
        return True
    found = db.scalar(
        select(User.id)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.tenant_id == tenant_id,
            Membership.status == "active",
            Membership.role == "admin",
            User.is_active.is_(True),
            User.email_verified_at.is_not(None),
        )
        .limit(1)
    )
    return found is not None


def require_tenant_verified(db: OrmSession, settings: Settings, tenant_id: UUID) -> None:
    if not tenant_is_verified(db, settings, tenant_id):
        raise ApiError(409, "BOT_NOT_READY", "This assistant is not available right now.")


def _issue(db: OrmSession, settings: Settings, user: User) -> str:
    """Create a fresh token for the user's current address and retire older unused ones."""
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=utcnow())
    )
    token = generate_session_token()
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            email=user.email.strip().lower(),
            token_hash=hash_token(token),
            expires_at=utcnow() + timedelta(seconds=settings.email_verification_ttl_seconds),
        )
    )
    return token


def send_verification(db: OrmSession, settings: Settings, user: User, *, ip: str) -> bool:
    """Issue a token and mail it. Returns False (never raises) when sending fails.

    A send failure must not fail signup: the account exists, the page offers a resend, and
    the failure is audited by kind only.
    """
    token = _issue(db, settings, user)
    record_audit(
        db,
        action="auth.email_verification_sent",
        tenant_id=None,
        actor_user_id=user.id,
        target_type="user",
        target_id=str(user.id),
        metadata={"ip": ip_digest(ip)},
    )
    db.commit()
    try:
        get_mailer(settings).send(
            MailMessage(
                kind="email_verification",
                to=user.email,
                subject="Verify your email address",
                body=f"Open this link to verify your email address: "
                f"{link(settings, VERIFY_PATH, token)}",
            )
        )
    except Exception:  # noqa: BLE001 - a mail failure must never fail the caller
        logger.warning("email verification mail failed: kind=email_verification")
        record_audit(
            db,
            action="auth.email_verification_send_failed",
            tenant_id=None,
            actor_user_id=user.id,
            target_type="user",
            target_id=str(user.id),
        )
        db.commit()
        return False
    return True


def resend(db: OrmSession, settings: Settings, user: User, *, ip: str) -> str:
    """Resend for the signed-in user only (no address in the request: it cannot mail strangers)."""
    if user.email_verified_at is not None:
        return "Your email address is already verified."
    # Counters commit on their own so refused attempts still count.
    cooldown, _ = rate_limit(
        db,
        key=f"verify-resend-cooldown:{user.id}",
        limit=1,
        window_seconds=settings.email_resend_cooldown_seconds,
    )
    db.commit()
    if cooldown > 1:
        raise ApiError(429, "RATE_LIMITED", "Please wait a moment before asking again.")
    enforce_or_429(
        db,
        key=f"verify-resend-user:{user.id}",
        limit=settings.email_resend_user_daily_limit,
        window_seconds=86400,
        message="Too many verification emails today. Try again tomorrow.",
    )
    db.commit()
    enforce_or_429(
        db,
        key=f"verify-resend-ip:{ip_digest(ip)}",
        limit=settings.email_resend_ip_hourly_limit,
        window_seconds=3600,
        message="Too many attempts. Try again later.",
    )
    db.commit()
    send_verification(db, settings, user, ip=ip)
    return SENT_MESSAGE


def confirm(db: OrmSession, settings: Settings, *, token: str, ip: str) -> None:
    """Consume a token. One generic 400 for wrong, used, expired or stale-address tokens."""
    enforce_or_429(
        db,
        key=f"verify-confirm-ip:{ip_digest(ip)}",
        limit=settings.email_verify_ip_attempts,
        window_seconds=900,
        message="Too many attempts. Try again later.",
    )
    db.commit()
    invalid = ApiError(
        400, "INVALID_VERIFICATION_TOKEN", "This verification link is invalid or has expired."
    )
    row = db.scalar(
        select(EmailVerificationToken)
        .where(EmailVerificationToken.token_hash == hash_token(token.strip()))
        .with_for_update()
    )
    now = utcnow()
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise invalid
    user = db.scalar(select(User).where(User.id == row.user_id).with_for_update())
    if user is None or not user.is_active or user.email.strip().lower() != row.email:
        raise invalid
    row.used_at = now
    mark_verified(user)
    db.add(user)
    record_audit(
        db,
        action="auth.email_verified",
        tenant_id=None,
        actor_user_id=user.id,
        target_type="user",
        target_id=str(user.id),
        metadata={"ip": ip_digest(ip)},
    )
    db.commit()
