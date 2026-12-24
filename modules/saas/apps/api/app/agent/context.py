"""Everything one agent turn may use. Built by the server; the model chooses none of it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import AgentSettings, Bot, Conversation

if TYPE_CHECKING:
    from app.agent.connectors.base import StoreConnector
    from app.chat.service import ChatReply

# Verification levels (design 7.1).
L0, L1, L2 = 0, 1, 2


@dataclass
class Verification:
    level: int = L0
    customer_id: str | None = None
    email: str | None = None  # on the store record, for the reply filter (never shown in full)
    phone: str | None = None


@dataclass
class AgentContext:
    db: OrmSession
    settings: Settings
    tenant_id: UUID
    bot: Bot
    conversation: Conversation
    contact_id: UUID | None
    agent: AgentSettings
    language: str
    connector: StoreConnector | None = None
    verification: Verification = field(default_factory=Verification)
    # search_knowledge backend: query -> grounded reply from the existing Q&A brain.
    knowledge: Callable[[str], ChatReply | None] | None = None
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    # Filled during the turn.
    allowed_hosts: set[str] = field(default_factory=set)
    # Digit strings of order and tracking numbers the store returned (not phone numbers).
    allowed_numbers: set[str] = field(default_factory=set)
    proposals: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: dict[str, int] = field(default_factory=dict)

    @property
    def mode(self) -> str:
        return self.agent.autonomy

    @property
    def signing_key(self) -> str:
        key = self.settings.agent_signing_key
        if key is None:
            raise RuntimeError("agent signing key missing")
        return key.get_secret_value()
