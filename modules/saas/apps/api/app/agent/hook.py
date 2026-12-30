"""Where the agent meets the existing reply brain (``chat.conversations.run_ai_turn``).

* Flag off, no signing key, no settings row or ``enabled`` false: nothing happens (today).
* ``shadow``: today's answer is sent as always, and a background job (``agent_shadow_turn``)
  then runs the agent on the same message and stores its steps and draft reply for staff only.
  The customer never waits for it, and no agent failure can change what the customer gets.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.agent import ledger, messages, options, prompts, store, verification
from app.agent.context import AgentContext
from app.agent.ledger import Outcome
from app.agent.loop import AgentResult, run_agent, save_turn
from app.chat.providers import ChatModel
from app.core.config import Settings
from app.db.models import (
    AgentAction,
    AgentSettings,
    AgentTurn,
    Bot,
    Conversation,
    Job,
    Message,
)
from app.jobs.queue import enqueue_job

if TYPE_CHECKING:
    from app.chat.service import ChatReply

logger = logging.getLogger(__name__)


def settings_for(db: OrmSession, settings: Settings, tenant_id: UUID) -> AgentSettings | None:
    if not settings.agent_enabled or settings.agent_signing_key is None:
        return None
    row = db.get(AgentSettings, tenant_id)
    if row is None or not row.enabled:
        return None
    return row


def mode_for(db: OrmSession, settings: Settings, tenant_id: UUID) -> str | None:
    row = settings_for(db, settings, tenant_id)
    return row.autonomy if row is not None else None


def build_context(
    db: OrmSession,
    settings: Settings,
    agent: AgentSettings,
    *,
    tenant_id: UUID,
    bot: Bot,
    conversation: Conversation,
    language: str,
) -> AgentContext:
    ctx = AgentContext(
        db=db,
        settings=settings,
        tenant_id=tenant_id,
        bot=bot,
        conversation=conversation,
        contact_id=conversation.contact_id,
        agent=agent,
        language=language,
        connector=store.connector_for(db, settings, tenant_id),
    )
    ctx.verification = verification.current(ctx)
    return ctx


def queue_shadow(
    db: OrmSession,
    *,
    settings: Settings,
    tenant_id: UUID,
    bot: Bot,
    conversation: Conversation,
    visitor_message: Message,
    reply_message: Message,
) -> None:
    """Queue the shadow turn; it commits together with the customer's reply. Ids only."""
    agent = settings_for(db, settings, tenant_id)
    if agent is None or agent.autonomy != "shadow":
        return
    if conversation.source not in ("website", "channel"):
        return
    savepoint = db.begin_nested()
    try:
        job = enqueue_job(
            db,
            tenant_id=tenant_id,
            bot_id=bot.id,
            job_type="agent_shadow_turn",
            payload={
                "conversation_id": str(conversation.id),
                "visitor_message_id": str(visitor_message.id),
                "reply_message_id": str(reply_message.id),
            },
            created_by=None,
            settings=settings,
        )
        job.max_attempts = 1  # a retry would pay for the same model calls again
        savepoint.commit()
    except Exception:  # noqa: BLE001 - shadow must never affect the customer's turn
        logger.exception("agent shadow enqueue failed tenant=%s", tenant_id)
        if savepoint.is_active:
            savepoint.rollback()


