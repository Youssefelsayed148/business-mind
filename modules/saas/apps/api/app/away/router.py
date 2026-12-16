"""The away message API: /api/v1/tenants/{tenant_id}/away-message (one per organization)."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select

from app.auth import cookies
from app.core.audit import record_audit
from app.core.errors import ApiError
from app.core.ratelimit import rate_limit
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import AwayMessage, ChannelConnection

router = APIRouter(tags=["away-message"])
PATH = "/api/v1/tenants/{tenant_id}/away-message"
CsrfOk = Annotated[None, Depends(cookies.require_csrf)]
Channel = Literal["whatsapp", "messenger"]
CLOCK = r"^([01]\d|2[0-3]):[0-5]\d$"


class AwayMessageIn(BaseModel):
    enabled: bool
    timezone: str = Field(max_length=64)
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    start_time: str = Field(pattern=CLOCK)
    end_time: str = Field(pattern=CLOCK)
    message_en: str = Field(default="", max_length=900)
    message_ar: str = Field(default="", max_length=900)
    channels: list[Channel] = Field(min_length=1, max_length=2)
    bot_outside_hours: Literal["answer", "quiet"] = "answer"

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError) as exc:
            raise ValueError("Unknown time zone.") from exc
        return value

    @model_validator(mode="after")
    def complete(self) -> "AwayMessageIn":
        if self.start_time == self.end_time:
            raise ValueError("Opening and closing time must differ.")
        if not (self.message_en.strip() or self.message_ar.strip()):
            raise ValueError("Write the message in English or Arabic.")
        return self


class AwayMessageOut(BaseModel):
    configured: bool
    enabled: bool
    timezone: str
    days: list[int]
    start_time: str
    end_time: str
    message_en: str
    message_ar: str
    channels: list[str]
    bot_outside_hours: str
    sent_count: int
    connected_channels: list[str]


def _out(context: TenantContext, rule: AwayMessage | None) -> AwayMessageOut:
    connected = context.db.scalars(
        select(ChannelConnection.channel)
        .where(
            ChannelConnection.tenant_id == context.tenant.id,
            ChannelConnection.status == "active",
            ChannelConnection.channel.in_(("whatsapp", "messenger")),
        )
        .distinct()
    ).all()
    if rule is None:
        return AwayMessageOut(
            configured=False,
            enabled=False,
            timezone="Africa/Cairo",
            days=[6, 0, 1, 2, 3],
            start_time="09:00",
            end_time="17:00",
            message_en="",
            message_ar="",
            channels=["whatsapp", "messenger"],
            bot_outside_hours="answer",
            sent_count=0,
            connected_channels=sorted(connected),
        )
    return AwayMessageOut(
        configured=True,
        connected_channels=sorted(connected),
        **{
            name: getattr(rule, name)
            for name in AwayMessageOut.model_fields
            if name not in {"configured", "connected_channels"}
        },
    )


@router.get(PATH, response_model=AwayMessageOut)
def get_away_message(context: TenantContextDep) -> AwayMessageOut:
    return _out(context, context.db.get(AwayMessage, context.tenant.id))


@router.put(PATH, response_model=AwayMessageOut)
def put_away_message(
    body: AwayMessageIn, context: TenantContextDep, _csrf: CsrfOk
) -> AwayMessageOut:
    count, _ = rate_limit(
        context.db, key=f"away-message:{context.user.id}", limit=30, window_seconds=60
    )
    if count > 30:
        context.db.commit()
        raise ApiError(429, "RATE_LIMITED", "Too many changes. Please wait a moment.")
    rule = context.db.get(AwayMessage, context.tenant.id)
    if rule is None:
        rule = AwayMessage(tenant_id=context.tenant.id)
        context.db.add(rule)
    values = body.model_dump()
    values["days"] = sorted(set(values["days"]))
    values["channels"] = sorted(set(values["channels"]))
    for name, value in values.items():
        setattr(rule, name, value)
    rule.updated_at = datetime.now(UTC)
    record_audit(
        context.db,
        tenant_id=context.tenant.id,
        actor_user_id=context.user.id,
        action="away_message.save",
        target_type="away_message",
        target_id=str(context.tenant.id),
        metadata={"enabled": body.enabled},
    )
    context.db.commit()
    return _out(context, rule)
