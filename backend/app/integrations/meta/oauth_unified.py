"""Instagram API with Unified Login (Facebook Login for Business).

Verified against
https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started
Login URL uses the Meta app ID and a configuration `config_id`; the returned
code is exchanged on graph.facebook.com with the Meta app secret for a Business
Integration System User token. `/me` is the system user, so the Instagram
accounts come from `/me/assigned_instagram_accounts`.
"""
import logging
from urllib.parse import urlencode

import httpx

from app.core.config import settings
from app.integrations.meta.errors import MetaAPIError
from app.integrations.meta.oauth import _raise_meta_error

logger = logging.getLogger(__name__)

LOGIN_BASE = "https://www.facebook.com/dialog/oauth"
GRAPH_BASE = "https://graph.facebook.com"
WEBHOOK_FIELDS = "comments,messages,messaging_postbacks,message_reactions"


def build_unified_login_url(state: str, redirect_uri: str) -> str:
    if not settings.INSTAGRAM_UNIFIED_CONFIG_ID:
        raise MetaAPIError("INSTAGRAM_UNIFIED_CONFIG_ID is not configured")
    query = urlencode({
        "client_id": settings.META_APP_ID,
        "config_id": settings.INSTAGRAM_UNIFIED_CONFIG_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
    })
    return f"{LOGIN_BASE}?{query}"


async def _get_json(url: str, params: dict, fallback: str, *, method: str = "GET") -> dict:
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.request(method, url, params=params)
    except httpx.HTTPError as exc:
        # Type only: the request URL carries the token.
        raise MetaAPIError(f"{fallback}: {type(exc).__name__}")
    try:
        data = response.json()
    except Exception:
        raise MetaAPIError("Invalid JSON response from Meta", status_code=response.status_code)
    if response.status_code >= 400 or "error" in data:
        _raise_meta_error(response, data, fallback)
    return data


async def exchange_unified_code(code: str, redirect_uri: str) -> dict:
    """Server-side code exchange. Returns {"access_token", ...}; no expiry is
    guaranteed (depends on the configuration)."""
    logger.info("Exchanging Unified Login code for access token")
    data = await _get_json(
        f"{GRAPH_BASE}/{settings.META_GRAPH_API_VERSION}/oauth/access_token",
        {
            "client_id": settings.META_APP_ID,
            "client_secret": settings.META_APP_SECRET,
            "redirect_uri": redirect_uri,
            "code": code,
        },
        "Unified Login code exchange failed",
    )
    if "access_token" not in data:
        raise MetaAPIError("No access_token in Unified Login response", response_body=data)
    return data


async def fetch_client_business_id(access_token: str) -> str:
    data = await _get_json(
        f"{GRAPH_BASE}/{settings.META_GRAPH_API_VERSION}/me",
        {"fields": "client_business_id", "access_token": access_token},
        "Could not read the client business",
    )
    return str(data.get("client_business_id") or data.get("id") or "")


async def fetch_assigned_accounts(access_token: str) -> list[dict]:
    data = await _get_json(
        f"{GRAPH_BASE}/{settings.META_GRAPH_API_VERSION}/me/assigned_instagram_accounts",
        {"fields": "id,username", "access_token": access_token},
        "Could not list the shared Instagram accounts",
    )
    return [
        {"ig_user_id": str(item["id"]), "username": item.get("username") or ""}
        for item in data.get("data", [])
        if item.get("id")
    ]


async def subscribe_account(access_token: str, ig_user_id: str) -> None:
    """POST /{ig-user-id}/subscribed_apps so webhooks are delivered for it."""
    logger.info("Subscribing Instagram account to webhooks", extra={"ig_user_id": ig_user_id})
    data = await _get_json(
        f"{GRAPH_BASE}/{settings.META_GRAPH_API_VERSION}/{ig_user_id}/subscribed_apps",
        {"subscribed_fields": WEBHOOK_FIELDS, "access_token": access_token},
        "Instagram webhook subscription failed",
        method="POST",
    )
    if data.get("success") is False:
        raise MetaAPIError("Instagram webhook subscription was refused", response_body=data)
