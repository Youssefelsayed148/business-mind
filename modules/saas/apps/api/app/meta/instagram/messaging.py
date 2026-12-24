"""Instagram messaging Graph calls (D5b), logic carried from Many
`integrations/meta/messaging.py` (`MetaMessagingClient`; read only).

All sends are `POST /{ig-user-id}/messages` with the account token in the `access_token`
query parameter, as in Many: a private reply or the follow-prompt card targets
`recipient.comment_id` (Meta allows one per comment), a direct message or a re-sent card targets
`recipient.id` (an Instagram-scoped id inside the 24-hour window). The host depends on how the
account was connected (D5a decision 1): Unified Login tokens work on `graph.facebook.com`,
Instagram Login tokens only on `graph.instagram.com` (Many chose it with one global flag).

Sends never raise for Meta or transport failures: they return a `GraphSendResult` with Many's
classification. Lookups (follow status, sender username) return None when inconclusive. Tokens
never reach a log.
"""

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import MetaChannelAccount
from app.meta.credentials import CredentialMissing, read_credential
from app.meta.graph import GraphConfig, GraphSendResult, GraphTransport
from app.meta.graph.errors import GraphTransportError
from app.meta.graph.results import send_result_from_response, send_result_from_transport_error
from app.meta.instagram import client as graph_client

logger = logging.getLogger(__name__)

ACCESS_TOKEN = "access_token"
FOLLOW_CHECK_PREFIX = "FOLLOW_CHECK:"
FOLLOW_BUTTON_LABEL = "I'm following!"
PROFILE_BUTTON_LABEL = "Visit profile"
# Meta's limits: 80 characters for a card's title and subtitle, 20 for a button title.
CARD_TEXT_LIMIT = 80
BUTTON_LABEL_LIMIT = 20
# Instagram usernames are at most 30 characters; anything longer is cut, never trusted.
MAX_USERNAME_LENGTH = 120


def is_web_url(value: str | None) -> bool:
    return (value or "").strip().lower().startswith("https://")


def _message_id(body: Mapping[str, Any]) -> object:
    return body.get("id") or body.get("message_id")


