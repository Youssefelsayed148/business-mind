"""OAuth endpoints (API host) and the consent calls the web app makes for a signed-in person.

Everything answers 404 unless both ``MCP_ENABLED`` and ``MCP_OAUTH_ENABLED`` are on.
"""

import json
from typing import Annotated, Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session as OrmSession
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, RedirectResponse, Response

from app.auth import cookies
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.ratelimit import client_ip, enforce_or_429
from app.core.tenancy import CurrentUserDep
from app.db.session import get_session
from app.mcp_access import oauth

_NO_STORE = {"Cache-Control": "no-store"}
_MAX_BODY = 16_384
_CONSENT = "/api/v1/account/oauth"


def oauth_only(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not (settings.mcp_enabled and settings.mcp_oauth_enabled):
        raise StarletteHTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["mcp"], dependencies=[Depends(oauth_only)])

DbSession = Annotated[OrmSession, Depends(get_session)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]


def _error(error: oauth.OAuthError) -> JSONResponse:
    return JSONResponse(
        {"error": error.error, "error_description": error.description}, error.status, _NO_STORE
    )


def _limit(db: OrmSession, request: Request, name: str, limit: int, window: int) -> None:
    enforce_or_429(
        db,
        key=f"oauth:{name}:{client_ip(request)}",
        limit=limit,
        window_seconds=window,
        message="Too many requests. Try again later.",
    )
    db.commit()


@router.get("/.well-known/oauth-protected-resource", include_in_schema=False)
@router.get("/.well-known/oauth-protected-resource/mcp", include_in_schema=False)
def protected_resource(settings: CurrentSettings) -> dict[str, Any]:
    return {
        "resource": oauth.resource(settings),
        "authorization_servers": [oauth.issuer(settings)],
        "scopes_supported": [oauth.SCOPE],
        "bearer_methods_supported": ["header"],
    }


@router.get("/.well-known/oauth-authorization-server", include_in_schema=False)
def server_metadata(settings: CurrentSettings) -> dict[str, Any]:
    base = oauth.issuer(settings)
    return {
        "issuer": base,
        "authorization_endpoint": base + "/oauth/authorize",
        "token_endpoint": base + "/oauth/token",
        "registration_endpoint": base + "/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
        "scopes_supported": [oauth.SCOPE],
    }


async def _body(request: Request) -> bytes:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "The request is too large.")
    return body


RawBody = Annotated[bytes, Depends(_body)]


@router.post("/oauth/register", include_in_schema=False)
def register(request: Request, raw: RawBody, db: DbSession) -> Response:
    _limit(db, request, "register", 20, 3600)
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return _error(oauth.OAuthError("invalid_client_metadata", "A JSON object is required."))
    try:
        client = oauth.register_client(db, data)
    except oauth.OAuthError as error:
        return _error(error)
    return JSONResponse(
        {
            "client_id": client.client_id,
            "client_name": client.name,
            "redirect_uris": client.redirect_uris,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
        201,
        _NO_STORE,
    )


@router.get("/oauth/authorize", include_in_schema=False)
def authorize(request: Request, db: DbSession, settings: CurrentSettings) -> Response:
    """Check the request, then hand the person to the consent page of the web app."""
    _limit(db, request, "authorize", 60, 60)
    params = dict(request.query_params)
    try:
        oauth.check_request(db, settings, params)
    except oauth.OAuthError as error:
        return _error(error)
    keep = (
        "client_id",
        "redirect_uri",
        "response_type",
        "code_challenge",
        "code_challenge_method",
        "resource",
        "state",
    )
    query = urlencode({name: params[name] for name in keep if name in params})
    page = f"{settings.public_base_url.rstrip('/')}/connect/assistant?{query}"
    return RedirectResponse(page, 302, headers=_NO_STORE)


@router.post("/oauth/token", include_in_schema=False)
def token(request: Request, raw: RawBody, db: DbSession, settings: CurrentSettings) -> Response:
    _limit(db, request, "token", 60, 60)
    form = dict(parse_qsl(raw.decode("utf-8", "replace")))
    try:
        if form.get("grant_type") == "authorization_code":
            body = oauth.exchange_code(db, settings, form)
        elif form.get("grant_type") == "refresh_token":
            body = oauth.refresh(db, form)
        else:
            raise oauth.OAuthError("unsupported_grant_type", "Unsupported grant type.")
    except oauth.OAuthError as error:
        db.rollback()
        return _error(error)
    return JSONResponse(body, headers=_NO_STORE)


class ConsentRequest(BaseModel):
    """The authorization request as the consent page received it."""

    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(max_length=300)
    redirect_uri: str = Field(max_length=500)
    response_type: str = Field(default="code", max_length=20)
    code_challenge: str = Field(max_length=128)
    code_challenge_method: str = Field(max_length=10)
    resource: str | None = Field(default=None, max_length=500)
    state: str | None = Field(default=None, max_length=1000)


class ApproveRequest(ConsentRequest):
    access_level: Literal["read", "write", "owner"]
    areas: list[Literal["bots", "channels", "campaigns", "inbox", "team"]] = Field(
        default_factory=list, max_length=10
    )
    tenant_ids: list[UUID] = Field(min_length=1, max_length=100)


class ConsentOut(BaseModel):
    client_name: str
    redirect_host: str


class RedirectOut(BaseModel):
    redirect_to: str


def _checked(
    db: OrmSession, settings: Settings, body: ConsentRequest
) -> oauth.AuthorizationRequest:
    params = body.model_dump(exclude={"access_level", "tenant_ids", "areas"}, exclude_none=True)
    try:
        return oauth.check_request(db, settings, params)
    except oauth.OAuthError as error:
        raise ApiError(400, "OAUTH_REQUEST_INVALID", error.description) from None


@router.post(_CONSENT + "/check", response_model=ConsentOut)
def check(
    body: ConsentRequest,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUserDep,
    _csrf: CsrfOk,
) -> ConsentOut:
    found = _checked(db, settings, body)
    return ConsentOut(
        client_name=found.client.name, redirect_host=urlsplit(found.redirect_uri).netloc
    )


@router.post(_CONSENT + "/approve", response_model=RedirectOut)
def approve(
    body: ApproveRequest,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUserDep,
    _csrf: CsrfOk,
) -> RedirectOut:
    found = _checked(db, settings, body)
    to = oauth.approve(
        db,
        settings,
        user,
        found,
        access_level=body.access_level,
        tenant_ids=body.tenant_ids,
        areas=list(body.areas),
    )
    return RedirectOut(redirect_to=to)


@router.post(_CONSENT + "/deny", response_model=RedirectOut)
def deny(
    body: ConsentRequest,
    db: DbSession,
    settings: CurrentSettings,
    user: CurrentUserDep,
    _csrf: CsrfOk,
) -> RedirectOut:
    found = _checked(db, settings, body)
    return RedirectOut(redirect_to=oauth.redirect_back(settings, found, error="access_denied"))
