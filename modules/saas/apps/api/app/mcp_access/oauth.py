"""OAuth 2.1 for assistants (docs/PLAN-MCP-WRITE-OAUTH.md): public clients, code + PKCE.

A finished sign-in is an ``api_tokens`` row: the access token lasts one hour, the refresh
token rotates on every use, and the connection ends after 90 days or when revoked.
"""

import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session as OrmSession

from app.auth.security import generate_session_token, hash_token
from app.core.audit import record_audit
from app.core.config import Settings
from app.core.errors import ApiError
from app.db.models import ApiToken, ApiTokenTenant, OAuthClient, OAuthCode, User
from app.mcp_access import tokens

ACCESS_LIFETIME = timedelta(hours=1)
CODE_LIFETIME = timedelta(minutes=2)
SCOPE = "mcp"
# Only these hosts may describe themselves with a client metadata document (no other fetch).
METADATA_HOSTS = frozenset({"claude.ai", "chatgpt.com"})
_FIXED_REDIRECTS = frozenset(
    {
        "https://claude.ai/api/mcp/auth_callback",
        "https://chatgpt.com/connector_platform_oauth_redirect",
    }
)
_CHATGPT_CALLBACK = re.compile(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]{1,200}")
_LOOPBACK = frozenset({"localhost", "127.0.0.1"})
_PKCE = re.compile(r"[A-Za-z0-9._~-]{43,128}")
_MAX_METADATA_BYTES = 32_768


class OAuthError(Exception):
    """An RFC 6749 error answered as JSON."""

    def __init__(self, error: str, description: str, status: int = 400) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status


@dataclass(frozen=True)
class AuthorizationRequest:
    client: OAuthClient
    redirect_uri: str
    code_challenge: str
    state: str | None


def issuer(settings: Settings) -> str:
    return settings.mcp_public_base_url.rstrip("/")


def resource(settings: Settings) -> str:
    return issuer(settings) + "/mcp"


def _loopback(uri: str) -> tuple[str, str] | None:
    """(host, path) for an http loopback redirect; the port is free (RFC 8252)."""
    parts = urlsplit(uri)
    if parts.scheme != "http" or parts.fragment or parts.username or parts.password:
        return None
    if parts.hostname not in _LOOPBACK:
        return None
    return parts.hostname, parts.path


def allowed_redirect(uri: str) -> bool:
    if len(uri) > 500 or "\\" in uri or any(ord(c) <= 32 for c in uri):
        return False
    if uri in _FIXED_REDIRECTS or _CHATGPT_CALLBACK.fullmatch(uri):
        return True
    return _loopback(uri) is not None


def _redirect_matches(registered: list[str], uri: str) -> bool:
    if not allowed_redirect(uri):
        return False
    if uri in registered:
        return True
    wanted = _loopback(uri)
    return wanted is not None and any(_loopback(item) == wanted for item in registered)


def _redirect_list(value: Any) -> list[str]:
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= 10
        or not all(isinstance(item, str) and allowed_redirect(item) for item in value)
    ):
        raise OAuthError("invalid_redirect_uri", "A redirect URI is not allowed.")
    return list(value)


def _client_name(value: Any) -> str:
    text = " ".join(str(value or "").split())[:80]
    return text or "Assistant"


def register_client(db: OrmSession, body: dict[str, Any]) -> OAuthClient:
    """Dynamic registration (RFC 7591) for public clients. Commits."""
    if body.get("token_endpoint_auth_method") not in (None, "none"):
        raise OAuthError("invalid_client_metadata", "Only public clients are supported.")
    row = OAuthClient(
        client_id="bmc_" + generate_session_token(),
        name=_client_name(body.get("client_name")),
        redirect_uris=_redirect_list(body.get("redirect_uris")),
    )
    db.add(row)
    db.commit()
    return row


