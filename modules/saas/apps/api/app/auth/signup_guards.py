"""W1.3 signup guards: per-IP, per-email and platform-wide limits plus the disposable-domain filter.

Only for self-service signup (``self_serve_signup`` on and no invitation token), and only with the
flags on, so the invitation path and the flag-off behavior are untouched. Counters commit on
their own so refused attempts still count; the IP is only ever used through ``ip_digest``.
"""

from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.core.disposable import is_disposable
from app.core.errors import ApiError
from app.core.ratelimit import enforce_or_429, rate_limit
from app.identity.login import ip_digest

DISPOSABLE_MESSAGE = "Use an email address that can receive mail (not a disposable address)."


def refuse_disposable(settings: Settings, email: str) -> None:
    if settings.signup_block_disposable and is_disposable(email):
        raise ApiError(422, "DISPOSABLE_EMAIL", DISPOSABLE_MESSAGE)


def enforce_register_limits(db: OrmSession, settings: Settings, *, email: str, ip: str) -> None:
    """Raise 429 over a limit. The global breaker answers SIGNUP_BUSY so staff can tell it apart."""
    if not settings.signup_guards_enabled:
        return
    enforce_or_429(
        db,
        key=f"register-ip:{ip_digest(ip)}",
        limit=settings.signup_ip_hourly_limit,
        window_seconds=3600,
        message="Too many sign-up attempts. Try again later.",
    )
    db.commit()
    enforce_or_429(
        db,
        key=f"register-email:{email.strip().lower()}",
        limit=settings.signup_email_hourly_limit,
        window_seconds=3600,
        message="Too many sign-up attempts for this address. Try again later.",
    )
    db.commit()
    count, _ = rate_limit(
        db, key="register-global", limit=settings.signup_global_hourly_limit, window_seconds=3600
    )
    db.commit()
    if count > settings.signup_global_hourly_limit:
        raise ApiError(429, "SIGNUP_BUSY", "Sign-up is busy right now. Please try again later.")


def enforce_provision_limit(db: OrmSession, settings: Settings, *, ip: str) -> None:
    if not settings.signup_guards_enabled:
        return
    enforce_or_429(
        db,
        key=f"provision-ip:{ip_digest(ip)}",
        limit=settings.provision_ip_hourly_limit,
        window_seconds=3600,
        message="Too many attempts. Try again later.",
    )
    db.commit()
