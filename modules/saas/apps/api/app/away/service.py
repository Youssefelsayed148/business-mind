"""When the away message is due, and sending it.

Only WhatsApp and Messenger. Instagram is left alone on purpose, and so is the website chat.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import AwayMessage, ChannelConnection, Conversation, Message

AWAY_CHANNELS = ("whatsapp", "messenger")
COOLDOWN = timedelta(hours=12)


def is_open(rule: AwayMessage, now: datetime) -> bool:
    """Is ``now`` inside working time? An end before the start runs past midnight."""
    local = now.astimezone(ZoneInfo(rule.timezone))
    clock = local.strftime("%H:%M")
    today = local.weekday()
    if rule.start_time < rule.end_time:
        return today in rule.days and rule.start_time <= clock < rule.end_time
    return (today in rule.days and clock >= rule.start_time) or (
        (today - 1) % 7 in rule.days and clock < rule.end_time
    )


def closed_rule(
    db: OrmSession, connection: ChannelConnection, now: datetime | None = None
) -> AwayMessage | None:
    """The organization's rule if it applies to this channel right now."""
    if connection.status != "active" or connection.channel not in AWAY_CHANNELS:
        return None
    rule = db.get(AwayMessage, connection.tenant_id)
    if rule is None or not rule.enabled or connection.channel not in rule.channels:
        return None
    return None if is_open(rule, now or datetime.now(UTC)) else rule


def send(
    db: OrmSession,
    rule: AwayMessage,
    conversation: Conversation,
    language: str,
    settings: Settings,
) -> Message | None:
    """Queue the away message, at most once per conversation in the cool-down. Caller commits."""
    from app.channels.outbound import enqueue_message
    from app.chat.conversations import append_message

    now = datetime.now(UTC)
    if conversation.away_sent_at is not None and now - conversation.away_sent_at < COOLDOWN:
        return None
    first, second = rule.message_en, rule.message_ar
    if language == "ar":
        first, second = second, first
    text = first.strip() or second.strip()
    if not text:
        return None
    message = append_message(
        db, conversation, sender_type="ai", text=text, can_answer=True, needs_human=False
    )
    message.delivery_status = "pending"
    enqueue_message(db, conversation, message, settings)
    conversation.away_sent_at = now
    db.add(conversation)
    db.execute(
        update(AwayMessage)
        .where(AwayMessage.tenant_id == rule.tenant_id)
        .values(sent_count=AwayMessage.sent_count + 1)
    )
    return message
