"""Automation messages in the inbox.

What a comment automation did with a person is stored in that person's conversation on the same
connection (the one their direct messages use): the comment that started it, the follow card, the
tap on its button and the private message. Every row has `sender_type` "automation" and a label in
`messages.automation` ({campaign_id, name, platform, kind}).

They are never "visitor" or "ai" rows on purpose: a comment does not open Meta's 24-hour reply
window, is not a question for the bot, and an automated message is not an AI reply in Insights.

Recording never changes the outcome of a send: it runs in a savepoint after the send and a failure
is only logged. Nothing here commits.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy.orm import Session as OrmSession

from app.channels.inbound import conversation_for_automation
from app.db.models import ChannelConnection, Message, MetaChannelAccount
from app.inbox.events import add_inbox_event
from app.meta.automations.models import ChannelComment, CommentCampaign
from app.meta.automations.service import IDENTITY_CHANNEL

logger = logging.getLogger(__name__)

Kind = Literal["comment", "follow_card", "tap", "message"]


def record(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    connection: ChannelConnection,
    campaign: CommentCampaign,
    comment: ChannelComment,
    recipient_id: str | None,
    kind: Kind,
    text: str,
    provider_message_id: str | None = None,
    with_comment: bool = False,
) -> None:
    """Store one automation message; `with_comment` first stores the comment that started it."""
    if recipient_id is None:
        return
    try:
        with db.begin_nested():
            _record(
                db,
                account=account,
                connection=connection,
                campaign=campaign,
                comment=comment,
                recipient_id=recipient_id,
                kind=kind,
                text=text,
                provider_message_id=provider_message_id,
                with_comment=with_comment,
            )
    except Exception:  # noqa: BLE001 - the send already happened; nothing here may undo it
        logger.exception(
            "Automation message could not be recorded in the inbox",
            extra={"comment_row_id": str(comment.id), "kind": kind},
        )


def _record(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    connection: ChannelConnection,
    campaign: CommentCampaign,
    comment: ChannelComment,
    recipient_id: str,
    kind: Kind,
    text: str,
    provider_message_id: str | None,
    with_comment: bool,
) -> None:
    conversation = conversation_for_automation(
        db,
        connection=connection,
        channel=IDENTITY_CHANNEL[account.platform],
        external_id=recipient_id,
    )
    now = datetime.now(UTC)
    last = conversation.last_message_at
    if last is not None and now <= last:
        now = last + timedelta(microseconds=1)  # messages never share a timestamp
    label = {
        "campaign_id": str(campaign.id),
        "name": campaign.name[:120],
        "platform": account.platform,
    }

    def message(kind: Kind, text: str, at: datetime, provider_id: str | None) -> Message:
        return Message(
            tenant_id=conversation.tenant_id,
            bot_id=conversation.bot_id,
            conversation_id=conversation.id,
            sender_type="automation",
            text=text,
            automation={**label, "kind": kind},
            channel_message_id=provider_id,
            delivery_status="sent" if kind in {"follow_card", "message"} else None,
            created_at=at,
        )

    rows = []
    if with_comment and comment.text:
        commented_at = min(comment.received_at, now - timedelta(microseconds=1))
        rows.append(message("comment", comment.text, commented_at, None))
    rows.append(message(kind, text, now, provider_message_id))
    db.add_all(rows)
    conversation.last_message_at = now
    conversation.updated_at = now
    db.flush()
    for row in rows:
        add_inbox_event(
            db,
            tenant_id=conversation.tenant_id,
            conversation_id=conversation.id,
            message_id=row.id,
            event_type="message.created",
        )
