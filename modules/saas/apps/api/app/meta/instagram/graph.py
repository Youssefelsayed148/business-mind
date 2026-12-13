"""Instagram Graph calls (logic carried from Many `integrations/meta/oauth.py`,
`oauth_unified.py`, `accounts.py` and `token_refresh.py`; those files are read only).

Every function takes an open `GraphTransport` already pinned to the right host (see
`client.py`) and raises `GraphOAuthError` (a `GraphError`) on any failure. Tokens travel in
the `access_token` query parameter as in Many and are redacted from every error message.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlencode

from app.meta.graph import GraphConfig, GraphTransport
from app.meta.graph._oauth import expect_ok, require_access_token, require_app_credentials
from app.meta.graph.errors import GraphOAuthError
from app.meta.graph.transport import GraphResponse

logger = logging.getLogger(__name__)

INSTAGRAM_AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
UNIFIED_LOGIN_URL = "https://www.facebook.com/dialog/oauth"
INSTAGRAM_LOGIN_SCOPES = (
    "instagram_business_basic,instagram_business_manage_messages,instagram_business_manage_comments"
)
WEBHOOK_FIELDS = "comments,messages,messaging_postbacks,message_reactions"
MEDIA_FIELDS = "id,caption,media_type,media_url,permalink,thumbnail_url,timestamp"
PROFILE_FIELDS = "id,user_id,username,name,account_type,profile_picture_url"


def _secrets(config: GraphConfig, *tokens: str) -> tuple[str, ...]:
    return (*tokens, config.app_secret.get_secret_value())


def _ok(
    response: GraphResponse, fallback: str, config: GraphConfig, *tokens: str
) -> dict[str, Any]:
    """`expect_ok` plus the api.instagram.com error shape (`error_type`, `error_message`)."""
    data = expect_ok(response, fallback, secrets=_secrets(config, *tokens))
    if "error_type" in data:
        raise GraphOAuthError(fallback, status_code=response.status_code, response_body=data)
    return data


# --- Login URLs (browser redirects; no HTTP call) ---------------------------------------------


def instagram_login_url(config: GraphConfig, state: str, redirect_uri: str) -> str:
    query = urlencode(
        {
            "client_id": config.app_id,
            "redirect_uri": redirect_uri,
            "scope": INSTAGRAM_LOGIN_SCOPES,
            "state": state,
            "response_type": "code",
        }
    )
    return f"{INSTAGRAM_AUTHORIZE_URL}?{query}"


def unified_login_url(config: GraphConfig, config_id: str, state: str, redirect_uri: str) -> str:
    query = urlencode(
        {
            "client_id": config.app_id,
            "config_id": config_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
        }
    )
    return f"{UNIFIED_LOGIN_URL}?{query}"


# --- Instagram Login (legacy): api.instagram.com and graph.instagram.com -----------------------


def exchange_code_for_short_lived_token(
    transport: GraphTransport, config: GraphConfig, code: str, redirect_uri: str
) -> dict[str, Any]:
    """`POST api.instagram.com/oauth/access_token` (host `instagram_api`)."""
    require_app_credentials(config)
    logger.info("Exchanging Instagram code for short-lived token")
    response = transport.request(
        "POST",
        "/oauth/access_token",
        data={
            "client_id": config.app_id,
            "client_secret": config.app_secret.get_secret_value(),
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code": code,
        },
    )
    data = _ok(response, "Instagram OAuth error", config, code)
    # Instagram Login wraps the token in a data array per the docs; some answers are flat.
    if "access_token" in data:
        return data
    rows = data.get("data")
    if isinstance(rows, list) and rows and isinstance(rows[0], dict) and "access_token" in rows[0]:
        return dict(rows[0])
    raise GraphOAuthError(
        "No access_token in Instagram token response",
        status_code=response.status_code,
        response_body=data,
    )


def exchange_for_long_lived_token(
    transport: GraphTransport, config: GraphConfig, short_lived_token: str
) -> dict[str, Any]:
    """`GET graph.instagram.com/access_token` (host `instagram`)."""
    require_app_credentials(config)
    logger.info("Exchanging Instagram short-lived token for long-lived token")
    response = transport.request(
        "GET",
        "/access_token",
        params={
            "grant_type": "ig_exchange_token",
            "client_secret": config.app_secret.get_secret_value(),
        },
        token=short_lived_token,
        token_location="query",
    )
    data = _ok(response, "Instagram long-lived token error", config, short_lived_token)
    require_access_token(response, data, "No access_token in Instagram long-lived token response")
    return data


def refresh_long_lived_token(
    transport: GraphTransport, config: GraphConfig, access_token: str
) -> dict[str, Any]:
    """`GET graph.instagram.com/refresh_access_token` (host `instagram`). The token must be
    long-lived, at least 24 hours old and unexpired; the new one lives 60 days."""
    logger.info("Refreshing Instagram long-lived token")
    response = transport.request(
        "GET",
        "/refresh_access_token",
        params={"grant_type": "ig_refresh_token"},
        token=access_token,
        token_location="query",
    )
    data = _ok(response, "Instagram token refresh failed", config, access_token)
    require_access_token(response, data, "No access_token in Instagram token refresh response")
    return data


def fetch_account_metadata(
    transport: GraphTransport, config: GraphConfig, access_token: str
) -> dict[str, Any]:
    """`GET graph.instagram.com/{version}/me` (host `instagram_versioned`)."""
    logger.info("Fetching Instagram account metadata")
    response = transport.request(
        "GET",
        "/me",
        params={"fields": PROFILE_FIELDS},
        token=access_token,
        token_location="query",
    )
    result = _ok(response, "Could not read the Instagram account", config, access_token)
    wrapped = result.get("data")
    data = wrapped[0] if isinstance(wrapped, list) and wrapped else result
    data = dict(data) if isinstance(data, dict) else {}
    ig_user_id = data.get("user_id") or data.get("id") or ""
    return {
        "ig_user_id": str(ig_user_id),
        "username": str(data.get("username") or ""),
    }


# --- Unified Login: graph.facebook.com ----------------------------------------------------


def exchange_unified_code(
    transport: GraphTransport, config: GraphConfig, code: str, redirect_uri: str
) -> dict[str, Any]:
    """`GET graph.facebook.com/{version}/oauth/access_token` (host `facebook`). No expiry is
    guaranteed for this business-integration system-user token."""
    require_app_credentials(config)
    logger.info("Exchanging Unified Login code for access token")
    response = transport.request(
        "GET",
        "/oauth/access_token",
        params={
            "client_id": config.app_id,
            "client_secret": config.app_secret.get_secret_value(),
            "redirect_uri": redirect_uri,
            "code": code,
        },
    )
    data = _ok(response, "Unified Login code exchange failed", config, code)
    require_access_token(response, data, "No access_token in Unified Login response")
    return data


def fetch_client_business_id(
    transport: GraphTransport, config: GraphConfig, access_token: str
) -> str:
    response = transport.request(
        "GET",
        "/me",
        params={"fields": "client_business_id"},
        token=access_token,
        token_location="query",
    )
    data = _ok(response, "Could not read the client business", config, access_token)
    return str(data.get("client_business_id") or data.get("id") or "")


def fetch_assigned_accounts(
    transport: GraphTransport, config: GraphConfig, access_token: str
) -> list[dict[str, str]]:
    response = transport.request(
        "GET",
        "/me/assigned_instagram_accounts",
        params={"fields": "id,username"},
        token=access_token,
        token_location="query",
    )
    data = _ok(response, "Could not list the shared Instagram accounts", config, access_token)
    rows = data.get("data")
    return [
        {"ig_user_id": str(item["id"]), "username": str(item.get("username") or "")}
        for item in (rows if isinstance(rows, list) else [])
        if isinstance(item, dict) and item.get("id")
    ]


def subscribe_account(
    transport: GraphTransport, config: GraphConfig, access_token: str, ig_user_id: str
) -> None:
    """`POST /{ig-user-id}/subscribed_apps` so webhooks are delivered for the account."""
    logger.info("Subscribing Instagram account to webhooks")
    response = transport.request(
        "POST",
        f"/{ig_user_id}/subscribed_apps",
        params={"subscribed_fields": WEBHOOK_FIELDS},
        token=access_token,
        token_location="query",
    )
    data = _ok(response, "Instagram webhook subscription failed", config, access_token)
    if data.get("success") is False:
        raise GraphOAuthError(
            "Instagram webhook subscription was refused",
            status_code=response.status_code,
            response_body=data,
        )


def fetch_linked_pages(
    transport: GraphTransport, config: GraphConfig, access_token: str
) -> list[dict[str, str]]:
    """`GET /me/accounts`: the granted Pages that have a linked Instagram account, each with
    its own Page token."""
    response = transport.request(
        "GET",
        "/me/accounts",
        params={"fields": "id,access_token,instagram_business_account", "limit": 100},
        token=access_token,
        token_location="query",
    )
    data = _ok(response, "Could not list the granted Pages", config, access_token)
    rows = data.get("data")
    pages: list[dict[str, str]] = []
    for item in rows if isinstance(rows, list) else []:
        if not isinstance(item, dict):
            continue
        linked = item.get("instagram_business_account")
        if item.get("id") and item.get("access_token") and isinstance(linked, dict):
            pages.append(
                {
                    "page_id": str(item["id"]),
                    "token": str(item["access_token"]),
                    "ig_user_id": str(linked.get("id") or ""),
                }
            )
    return pages


def subscribe_linked_page(
    transport: GraphTransport, config: GraphConfig, page_token: str, page_id: str
) -> None:
    """Subscribe the app to the linked Page with `messages`. Meta sends Instagram DMs only
    then. The POST replaces the Page's field list, so fields already there are kept (a
    Facebook connection of the same Page needs `feed`)."""
    path = f"/{page_id}/subscribed_apps"
    response = transport.request("GET", path, token=page_token, token_location="query")
    data = _ok(response, "Could not read the Page subscription", config, page_token)
    rows = data.get("data")
    fields = {"messages"}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and str(row.get("id")) == str(config.app_id):
            fields.update(str(name) for name in row.get("subscribed_fields") or [])
    logger.info("Subscribing the linked Page for Instagram messaging")
    response = transport.request(
        "POST",
        path,
        params={"subscribed_fields": ",".join(sorted(fields))},
        token=page_token,
        token_location="query",
    )
    data = _ok(response, "Page subscription failed", config, page_token)
    if data.get("success") is False:
        raise GraphOAuthError(
            "Page subscription was refused",
            status_code=response.status_code,
            response_body=data,
        )


# --- Media picker (both modes) --------------------------------------------------------------


def fetch_media(
    transport: GraphTransport,
    config: GraphConfig,
    access_token: str,
    *,
    unified: bool,
    ig_user_id: str,
    limit: int = 25,
    after: str | None = None,
) -> dict[str, Any]:
    """Published media for the post picker: `/{ig-user-id}/media` on graph.facebook.com in
    Unified mode, `/me/media` on graph.instagram.com otherwise. Media ids are Instagram's
    numeric ids, the same id space the comments webhook delivers."""
    params: dict[str, str | int] = {"fields": MEDIA_FIELDS, "limit": limit}
    if after:
        params["after"] = after
    response = transport.request(
        "GET",
        f"/{ig_user_id}/media" if unified else "/me/media",
        params=params,
        token=access_token,
        token_location="query",
    )
    result = _ok(response, "Could not load posts from Instagram", config, access_token)
    rows = result.get("data")
    media: list[dict[str, Any]] = []
    for item in rows if isinstance(rows, list) else []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        caption = str(item.get("caption") or "")
        media.append(
            {
                "media_id": str(item["id"]),
                "caption": caption,
                "label": caption[:80].strip() or "Untitled post",
                "media_type": str(item.get("media_type") or "unknown"),
                "media_url": item.get("media_url"),
                "permalink": item.get("permalink"),
                # Videos and reels have no media_url usable as an <img> src.
                "thumbnail_url": item.get("thumbnail_url") or item.get("media_url"),
                "timestamp": item.get("timestamp"),
            }
        )
    paging = result.get("paging")
    paging = paging if isinstance(paging, dict) else {}
    cursors = paging.get("cursors")
    cursors = cursors if isinstance(cursors, dict) else {}
    after_cursor = cursors.get("after")
    return {
        "media": media,
        "next_cursor": str(after_cursor) if paging.get("next") and after_cursor else None,
    }