def fetch_metadata(url: str) -> dict[str, Any]:
    """One bounded GET without redirects. The caller has checked the host."""
    try:
        with httpx.Client(timeout=5.0, follow_redirects=False, trust_env=False) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise OAuthError("invalid_client", "Client metadata is not available.")
                body = b""
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > _MAX_METADATA_BYTES:
                        raise OAuthError("invalid_client", "Client metadata is too large.")
        data = json.loads(body)
    except (httpx.HTTPError, ValueError):
        raise OAuthError("invalid_client", "Client metadata could not be read.") from None
    if not isinstance(data, dict):
        raise OAuthError("invalid_client", "Client metadata could not be read.")
    return data


def _metadata_client(db: OrmSession, client_id: str) -> OAuthClient:
    parts = urlsplit(client_id)
    if (
        len(client_id) > 300
        or parts.scheme != "https"
        or parts.netloc not in METADATA_HOSTS
        or parts.path in ("", "/")
    ):
        raise OAuthError("invalid_client", "Unknown client.")
    data = fetch_metadata(client_id)
    if data.get("client_id") != client_id:
        raise OAuthError("invalid_client", "Client metadata does not match its address.")
    redirect_uris = _redirect_list(data.get("redirect_uris"))
    row = db.get(OAuthClient, client_id)
    if row is None:
        row = OAuthClient(client_id=client_id)
        db.add(row)
    row.name = _client_name(data.get("client_name"))
    row.redirect_uris = redirect_uris
    db.commit()
    return row


def check_request(
    db: OrmSession, settings: Settings, params: dict[str, str]
) -> AuthorizationRequest:
    """Validate an authorization request. Errors here must not redirect anywhere."""
    client_id = params.get("client_id", "")
    if client_id.startswith("https://"):
        client = _metadata_client(db, client_id)
    else:
        found = db.get(OAuthClient, client_id) if client_id else None
        if found is None:
            raise OAuthError("invalid_client", "Unknown client.")
        client = found
    redirect_uri = params.get("redirect_uri", "")
    if not _redirect_matches(client.redirect_uris, redirect_uri):
        raise OAuthError("invalid_request", "The redirect URI is not registered.")
    if params.get("response_type", "code") != "code":
        raise OAuthError("unsupported_response_type", "Only the code flow is supported.")
    challenge = params.get("code_challenge", "")
    if params.get("code_challenge_method") != "S256" or not _PKCE.fullmatch(challenge):
        raise OAuthError("invalid_request", "PKCE with S256 is required.")
    target = params.get("resource", "")
    if target and target.rstrip("/") != resource(settings):
        raise OAuthError("invalid_target", "Unknown resource.")
    state = params.get("state")
    if state is not None and len(state) > 1000:
        raise OAuthError("invalid_request", "State is too long.")
    return AuthorizationRequest(client, redirect_uri, challenge, state)


def redirect_back(settings: Settings, request: AuthorizationRequest, **values: str) -> str:
    if request.state is not None:
        values["state"] = request.state
    values["iss"] = issuer(settings)
    joiner = "&" if urlsplit(request.redirect_uri).query else "?"
    return request.redirect_uri + joiner + urlencode(values)


def approve(
    db: OrmSession,
    settings: Settings,
    user: User,
    request: AuthorizationRequest,
    *,
    access_level: str,
    tenant_ids: list[UUID],
    areas: list[str],
) -> str:
    """The signed-in person said yes: a one-time code. Returns where to send them. Commits."""
    wanted = tokens.check_grant(db, settings, user, access_level, tenant_ids)
    code = generate_session_token()
    db.add(
        OAuthCode(
            code_hash=hash_token(code),
            client_id=request.client.client_id,
            user_id=user.id,
            redirect_uri=request.redirect_uri,
            code_challenge=request.code_challenge,
            access_level=access_level,
            areas=sorted(set(areas)),
            tenant_ids=sorted(str(t) for t in wanted),
            expires_at=datetime.now(UTC) + CODE_LIFETIME,
        )
    )
    db.commit()
    return redirect_back(settings, request, code=code)