def run_shadow_job(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Worker side of ``agent_shadow_turn``. Returns an error line, or None when done."""
    from app.chat.history import history_for_turn
    from app.chat.models import default_model
    from app.chat.service import ChatReply
    from app.knowledge.language import detect_language
    from app.quotas.ai import MeteredChatModel

    conversation = db.get(Conversation, UUID(str(job.payload["conversation_id"])))
    visitor = db.get(Message, UUID(str(job.payload["visitor_message_id"])))
    answered = db.get(Message, UUID(str(job.payload["reply_message_id"])))
    bot = db.get(Bot, job.bot_id)
    if conversation is None or visitor is None or answered is None or bot is None:
        return None  # erased or deleted since: nothing to draft
    if conversation.tenant_id != job.tenant_id or bot.tenant_id != job.tenant_id:
        return "The conversation does not belong to the job's organization."
    done = db.scalar(select(AgentTurn.id).where(AgentTurn.visitor_message_id == visitor.id))
    model = default_model(bot)
    if done is not None or model is None:
        return None
    history = history_for_turn(
        db,
        conversation,
        settings=settings,
        exclude_message_id=visitor.id,
        before=visitor.created_at,
    )
    language = detect_language(visitor.text) or "en"
    shadow_after(
        db,
        settings=settings,
        tenant_id=job.tenant_id,
        bot=bot,
        conversation=conversation,
        visitor_message=visitor,
        question=visitor.text[:1000],
        history=[{"role": m["role"], "content": m["content"]} for m in history.messages],
        reply=ChatReply(
            answer=answered.text,
            can_answer=bool(answered.can_answer),
            needs_human=bool(answered.needs_human),
            language=language,
            kind="answer",
            citations=list(answered.citations or []),
        ),
        model=MeteredChatModel(model, db, job.tenant_id, bot.id, settings, conversation.channel),
    )
    db.commit()
    return None


def shadow_after(
    db: OrmSession,
    *,
    settings: Settings,
    tenant_id: UUID,
    bot: Bot,
    conversation: Conversation,
    visitor_message: Message,
    question: str,
    history: list[dict[str, str]],
    reply: object,
    model: ChatModel,
) -> None:
    agent = settings_for(db, settings, tenant_id)
    if agent is None or agent.autonomy != "shadow":
        return
    if conversation.source not in ("website", "channel"):
        return  # staff playground and previews never run the agent
    language = str(getattr(reply, "language", "") or "en")
    savepoint = db.begin_nested()
    try:
        ctx = build_context(
            db,
            settings,
            agent,
            tenant_id=tenant_id,
            bot=bot,
            conversation=conversation,
            language=language,
        )
        # In shadow the knowledge tool reuses the answer already computed for this message.
        ctx.knowledge = lambda _query: reply  # type: ignore[assignment,return-value]
        result = run_agent(ctx, question=question, history=history, model=model)
        save_turn(ctx, result, visitor_message_id=visitor_message.id, mode="shadow")
        savepoint.commit()
    except Exception:  # noqa: BLE001 - shadow must never affect the customer's turn
        logger.exception("agent shadow turn failed tenant=%s", tenant_id)
        if savepoint.is_active:
            savepoint.rollback()


# --- live mode (supervised / autonomous) ---------------------------------------------------


def _turn_limit_reached(
    db: OrmSession, settings: Settings, tenant_id: UUID, conversation_id: UUID, now: datetime
) -> bool:
    """Cost and abuse bound: at most N agent turns per conversation per hour (design 7.6)."""
    count = db.scalar(
        select(func.count())
        .select_from(AgentTurn)
        .where(
            AgentTurn.tenant_id == tenant_id,
            AgentTurn.conversation_id == conversation_id,
            AgentTurn.created_at > now - timedelta(hours=1),
        )
    )
    return int(count or 0) >= settings.agent_turns_per_conversation_hour


def live_mode(
    db: OrmSession, settings: Settings, tenant_id: UUID, conversation: Conversation
) -> bool:
    if conversation.source not in ("website", "channel"):
        return False
    return mode_for(db, settings, tenant_id) in ("supervised", "autonomous")


def _reply(
    answer: str,
    language: str,
    *,
    handover: str | None,
    turn_id: UUID | None,
    buttons: list[options.Option] | None = None,
) -> ChatReply:
    from app.chat.service import ChatReply

    return ChatReply(
        answer=answer,
        can_answer=handover is None,
        needs_human=handover is not None,
        language=language,
        kind="agent_handover" if handover else "answer",
        options=buttons or None,
        trace={
            "agent": True,
            "agent_turn_id": str(turn_id) if turn_id else None,
            "agent_handover_reason": handover,
        },
    )


def _confirmation_text(outcome: Outcome, action: AgentAction | None, language: str) -> str:
    if outcome.message_key == "action_done" and action is not None:
        url = (outcome.result or {}).get("checkout_url")
        if action.tool == "place_order" and isinstance(url, str) and url.startswith("https://"):
            return messages.text("action_done_checkout", language, url=url)
        return messages.text("action_done", language, summary=action.summary)
    if outcome.message_key == "action_refused" and action is not None:
        reason = messages.refusal(action.result_code, language)
        return messages.text("action_refused", language, reason=reason)
    key = outcome.message_key if outcome.message_key in messages.TEXTS else "action_failed"
    return messages.text(key, language)


def live_reply(
    db: OrmSession,
    *,
    settings: Settings,
    tenant_id: UUID,
    bot: Bot,
    conversation: Conversation,
    visitor_message: Message,
    question: str,
    history: list[dict[str, str]],
    language: str,
    model: ChatModel,
    knowledge: Callable[[str], ChatReply | None],
    option_id: str | None = None,
) -> ChatReply:
    agent = settings_for(db, settings, tenant_id)
    assert agent is not None and agent.autonomy in ("supervised", "autonomous")
    if option_id is not None:
        chosen = options.resolve(db, conversation, option_id)
    else:
        chosen = options.typed(db, conversation, visitor_message, question)
    if chosen is not None:
        question, language = str(chosen["label"]), str(chosen["lang"])
    ctx = build_context(
        db,
        settings,
        agent,
        tenant_id=tenant_id,
        bot=bot,
        conversation=conversation,
        language=language,
    )
    cache: dict[str, ChatReply | None] = {}

    def knowledge_once(query: str) -> ChatReply | None:
        key = query.strip().casefold()
        if key not in cache:
            cache[key] = knowledge(query)
        return cache[key]

    ctx.knowledge = knowledge_once

    code = ledger.parse_confirmation(question)
    confirmed: tuple[Outcome, AgentAction | None] | None = None
    button = options.action_choice(chosen) if chosen is not None else None
    if button is not None:
        tapped = options.answer(db, conversation, button, ctx.now)
        if tapped is not None and tapped[1] is not None:
            confirmed = (Outcome(f"button_{tapped[1]}", tapped[1]), tapped[0])
        elif tapped is not None:
            done = ledger.confirm(
                db,
                tapped[0],
                via="customer_button",
                autonomy=agent.autonomy,
                connector=ctx.connector,
                now=ctx.now,
            )
            confirmed = (done, tapped[0])
    elif code is not None:
        confirmed = ledger.confirm_by_code(
            db,
            key=ctx.signing_key,
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            code=code,
            autonomy=agent.autonomy,
            connector=ctx.connector,
            now=ctx.now,
        )
    elif option_id is None and chosen is None and ledger.is_plain_yes(question):
        # Never for a tap: a choice the model wrote, even "Yes", confirms nothing.
        found = ledger.find_plain(
            db,
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            visitor_message=visitor_message,
            now=ctx.now,
        )
        if found is not None:
            waiting, language = found  # "ok" has no language: answer in the summary's
            done = ledger.confirm(
                db,
                waiting,
                via="customer_yes",
                autonomy=agent.autonomy,
                connector=ctx.connector,
                now=ctx.now,
            )
            confirmed = (done, waiting)
    if confirmed is not None:
        outcome, action = confirmed
        if outcome.status != "no_match":
            handover = (
                f"action_{outcome.status}" if outcome.status in ("failed", "unknown") else None
            )
            result = AgentResult(
                reply=_confirmation_text(outcome, action, language),
                outcome="handover" if handover else "reply",
                handover_reason=handover,
                handover_summary=(
                    f"{action.summary} ({outcome.status}: {action.result_code})"
                    if handover and action is not None
                    else ""
                ),
                steps=[
                    {
                        "step": "confirm",
                        "tool": action.tool if action else None,
                        "outcome": outcome.status,
                    }
                ],
            )
            turn = save_turn(
                ctx, result, visitor_message_id=visitor_message.id, mode=agent.autonomy
            )
            reply = _reply(result.reply, language, handover=handover, turn_id=turn.id)
            # Server-written: says what happened to the request, so a handoff keeps it.
            reply.trace["agent_keep_answer"] = True
            return reply
        # Not a code for an open request: let the agent handle the message normally.

    if _turn_limit_reached(db, settings, tenant_id, conversation.id, ctx.now):
        result = AgentResult(
            reply=prompts.fallback_reply(language),
            outcome="handover",
            handover_reason="turn_rate_limit",
            steps=[{"step": "rate_limited"}],
        )
        turn = save_turn(ctx, result, visitor_message_id=visitor_message.id, mode=agent.autonomy)
        return _reply(result.reply, language, handover="turn_rate_limit", turn_id=turn.id)
    result = run_agent(ctx, question=question, history=history, model=model)
    answer = result.reply
    buttons: list[options.Option] = []
    if result.outcome == "reply":
        waiting_now = ledger.open_proposals(
            db, tenant_id=tenant_id, conversation_id=conversation.id, now=ctx.now
        )
        single = len(result.proposals) == 1
        tappable = options.has_buttons(db, settings, conversation)
        if single:
            shown = next(a for a in waiting_now if str(a.id) == result.proposals[0]["action_id"])
            buttons = options.confirm_options(shown, language)
        elif result.choices:
            buttons = options.choices(result.choices, language)
        if single and not tappable:
            key = "proposal_numbers"
        elif len(waiting_now) == 1:
            key = "proposal_plain"
        else:
            key = "proposal_tap" if single else "proposal"
        for proposal in result.proposals:
            answer += "\n\n" + messages.text(
                key, language, summary=proposal["summary"], code=proposal["code"]
            )
            result.steps.append(
                {"step": "proposal", "action_id": proposal["action_id"], "language": language}
            )
        if buttons and not tappable:
            buttons, listed = options.as_numbers(buttons)
            answer += "\n" + listed
    turn = save_turn(ctx, result, visitor_message_id=visitor_message.id, mode=agent.autonomy)
    return _reply(
        answer,
        language,
        handover=result.handover_reason if result.outcome == "handover" else None,
        turn_id=turn.id,
        buttons=buttons,
    )
