"""W1.3 signup guards: per-IP, per-email and platform-wide limits plus the disposable-domain filter.

Only for self-service signup (``self_serve_signup`` on and no invitation token), and only with the
flags on, so the invitation path and the flag-off behavior are untouched. Counters commit on
their own so refused attempts still count; the IP is only ever used through ``ip_digest``.

A6 (docs/A6-SIGNUP-HARDENING.md) adds, under the same flags: a daily platform-wide breaker, a
per-email key that folds ``+tag`` and Gmail dot aliases, a honeypot field, and an optional
weak-password refusal (its own flag).
"""

from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.core.disposable import is_disposable
from app.core.errors import ApiError
from app.core.ratelimit import enforce_or_429, rate_limit
from app.identity.login import ip_digest

DISPOSABLE_MESSAGE = "Use an email address that can receive mail (not a disposable address)."
WEAK_PASSWORD_MESSAGE = "Choose a less common password that is not your email address."
COMMON_PASSWORDS_PATH = Path(__file__).resolve().parents[1] / "core" / "common_passwords.txt"
GMAIL_DOMAINS = frozenset({"gmail.com", "googlemail.com"})


@lru_cache(maxsize=1)
def common_passwords() -> frozenset[str]:
    lines = COMMON_PASSWORDS_PATH.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and line[0] != "#")


def limit_key_for_email(email: str) -> str:
    """The address as the per-email limit sees it: lowercased, ``+tag`` dropped, and dots dropped
    for Gmail. Only the counter key uses it; the stored address is never rewritten."""
    address = email.strip().lower()
    if "@" not in address:
        return address
    local, domain = address.rsplit("@", 1)
    local = local.split("+", 1)[0]
    if domain in GMAIL_DOMAINS:
        local = local.replace(".", "")
    return f"{local}@{domain}"


def refuse_disposable(settings: Settings, email: str) -> None:
    if settings.signup_block_disposable and is_disposable(email):
        raise ApiError(422, "DISPOSABLE_EMAIL", DISPOSABLE_MESSAGE)


def refuse_weak_password(settings: Settings, *, email: str, password: str) -> None:
    """With SIGNUP_BLOCK_WEAK_PASSWORDS on: refuse a listed common password or the address."""
    if not settings.signup_block_weak_passwords:
        return
    candidate = password.strip().lower()
    address = email.strip().lower()
    local = address.rsplit("@", 1)[0]
    if candidate in common_passwords() or candidate in {address, local}:
        raise ApiError(422, "WEAK_PASSWORD", WEAK_PASSWORD_MESSAGE)


def refuse_honeypot(settings: Settings, value: str | None) -> None:
    """A field people never see. Only automation fills it; the answer stays generic."""
    if settings.signup_guards_enabled and value:
        raise ApiError(400, "SIGNUP_REJECTED", "We could not create your account.")


def enforce_register_limits(db: OrmSession, settings: Settings, *, email: str, ip: str) -> None:
    """Raise 429 over a limit. The global breakers answer SIGNUP_BUSY (staff can tell it apart)."""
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
        key=f"register-email:{limit_key_for_email(email)}",
        limit=settings.signup_email_hourly_limit,
        window_seconds=3600,
        message="Too many sign-up attempts for this address. Try again later.",
    )
    db.commit()
    hourly, _ = rate_limit(
        db, key="register-global", limit=settings.signup_global_hourly_limit, window_seconds=3600
    )
    daily, _ = rate_limit(
        db,
        key="register-global-day",
        limit=settings.signup_global_daily_limit,
        window_seconds=86400,
    )
    db.commit()
    if hourly > settings.signup_global_hourly_limit or daily > settings.signup_global_daily_limit:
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
