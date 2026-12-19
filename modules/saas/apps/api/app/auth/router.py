"""Auth router: register / login / logout / me / change-password (docs/05)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session as OrmSession

from app.auth import cookies, signup_guards
from app.auth.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    MembershipOut,
    MeResponse,
    OkResponse,
    RegisterRequest,
    VerifyEmailRequest,
)
from app.auth.service import AuthService
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import client_ip, rate_limit
from app.db.models import User
from app.db.session import get_session
from app.identity import email_verification
from app.identity import login as identity_login
from app.identity.sessions import session_owner
from app.tenants.service import organizations_used

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CurrentUser = Annotated[User, Depends(cookies.get_current_user)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]


@router.get("/config")
def auth_config(settings: CurrentSettings) -> dict[str, bool]:
    config = {"self_serve_signup": settings.self_serve_signup}
    # Phase D: the web shows native Meta screens only when the engine is on.
    config["meta_native"] = settings.meta_native_enabled
    if settings.identity_v2_enabled:
        # Only when on, so the answer is byte-for-byte what it was with the flag off: the web
        # app uses it to offer password reset and two-step verification (Phase 4E).
        config["identity_v2"] = True
    if settings.data_unification_enabled:
        # Phase 5B: the web app shows the cross-channel people view only while this is on.
        config["data_unification"] = True
    if settings.email_verification_enabled:
        # W1.2: the web app shows the verify-email screens only while this is on.
        config["email_verification"] = True
    if settings.onboarding_wizard_enabled:
        # W1.4: the web app shows the setup wizard only while this is on.
        config["onboarding_wizard"] = True
    if settings.client_owned_bots_enabled:
        # W2: the web app opens the bot, knowledge and playground screens to Owner and Admin.
        config["client_owned_bots"] = True
    return config


def _login_rate_limited(db: OrmSession, request: Request, settings: Settings) -> None:
    """Fixed-window login limiter (P1 carry-over, now Postgres-backed so it
    survives restarts and works across processes — P4-01, docs/14 §7).

    The increment commits in its own transaction so FAILED attempts are
    counted, not silently rolled back by a later 401."""
    ip = client_ip(request)
    count, _remaining = rate_limit(
        db,
        key=f"login:{ip}",
        limit=settings.login_rate_limit_attempts,
        window_seconds=settings.login_rate_limit_window_seconds,
    )
    db.commit()
    if count > settings.login_rate_limit_attempts:
        raise ApiError(429, "RATE_LIMITED", "Too many login attempts. Try again later.")


@router.post(
    "/register", response_model=MeResponse, response_model_exclude_none=True, status_code=201
)
def register(
    body: RegisterRequest,
    response: Response,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
) -> MeResponse:
    service = AuthService(db, settings)
    if settings.self_serve_signup and not body.invite_token:
        signup_guards.refuse_disposable(settings, body.email)
        signup_guards.enforce_register_limits(db, settings, email=body.email, ip=client_ip(request))
        signup_guards.refuse_honeypot(settings, body.website)
        signup_guards.refuse_weak_password(settings, email=body.email, password=body.password)
    user, token = service.register(body.email, body.password, invite_token=body.invite_token)
    if settings.email_verification_enabled and not email_verification.is_verified(user):
        email_verification.send_verification(db, settings, user, ip=client_ip(request))
    cookies.set_session_cookie(
        response, settings, token=token, max_age_seconds=settings.session_lifetime_seconds
    )
    cookies.ensure_csrf_cookie(request, response, settings)
    return _me_response(service, user, settings)


@router.post("/login", response_model=MeResponse, response_model_exclude_none=True)
def login(
    body: LoginRequest,
    response: Response,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
) -> MeResponse:
    """Rate-limited login with session rotation (the presented token is revoked)."""
    _login_rate_limited(db, request, settings)
    service = AuthService(db, settings)
    presented = cookies.read_session_token(request, settings)
    if settings.identity_v2_enabled:
        user, token = identity_login.login(
            db,
            settings,
            email=body.email,
            password=body.password,
            mfa_code=body.mfa_code,
            rotate_token=presented,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    else:
        user, token = service.login(body.email, body.password, rotate_token=presented)
    cookies.set_session_cookie(
        response, settings, token=token, max_age_seconds=settings.session_lifetime_seconds
    )
    cookies.ensure_csrf_cookie(request, response, settings)
    return _me_response(service, user, settings)


@router.post("/change-password", response_model=OkResponse)
def change_password(
    body: ChangePasswordRequest,
    response: Response,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
    _: CsrfOk,
) -> OkResponse:
    """Signed-in password change (S4). Cookie-authenticated write ⇒ CSRF-checked.

    Verifies the current password, stores the new hash, revokes every OTHER
    session of the user and rotates the presented session so the caller stays
    signed in. Audit: auth.password_changed (actor = the user)."""
    service = AuthService(db, settings)
    token = service.change_password(
        user,
        current_password=body.current_password,
        new_password=body.new_password,
        presented_token=cookies.read_session_token(request, settings) or "",
    )
    cookies.set_session_cookie(
        response, settings, token=token, max_age_seconds=settings.session_lifetime_seconds
    )
    cookies.ensure_csrf_cookie(request, response, settings)
    return OkResponse()


@router.post("/logout", response_model=OkResponse)
def logout(
    response: Response,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
    _: CsrfOk,
) -> OkResponse:
    """Cookie-authenticated write ⇒ CSRF-checked. Revokes the presented session."""
    service = AuthService(db, settings)
    presented = cookies.read_session_token(request, settings)
    if settings.identity_v2_enabled and presented:
        owner = session_owner(db, presented)
        if owner is not None:
            record_audit(
                db,
                action="auth.logout",
                tenant_id=None,
                actor_user_id=owner,
                target_type="user",
                target_id=str(owner),
            )
    service.logout(token=presented)
    cookies.clear_session_cookie(response, settings)
    return OkResponse()


@router.get("/me", response_model=MeResponse, response_model_exclude_none=True)
def me(
    response: Response,
    request: Request,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUser,
) -> MeResponse:
    cookies.ensure_csrf_cookie(request, response, settings)
    service = AuthService(db, settings)
    return _me_response(service, user, settings)


def _me_response(service: AuthService, user: User, settings: Settings) -> MeResponse:
    memberships = [
        MembershipOut(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_slug=tenant.slug,
            role=membership.role,
        )
        for membership, tenant in service.memberships_of(user.id)
    ]
    agency = user.organization_limit > 1 and not user.is_platform_staff
    return MeResponse(
        organization_limit=user.organization_limit if agency else None,
        organizations_used=organizations_used(service.db, user.id) if agency else None,
        id=user.id,
        email=user.email,
        is_platform_staff=user.is_platform_staff,
        memberships=memberships,
        email_verified=(
            email_verification.is_verified(user) if settings.email_verification_enabled else None
        ),
    )


@router.post("/verify-email", response_model=OkResponse)
def verify_email(
    body: VerifyEmailRequest, request: Request, db: DbSession, settings: CurrentSettings
) -> OkResponse:
    """Consume a verification token (POST, never GET: mail scanners prefetch links)."""
    _verification_enabled(settings)
    email_verification.confirm(db, settings, token=body.token, ip=client_ip(request))
    return OkResponse()


@router.post("/verify-email/resend")
def resend_verification(
    request: Request, db: DbSession, settings: CurrentSettings, user: CurrentUser, _: CsrfOk
) -> dict[str, str]:
    """Resend for the signed-in user only; limited per user and per IP."""
    _verification_enabled(settings)
    message = email_verification.resend(db, settings, user, ip=client_ip(request))
    return {"message": message}


def _verification_enabled(settings: Settings) -> None:
    if not settings.email_verification_enabled:
        raise ApiError(404, "NOT_FOUND", "Resource not found.")