class InstagramMessagingClient:
    def __init__(self, transport: GraphTransport, config: GraphConfig) -> None:
        self._transport = transport
        self._config = config

    def _post(
        self, operation: str, access_token: str, path: str, payload: dict[str, Any]
    ) -> GraphSendResult:
        try:
            response = self._transport.request(
                "POST", path, json=payload, token=access_token, token_location="query"
            )
        except GraphTransportError as exc:
            return send_result_from_transport_error(
                exc, timeout_message="Request timed out", logger=logger, operation=operation
            )
        return send_result_from_response(
            response,
            access_token=access_token,
            fallback_message="Instagram API error",
            logger=logger,
            operation=operation,
            message_id=_message_id,
        )

    def send_private_reply(
        self, access_token: str, ig_user_id: str, comment_id: str, text: str
    ) -> GraphSendResult:
        """Private reply to a comment; Meta allows one per comment."""
        if self._config.mock_sends:
            mock_id = f"mock_ig_message_{comment_id}"
            return GraphSendResult(
                success=True, provider_message_id=mock_id, raw_response={"message_id": mock_id}
            )
        payload = {"recipient": {"comment_id": comment_id}, "message": {"text": text}}
        return self._post("ig_send_private_reply", access_token, f"/{ig_user_id}/messages", payload)

    def send_direct_message(
        self, access_token: str, ig_user_id: str, recipient_id: str, text: str
    ) -> GraphSendResult:
        """Plain text to an Instagram-scoped id in an open conversation."""
        if self._config.mock_sends:
            mock_id = f"mock_ig_dm_{recipient_id}"
            return GraphSendResult(
                success=True,
                provider_message_id=mock_id,
                raw_response={"recipient_id": recipient_id, "message_id": mock_id},
            )
        payload = {"recipient": {"id": recipient_id}, "message": {"text": text}}
        return self._post(
            "ig_send_direct_message", access_token, f"/{ig_user_id}/messages", payload
        )

    def send_follow_prompt_card(
        self,
        access_token: str,
        ig_user_id: str,
        *,
        title: str,
        description: str,
        postback_ref: str,
        comment_id: str | None = None,
        recipient_id: str | None = None,
        profile_url: str | None = None,
        button_label: str | None = None,
        profile_label: str | None = None,
    ) -> GraphSendResult:
        """The follow-prompt card: a generic template with a link to the profile (when there is
        one) and a postback button whose payload is `FOLLOW_CHECK:{postback_ref}`. First sent as
        the comment's private reply; re-sent to the person (`recipient.id`) after a tap that could
        not confirm the follow. Texts are cut to Meta's limits: older automations may hold longer
        ones, which Meta refuses."""
        if self._config.mock_sends:
            mock_id = f"mock_ig_follow_prompt_{postback_ref}"
            return GraphSendResult(
                success=True, provider_message_id=mock_id, raw_response={"message_id": mock_id}
            )
        if recipient_id:
            recipient: dict[str, str] = {"id": recipient_id}
        elif comment_id:
            recipient = {"comment_id": comment_id}
        else:
            raise ValueError("A follow prompt needs a comment id or a recipient id.")
        buttons = [
            {
                "type": "postback",
                "title": ((button_label or "").strip() or FOLLOW_BUTTON_LABEL)[:BUTTON_LABEL_LIMIT],
                "payload": f"{FOLLOW_CHECK_PREFIX}{postback_ref}",
            }
        ]
        if profile_url and is_web_url(profile_url):
            label = (profile_label or "").strip() or PROFILE_BUTTON_LABEL
            buttons.insert(
                0,
                {
                    "type": "web_url",
                    "title": label[:BUTTON_LABEL_LIMIT],
                    "url": profile_url.strip(),
                },
            )
        payload = {
            "recipient": recipient,
            "message": {
                "attachment": {
                    "type": "template",
                    "payload": {
                        "template_type": "generic",
                        "elements": [
                            {
                                "title": title[:CARD_TEXT_LIMIT],
                                "subtitle": description[:CARD_TEXT_LIMIT],
                                "buttons": buttons,
                            }
                        ],
                    },
                }
            },
        }
        return self._post("ig_send_follow_prompt", access_token, f"/{ig_user_id}/messages", payload)

    def reply_to_comment(self, access_token: str, comment_id: str, text: str) -> GraphSendResult:
        """Public reply under the comment (`POST /{comment-id}/replies`)."""
        if self._config.mock_sends:
            mock_id = f"mock_ig_comment_reply_{comment_id}"
            return GraphSendResult(success=True, provider_message_id=mock_id)
        return self._post(
            "ig_reply_to_comment", access_token, f"/{comment_id}/replies", {"message": text}
        )

    def is_following(self, access_token: str, ig_scoped_id: str) -> bool | None:
        """`GET /{igsid}?fields=is_user_follow_business`. True/False, or None when the answer is
        unusable (no consent yet, network, token); callers treat None as "not confirmed"."""
        if self._config.mock_sends:
            return True
        try:
            response = self._transport.request(
                "GET",
                f"/{ig_scoped_id}",
                params={"fields": "is_user_follow_business"},
                token=access_token,
                token_location="query",
            )
        except GraphTransportError as exc:
            logger.warning(
                "Instagram follow-status check transport error",
                extra={"error_type": type(exc).__name__},
            )
            return None
        body = response.body
        if response.is_error or not isinstance(body, Mapping):
            logger.warning(
                "Instagram follow-status check failed", extra={"status_code": response.status_code}
            )
            return None
        value = body.get("is_user_follow_business")
        return value if isinstance(value, bool) else None

    def get_username(self, access_token: str, ig_scoped_id: str) -> str | None:
        """Many `get_username`: `GET /{igsid}?fields=username` (Instagram User Profile API,
        available for a person who has messaged the account). None on any failure or in mock
        mode; callers treat None as "unknown" and never fail on it."""
        if self._config.mock_sends:
            return None
        try:
            response = self._transport.request(
                "GET",
                f"/{ig_scoped_id}",
                params={"fields": "username"},
                token=access_token,
                token_location="query",
            )
        except GraphTransportError as exc:
            logger.warning(
                "Instagram username lookup transport error",
                extra={"error_type": type(exc).__name__},
            )
            return None
        body = response.body
        if response.is_error or not isinstance(body, Mapping):
            logger.warning(
                "Instagram username lookup failed", extra={"status_code": response.status_code}
            )
            return None
        username = body.get("username")
        if not isinstance(username, str):
            return None
        username = username.strip()
        return username[:MAX_USERNAME_LENGTH] if username else None


def login_mode(account: MetaChannelAccount) -> str:
    return "unified" if (account.settings or {}).get("login") == "unified" else "instagram"


@contextmanager
def messaging_client(
    settings: Settings, account: MetaChannelAccount
) -> Iterator[InstagramMessagingClient]:
    """A client on the host that accepts this account's token (raises ValueError on an invalid
    Graph configuration)."""
    if login_mode(account) == "unified":
        config = graph_client.graph_config(settings)
        host: graph_client.Host = "facebook"
    else:
        config = graph_client.instagram_login_config(settings)
        host = "instagram_versioned"
    with graph_client.graph_transport(config, host) as transport:
        yield InstagramMessagingClient(transport, config)


def account_token(db: OrmSession, settings: Settings, account: MetaChannelAccount) -> str | None:
    """The account's decrypted token, or None when it is missing or cannot be decrypted."""
    try:
        return read_credential(
            db,
            tenant_id=account.tenant_id,
            connection_id=account.connection_id,
            kind=ACCESS_TOKEN,
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        return None


def lookup_username(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, ig_scoped_id: str
) -> str | None:
    """Best effort (Many's cold-DM lookup): the sender's @username, or None. Never raises, so a
    failed lookup can never drop the message it was made for."""
    try:
        token = account_token(db, settings, account)
        if not token:
            return None
        with messaging_client(settings, account) as client:
            return client.get_username(token, ig_scoped_id)
    except Exception:  # noqa: BLE001 - the inbound message must go through without a name
        logger.warning("Instagram username lookup raised; continuing without a username")
        return None
