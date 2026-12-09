"""WhatsApp Embedded Signup server calls (Many ``whatsapp_oauth.py``).

Embedded Signup is a client-side ``FB.login()`` popup with a ``config_id``: the browser gets
an authorization ``code`` (and the WABA / phone number ids through a postMessage event).
This module does the server side only: code exchange, long-lived token, the WABA grant
check, phone-number metadata and the app subscription that turns on webhooks.
Every call raises ``GraphOAuthError`` (a ``GraphError``) on failure.
"""

from __future__ import annotations

import logging
from typing import Any

from app.meta.graph._oauth import expect_ok, require_access_token, require_app_credentials
from app.meta.graph.config import GraphConfig
from app.meta.graph.transport import GraphTransport

logger = logging.getLogger(__name__)


class WhatsappOAuthClient:
    def __init__(self, transport: GraphTransport, config: GraphConfig) -> None:
        require_app_credentials(config)
        self._transport = transport
        self._config = config

    def _secrets(self, *tokens: str) -> tuple[str, ...]:
        return (*tokens, self._config.app_secret.get_secret_value())

    def fetch_waba_grant(
        self, access_token: str, waba_id: str
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Read the WABA and its phone numbers with the customer's token.

        Browser-supplied ids are selectors only: the caller checks the returned ids.
        """
        results: list[dict[str, Any]] = []
        for path in (f"/{waba_id}", f"/{waba_id}/phone_numbers"):
            response = self._transport.request(
                "GET", path, params={"fields": "id"}, token=access_token, token_location="query"
            )
            results.append(
                expect_ok(
                    response,
                    "Provider WABA grant verification failed",
                    secrets=self._secrets(access_token),
                    invalid_json_message="Invalid provider grant response",
                    keep_status_on_invalid_json=False,
                )
            )
        phones = results[1].get("data")
        rows = phones if isinstance(phones, list) else []
        return results[0], [dict(row) for row in rows if isinstance(row, dict)]

    def exchange_code_for_token(self, code: str) -> dict[str, Any]:
        """Embedded Signup ``code`` to a customer-scoped token (no ``redirect_uri``)."""
        logger.info("Exchanging WhatsApp Embedded Signup code for access token")
        response = self._transport.request(
            "GET",
            "/oauth/access_token",
            params={
                "client_id": self._config.app_id,
                "client_secret": self._config.app_secret.get_secret_value(),
                "code": code,
            },
        )
        data = expect_ok(
            response, "WhatsApp OAuth code exchange failed", secrets=self._secrets(code)
        )
        require_access_token(response, data, "No access_token in WhatsApp token response")
        return data

    def exchange_for_long_lived_token(self, short_lived_token: str) -> dict[str, Any]:
        """Short-lived user token to a long-lived one (about 60 days)."""
        logger.info("Exchanging WhatsApp short-lived token for long-lived token")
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
            "WhatsApp long-lived token exchange failed",
            secrets=self._secrets(short_lived_token),
        )
        require_access_token(
            response, data, "No access_token in WhatsApp long-lived token response"
        )
        return data

    def fetch_phone_number_metadata(
        self, access_token: str, phone_number_id: str
    ) -> dict[str, Any]:
        """``GET /{phone_number_id}?fields=display_phone_number,verified_name``."""
        logger.info("Fetching WhatsApp phone number metadata")
        response = self._transport.request(
            "GET",
            f"/{phone_number_id}",
            params={"fields": "display_phone_number,verified_name"},
            token=access_token,
            token_location="query",
        )
        return expect_ok(
            response,
            "Failed to fetch WhatsApp phone number metadata",
            secrets=self._secrets(access_token),
        )

    def subscribe_app_to_waba(self, access_token: str, waba_id: str) -> None:
        """``POST /{waba_id}/subscribed_apps``: once per WABA, or no webhooks arrive."""
        logger.info("Subscribing app to WhatsApp Business Account")
        response = self._transport.request(
            "POST", f"/{waba_id}/subscribed_apps", token=access_token, token_location="query"
        )
        expect_ok(
            response,
            "Failed to subscribe app to WhatsApp Business Account",
            secrets=self._secrets(access_token),
        )
