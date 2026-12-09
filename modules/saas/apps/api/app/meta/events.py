"""Inbound Meta event routing (the seam between the webhook receiver and the channel lanes).

The receiver (D1b) verifies, stores and dedupes a webhook delivery, parses it into `MetaEvent`s
and calls `dispatch` for each one inside a `meta_webhook_process` job. Channel lanes (D2 WhatsApp,
D3 Facebook, D5 Instagram) register one processor per (platform, kind) with `register_processor`.

Routing is by the Meta asset the event is addressed to (`external_account_id`): it must be a
live `meta_channel_accounts` row whose connection is `native` and active. Anything else is
reported, never guessed: an event can never reach another tenant's account.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Select, select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, MetaChannelAccount

Platform = Literal["whatsapp", "facebook", "instagram"]
DispatchOutcome = Literal["processed", "ignored", "unrouted"]


@dataclass(frozen=True)
class MetaEvent:
    platform: Platform
    # For example: message, status, comment, postback, template_status, account_quality.
    kind: str
    # phone_number_id / page_id / Instagram id the event is addressed to.
    external_account_id: str
    # Stable per-change dedupe key (Many's processed_webhook_events key).
    event_key: str
    occurred_at: datetime | None = None
    payload: dict[str, Any] = field(default_factory=dict)


Processor = Callable[[OrmSession, Settings, MetaChannelAccount, MetaEvent], None]

_PROCESSORS: dict[tuple[str, str], Processor] = {}


def register_processor(platform: Platform, kind: str, processor: Processor) -> Processor:
    key = (platform, kind)
    if key in _PROCESSORS and _PROCESSORS[key] is not processor:
        raise ValueError(f"A processor for {platform}/{kind} is already registered.")
    _PROCESSORS[key] = processor
    return processor


def registered_kinds() -> set[tuple[str, str]]:
    return set(_PROCESSORS)


def _live_native_accounts(platform: str) -> Select[tuple[MetaChannelAccount]]:
    return (
        select(MetaChannelAccount)
        .join(
            ChannelConnection,
            (ChannelConnection.id == MetaChannelAccount.connection_id)
            & (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id),
        )
        .where(
            MetaChannelAccount.platform == platform,
            MetaChannelAccount.status != "disconnected",
            ChannelConnection.mode == "native",
            ChannelConnection.status == "active",
        )
    )


def resolve_by_parent(
    db: OrmSession, platform: str, parent_external_id: str
) -> MetaChannelAccount | None:
    """A WhatsApp Business Account (WABA) id -> one of its live native numbers.

    Template status, phone quality and account updates carry only the WABA id. It resolves only
    when every live native account under it belongs to ONE tenant (the first by creation, the
    processor fans out within that tenant); a WABA shared by several tenants is refused.
    """
    if not parent_external_id:
        return None
    rows = (
        db.execute(
            _live_native_accounts(platform)
            .where(MetaChannelAccount.parent_external_id == parent_external_id)
            .order_by(MetaChannelAccount.created_at, MetaChannelAccount.id)
        )
        .scalars()
        .all()
    )
    if not rows or len({row.tenant_id for row in rows}) != 1:
        return None
    return rows[0]


def resolve_account(db: OrmSession, platform: str, external_id: str) -> MetaChannelAccount | None:
    """The live, native, active account for this Meta asset, or None.

    WhatsApp falls back to the WABA id (`parent_external_id`) for WABA-level events.
    """
    account = db.execute(
        _live_native_accounts(platform).where(MetaChannelAccount.external_id == external_id)
    ).scalar_one_or_none()
    if account is None and platform == "whatsapp":
        return resolve_by_parent(db, platform, external_id)
    return account


def dispatch(db: OrmSession, settings: Settings, event: MetaEvent) -> DispatchOutcome:
    account = resolve_account(db, event.platform, event.external_account_id)
    if account is None:
        return "unrouted"
    processor = _PROCESSORS.get((event.platform, event.kind))
    if processor is None:
        return "ignored"
    processor(db, settings, account, event)
    return "processed"
