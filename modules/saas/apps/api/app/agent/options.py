"""Buttons and choices under an agent message.

An option is ``{"id", "label", "lang"}``, stored on the message that showed it:

* ``agent:yes|change|no:<action id>:<when proposed>``: written by the server under a summary.
* ``agent:pick:<nonce>:<n>``: a choice the model offered. It is only ever text: tapping a
  choice sends its label to the agent and can never confirm a request.

An id counts only in the conversation whose message showed it. Channels without buttons get a
numbered list in the text (``number`` is set), and the customer answers with the number.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import AgentAction, ChannelConnection, Conversation, Message

PREFIX = "agent:"
MAX_ID = 100
MIN_CHOICES, MAX_CHOICES = 2, 10
MAX_LABEL = 60
NATIVE_BUTTONS = ("whatsapp", "messenger")

Option = dict[str, Any]

_LABELS = {
    "yes": {"en": "Yes", "ar": "نعم"},
    "change": {"en": "Change it", "ar": "تعديل"},
    "no": {"en": "No", "ar": "لا"},
}
_NUMBER = re.compile(r"^\s*(\d{1,2})\s*[.)]?\s*$")


def stamp(action: AgentAction) -> int:
    """Changes each time the request is proposed again, so an older button is recognised."""
    return int(action.created_at.timestamp())


def confirm_options(action: AgentAction, language: str) -> list[Option]:
    lang = "ar" if language == "ar" else "en"
    return [
        {"id": f"{PREFIX}{kind}:{action.id}:{stamp(action)}", "label": label[lang], "lang": lang}
        for kind, label in _LABELS.items()
    ]


def choices(labels: list[str], language: str) -> list[Option]:
    nonce = secrets.token_hex(6)
    return [
        {"id": f"{PREFIX}pick:{nonce}:{index}", "label": label, "lang": language}
        for index, label in enumerate(labels)
    ]


def has_buttons(db: OrmSession, settings: Settings, conversation: Conversation) -> bool:
    """Website, and WhatsApp or Messenger accounts Business Mind sends to itself."""
    if conversation.source == "website":
        return True
    if conversation.channel not in NATIVE_BUTTONS or not settings.meta_native_enabled:
        return False
    mode = db.scalar(
        select(ChannelConnection.mode).where(
            ChannelConnection.tenant_id == conversation.tenant_id,
            ChannelConnection.id == conversation.connection_id,
        )
    )
    return mode == "native"


def as_numbers(options: list[Option]) -> tuple[list[Option], str]:
    numbered = [{**option, "number": n} for n, option in enumerate(options, 1)]
    return numbered, "\n".join(f"{o['number']}. {o['label']}" for o in numbered)


def tappable(message: Message) -> list[tuple[str, str]]:
    """(id, label) to send as buttons; empty when the text already lists numbers."""
    options = message.options or []
    if any("number" in option for option in options):
        return []
    return [(str(option["id"]), str(option["label"])) for option in options]


def resolve(db: OrmSession, conversation: Conversation, option_id: object) -> Option | None:
    if not isinstance(option_id, str) or not option_id.startswith(PREFIX):
        return None
    if len(option_id) > MAX_ID:
        return None
    message = db.scalar(
        select(Message)
        .where(
            Message.tenant_id == conversation.tenant_id,
            Message.conversation_id == conversation.id,
            Message.sender_type == "ai",
            Message.options.contains([{"id": option_id}]),
        )
        .limit(1)
    )
    if message is None:
        return None
    return next((o for o in message.options or [] if o["id"] == option_id), None)


def typed(
    db: OrmSession, conversation: Conversation, visitor_message: Message, text: str
) -> Option | None:
    """A typed number or label that answers the options in the last message sent.

    A typed "yes" is not matched here: ``ledger.find_plain`` has the stricter rules for it.
    """
    last = db.scalar(
        select(Message)
        .where(
            Message.tenant_id == conversation.tenant_id,
            Message.conversation_id == conversation.id,
            Message.sender_type.not_in(("visitor", "automation")),
            Message.created_at < visitor_message.created_at,
        )
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    if last is None or last.sender_type != "ai" or last.delivery_status == "failed":
        return None
    options = last.options or []
    number = _NUMBER.match(text)  # \d and int() also read Arabic digits
    if number is not None:
        return next((o for o in options if o.get("number") == int(number.group(1))), None)
    wanted = text.strip().rstrip(".!").casefold()
    return next(
        (
            o
            for o in options
            if str(o["label"]).casefold() == wanted and not o["id"].startswith(f"{PREFIX}yes:")
        ),
        None,
    )


def action_choice(option: Option) -> tuple[str, UUID, int] | None:
    """(yes | change | no, action id, stamp) for a confirm button, else None."""
    parts = str(option["id"]).split(":")
    if len(parts) != 4 or parts[1] not in _LABELS:
        return None
    try:
        return parts[1], UUID(parts[2]), int(parts[3])
    except ValueError:
        return None


def answer(
    db: OrmSession, conversation: Conversation, choice: tuple[str, UUID, int], now: datetime
) -> tuple[AgentAction, str | None] | None:
    """Apply a tapped button to its request. ``(action, None)`` means: confirm it now;
    otherwise the message key to answer with. None when the request is not this customer's."""
    kind, action_id, shown = choice
    action = db.scalar(
        select(AgentAction)
        .where(
            AgentAction.tenant_id == conversation.tenant_id,
            AgentAction.conversation_id == conversation.id,
            AgentAction.id == action_id,
        )
        .with_for_update()
    )
    if action is None:
        return None
    if action.status in ("confirmed", "running", "done", "unknown"):
        if kind != "yes":
            return action, "too_late_to_change"
        waiting = action.status == "confirmed"
        return action, "confirm_awaiting_staff" if waiting else "action_already"
    if action.status != "proposed":
        return action, "confirm_closed"
    if shown != stamp(action):
        return action, "old_button"
    if action.expires_at <= now:
        action.status, action.updated_at = "expired", now
        db.flush()
        return action, "confirm_expired"
    if kind == "yes":
        return action, None
    action.status, action.updated_at = "expired", now
    action.result_code = "DECLINED" if kind == "no" else "CHANGE_ASKED"
    db.flush()
    return action, "declined" if kind == "no" else "change_what"