def _issue(row: ApiToken) -> dict[str, Any]:
    """Put a fresh access and refresh token on the connection."""
    access = tokens.TOKEN_MARKER + generate_session_token()
    refresh_token = "bmr_" + generate_session_token()
    now = datetime.now(UTC)
    access_until = min(now + ACCESS_LIFETIME, row.expires_at)
    row.token_hash = hash_token(access)
    row.prefix = access[:10]
    row.access_expires_at = access_until
    row.previous_refresh_hash = row.refresh_hash
    row.refresh_hash = hash_token(refresh_token)
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": int((access_until - now).total_seconds()),
        "refresh_token": refresh_token,
        "scope": SCOPE,
    }


def _grant_error(description: str = "The grant is invalid or has expired.") -> OAuthError:
    return OAuthError("invalid_grant", description)


def _s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def exchange_code(db: OrmSession, settings: Settings, form: dict[str, str]) -> dict[str, Any]:
    """``authorization_code`` grant. A code works once; a second use ends the connection."""
    code = db.scalar(
        select(OAuthCode)
        .where(OAuthCode.code_hash == hash_token(form.get("code", "")))
        .with_for_update()
    )
    if code is None or code.client_id != form.get("client_id"):
        raise _grant_error()
    now = datetime.now(UTC)
    if code.used_at is not None:
        used = db.get(ApiToken, code.token_id) if code.token_id else None
        if used is not None and used.revoked_at is None:
            used.revoked_at = now
            db.commit()
        raise _grant_error()
    verifier = form.get("code_verifier", "")
    if (
        code.expires_at <= now
        or code.redirect_uri != form.get("redirect_uri")
        or not _PKCE.fullmatch(verifier)
        or not hmac.compare_digest(_s256(verifier), code.code_challenge)
    ):
        raise _grant_error()
    target = form.get("resource", "")
    if target and target.rstrip("/") != resource(settings):
        raise OAuthError("invalid_target", "Unknown resource.")
    user = db.get(User, code.user_id)
    client = db.get(OAuthClient, code.client_id)
    if user is None or client is None or not user.is_active:
        raise _grant_error()
    try:
        wanted = tokens.check_grant(
            db, settings, user, code.access_level, [UUID(t) for t in code.tenant_ids]
        )
    except ApiError as error:
        raise _grant_error(error.message) from None
    row = ApiToken(
        user_id=user.id,
        name=client.name,
        access_level=code.access_level,
        areas=code.areas,
        expires_at=now + timedelta(days=tokens.MAX_LIFETIME_DAYS),
        oauth_client_id=client.client_id,
        token_hash="",
        prefix="",
    )
    body = _issue(row)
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
            metadata={"access_level": row.access_level, "via": "sign_in", "client": client.name},
        )
    code.used_at = now
    code.token_id = row.id
    db.commit()
    tokens.notify_new_connection(settings, user, client.name, row.access_level)
    return body


def refresh(db: OrmSession, form: dict[str, str]) -> dict[str, Any]:
    """``refresh_token`` grant with rotation. An old token used again ends the connection."""
    presented = hash_token(form.get("refresh_token", ""))
    row = db.scalar(
        select(ApiToken)
        .where(or_(ApiToken.refresh_hash == presented, ApiToken.previous_refresh_hash == presented))
        .with_for_update()
    )
    now = datetime.now(UTC)
    if (
        row is None
        or row.oauth_client_id != form.get("client_id")
        or row.revoked_at is not None
        or row.expires_at <= now
    ):
        raise _grant_error()
    if row.previous_refresh_hash == presented:
        row.revoked_at = now
        db.commit()
        raise _grant_error()
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.is_platform_staff:
        raise _grant_error()
    body = _issue(row)
    db.commit()
    return body
