"""Shared helpers for v2 agent tests: scripted model, rows, a ready AgentContext.

No real model, store, Meta or OpenAI call is ever made from these helpers.
"""

from __future__ import annotations

import json
import secrets
from typing import Any
from uuid import UUID, uuid4

from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.agent.connectors.fake import FakeStore
from app.agent.context import L0, AgentContext, Verification
from app.chat.providers import ChatModel
from app.chat.service import ChatReply
from app.core.config import Settings
from app.db.models import AgentSettings, Bot, Contact, Conversation, Tenant
from tests.conftest import build_test_settings

KEY = "a" * 40


class Script(ChatModel):
    """Plays back scripted steps; records every prompt it was sent."""

    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.seen: list[list[dict[str, str]]] = []
        self.usage_totals: dict[str, Any] = {}

    def complete(self, messages: list[dict[str, str]], *, json_mode: bool, max_tokens: int) -> str:
        self.seen.append([dict(m) for m in messages])
        item = self.replies.pop(0) if self.replies else {"reply": "ok"}
        return item if isinstance(item, str) else json.dumps(item)

    def stream_complete(self, messages: list[dict[str, str]], *, max_tokens: int):  # type: ignore[no-untyped-def]
        raise NotImplementedError

    def prompt_text(self, call: int = -1) -> str:
        return "\n".join(m["content"] for m in self.seen[call])


def agent_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"agent_enabled": True, "agent_signing_key": SecretStr(KEY)}
    values.update(overrides)
    return build_test_settings(**values)


def make_tenant_bot(
    db: Session, name: str = "Shop", *, tenant_id: UUID | None = None
) -> tuple[UUID, Bot]:
    if tenant_id is None:
        tenant = Tenant(id=uuid4(), name=name, slug=f"{name.lower()}-{uuid4().hex[:10]}")
        db.add(tenant)
        db.flush()
        tenant_id = tenant.id
    bot = Bot(
        id=uuid4(),
        tenant_id=tenant_id,
        name="Shop Bot",
        status="draft",
        config={"support_email": "help@shop.example.test"},
        tone_and_rules="",
        widget_locator="w" + secrets.token_hex(16),
    )
    db.add(bot)
    db.commit()
    return tenant_id, bot


def make_conversation(
    db: Session, tenant_id: UUID, bot: Bot, *, source: str = "website", contact: bool = True
) -> Conversation:
    contact_id = None
    if contact:
        row = Contact(tenant_id=tenant_id, display_name="Mona", source_channel="website")
        db.add(row)
        db.flush()
        contact_id = row.id
    conversation = Conversation(
        tenant_id=tenant_id,
        bot_id=bot.id,
        contact_id=contact_id,
        source=source,
        channel="website",
    )
    db.add(conversation)
    db.commit()
    return conversation


def enable_agent(
    db: Session,
    tenant_id: UUID,
    *,
    autonomy: str = "shadow",
    tools: list[str] | None = None,
    limits: dict[str, Any] | None = None,
) -> AgentSettings:
    row = db.get(AgentSettings, tenant_id) or AgentSettings(tenant_id=tenant_id)
    row.enabled = True
    row.autonomy = autonomy
    row.tools = tools or []
    row.limits = limits or {}
    db.add(row)
    db.commit()
    return row


def knowledge_reply(
    answer: str = "We deliver from 10am to 11pm.", can_answer: bool = True
) -> ChatReply:
    return ChatReply(
        answer=answer,
        can_answer=can_answer,
        needs_human=not can_answer,
        language="en",
        kind="answer",
    )


def context(
    db: Session,
    *,
    autonomy: str = "shadow",
    tools: list[str] | None = None,
    limits: dict[str, Any] | None = None,
    store: FakeStore | None = None,
    level: int = L0,
    customer_id: str | None = None,
    knowledge: ChatReply | None = None,
    source: str = "website",
) -> AgentContext:
    tenant_id, bot = make_tenant_bot(db)
    conversation = make_conversation(db, tenant_id, bot, source=source)
    row = enable_agent(db, tenant_id, autonomy=autonomy, tools=tools, limits=limits)
    reply = knowledge if knowledge is not None else knowledge_reply()
    ctx = AgentContext(
        db=db,
        settings=agent_settings(),
        tenant_id=tenant_id,
        bot=bot,
        conversation=conversation,
        contact_id=conversation.contact_id,
        agent=row,
        language="en",
        connector=store,
        verification=Verification(
            level=level,
            customer_id=customer_id,
            email="mona@example.test" if customer_id == "c1" else None,
            phone="+201000000001" if customer_id == "c1" else None,
        ),
    )
    ctx.knowledge = lambda _q: reply
    return ctx
