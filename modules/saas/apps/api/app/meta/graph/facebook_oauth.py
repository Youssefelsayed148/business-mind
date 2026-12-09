"""Facebook Login for Business server calls (Many ``facebook_oauth.py``).

``FB.login()`` hands the user token to the browser, so the server first checks it with
``debug_token`` (app token) and rejects tokens issued to another app. Then: long-lived
token, the granted Pages (``/me/accounts``, each with its own Page token) and the app
subscription per Page. Every call raises ``GraphOAuthError`` (a ``GraphError``) on failure.
"""

from __future__ import annotations

import logging
from typing import Any

from app.meta.graph._oauth import expect_ok, require_access_token, require_app_credentials
from app.meta.graph.config import GraphConfig
from app.meta.graph.errors import GraphOAuthError
from app.meta.graph.transport import GraphTransport

logger = logging.getLogger(__name__)

PAGE_SUBSCRIBED_FIELDS = "feed,messages,messaging_postbacks"


class FacebookOAuthClient:
    def __init__(self, transport: GraphTransport, config: GraphConfig) -> None:
        require_app_credentials(config)
        self._transport = transport
        self._config = config

    def _secrets(self, *tokens: str) -> tuple[str, ...]:
        return (*tokens, self._config.app_secret.get_secret_value())

    def verify_user_access_token(self, user_access_token: str) -> dict[str, Any]:
        """Check a browser-supplied user token with ``GET /debug_token`` (app token).

        Returns the ``data`` object; raises unless it is valid and issued to our app id.
        """
        logger.info("Verifying Facebook user access token")
        response = self._transport.request(
            "GET",
            "/debug_token",
            params={"input_token": user_access_token},
            token=self._config.app_access_token(),
            token_location="query",
        )
        data = expect_ok(
            response,
            "Facebook token verification failed",
            secrets=self._secrets(user_access_token),
        )
        info = data.get("data")
        info = dict(info) if isinstance(info, dict) else {}
        if not info.get("is_valid") or str(info.get("app_id")) != str(self._config.app_id):
            raise GraphOAuthError(
                "Facebook access token is invalid or was not issued to this app",
                status_code=response.status_code,
            )
        return info

    def exchange_for_long_lived_token(self, short_lived_token: str) -> dict[str, Any]:
        """Short-lived user token to a long-lived one (about 60 days)."""
        logger.info("Exchanging Facebook short-lived token for long-lived token")
        response = self._transport.request(
            "GET",
            "/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": self._config.app_id,
                "client_secret": self._config.app_secret.get_secret_value(),
                "fb_exchange_token": short_lived_token,
            },
        )
        data = expect_ok(
            response,
            "Facebook long-lived token exchange failed",
            secrets=self._secrets(short_lived_token),
        )
        require_access_token(
            response, data, "No access_token in Facebook long-lived token response"
        )
        return data

    def list_granted_pages(self, user_access_token: str) -> list[dict[str, Any]]:
        """``GET /me/accounts``: the granted Pages with ``id``, ``name`` and Page token."""
        logger.info("Listing Facebook Pages granted during Login for Business")
        response = self._transport.request(
            "GET",
            "/me/accounts",
            params={"fields": "id,name,access_token"},
            token=user_access_token,
            token_location="query",
        )
        data = expect_ok(
            response, "Failed to list Facebook Pages", secrets=self._secrets(user_access_token)
        )
        pages = data.get("data")
        rows = pages if isinstance(pages, list) else []
        return [dict(row) for row in rows if isinstance(row, dict)]

    def subscribe_app_to_page(self, page_access_token: str, page_id: str) -> None:
        """``POST /{page_id}/subscribed_apps`` for feed, messages and postbacks."""
        logger.info("Subscribing app to Facebook Page")
        response = self._transport.request(
            "POST",
            f"/{page_id}/subscribed_apps",
            params={"subscribed_fields": PAGE_SUBSCRIBED_FIELDS},
            token=page_access_token,
            token_location="query",
        )
        expect_ok(
            response,
            "Failed to subscribe app to Facebook Page",
            secrets=self._secrets(page_access_token),
        )
