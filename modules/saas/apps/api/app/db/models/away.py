"""Away message settings, one row per organization (migration 0050_away_message)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow


class AwayMessage(Base):
    __tablename__ = "away_messages"

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False)
    # Working time: weekdays (0 = Monday) and one opening period, "HH:MM".
    days: Mapped[list[int]] = mapped_column(JSONB, nullable=False)
    start_time: Mapped[str] = mapped_column(Text, nullable=False)
    end_time: Mapped[str] = mapped_column(Text, nullable=False)
    message_en: Mapped[str] = mapped_column(Text, nullable=False, default="")
    message_ar: Mapped[str] = mapped_column(Text, nullable=False, default="")
    channels: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # "answer": the bot keeps replying; "quiet": only the away message goes out.
    bot_outside_hours: Mapped[str] = mapped_column(Text, nullable=False, default="answer")
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "bot_outside_hours IN ('answer', 'quiet')", name="ck_away_messages_bot_outside_hours"
        ),
    )
