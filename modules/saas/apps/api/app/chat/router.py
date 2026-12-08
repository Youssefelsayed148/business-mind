"""Playground + feedback endpoints (P3-03/04): the dashboard chat surface
over the same pipeline the public widget will use (P4-01)."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.auth import cookies
from app.chat import streaming
from app.chat.conversations import (
    get_or_create_playground_conversation,
    messages_of,
    record_feedback,
    reset_playground_conversation,
    resolve_preview_revision,
    visitor_chat_turn,
)
from app.core.config import Settings, get_settings
from app.core.tenancy import TenantContext, TenantContextDep
from app.db.models import Conversation

router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/bots/{bot_id}")

CsrfOk = Annotated[None, Depends(cookies.require_csrf)]


class PlaygroundTurnRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    # Staff-only: answer from the bot's draft knowledge instead of the published one.
    knowledge: Literal["published", "draft"] = "published"


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    sender_type: str
    text: str
    citations: list[dict[str, Any]] | None = None
    can_answer: bool | None = None
    needs_human: bool = False
    response_ms: int | None = None
    created_at: str


class PlaygroundTurnResponse(BaseModel):
    conversation_id: str
    mode: str
    status: str
    visitor_message: dict[str, Any]
    ai_message: dict[str, Any]
    kind: str
    language: str


class PlaygroundConversationResponse(BaseModel):
    conversation_id: str
    message_count: int
    messages: list[MessageOut]


def _require_playground(
    context: TenantContext, bot_id: UUID, settings: Settings, *, count: bool
) -> None:
    """Staff always; a client Owner, Admin or Manager only with CLIENT_OWNED_BOTS_ENABLED on.
    A client turn needs a verified email and counts against a per-bot daily cap (W2-D4)."""
    context.require_client_permission("knowledge.write")
    context.require_verified_email()
    if count and not context.user.is_platform_staff:
        from datetime import UTC, datetime

        from app.core.ratelimit import enforce_or_429

        day = datetime.now(UTC).strftime("%Y%m%d")
        enforce_or_429(
            context.db,
            key=f"playground:{bot_id}:{day}",
            limit=settings.client_playground_daily_limit,
            window_seconds=86400,
            message="The daily test limit for this bot is reached. Try again tomorrow.",
        )
        context.db.commit()


class FeedbackRequest(BaseModel):
    rating: str = Field(pattern="^(up|down)$")


@router.post("/playground/messages", response_model=PlaygroundTurnResponse, status_code=201)
def playground_turn(
    tenant_id: UUID,
    bot_id: UUID,
    body: PlaygroundTurnRequest,
    context: TenantContextDep,
    _: CsrfOk,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PlaygroundTurnResponse:
    """One dashboard playground turn (it runs the pipeline)."""
    _require_playground(context, bot_id, settings, count=True)
    from app.chat.models import model_from_settings
    from app.knowledge.service import get_bot as get_bot_scoped

    bot = get_bot_scoped(context, bot_id)
    model = model_from_settings(settings, bot)
    if model is None:
        from app.core.errors import ApiError

        raise ApiError(
            503, "MODEL_NOT_CONFIGURED", "No chat model is configured for this deployment."
        )
    preview_revision_id = resolve_preview_revision(
        context.db, tenant_id=context.tenant_id, bot_id=bot_id, knowledge=body.knowledge
    )
    conversation = get_or_create_playground_conversation(
        context.db, tenant_id=context.tenant_id, bot_id=bot_id, user_id=context.user.id
    )
    result = visitor_chat_turn(
        context.db,
        tenant_id=context.tenant_id,
        bot=bot,
        conversation=conversation,
        question=body.text,
        model=model,
        settings=settings,
        preview_revision_id=preview_revision_id,
    )
    return PlaygroundTurnResponse(
        conversation_id=str(result["conversation_id"]),
        mode="ai",
        status="open",
        visitor_message=result["visitor_message"],
        ai_message=result["ai_message"],
        kind=result["kind"],
        language=result["language"],
    )


def _playground_payload(result: dict[str, Any]) -> dict[str, Any]:
    """The buffered playground response shape, for the stream's ``done`` event."""
    return PlaygroundTurnResponse(
        conversation_id=str(result["conversation_id"]),
        mode="ai",
        status="open",
        visitor_message=result["visitor_message"],
        ai_message=result["ai_message"],
        kind=result["kind"],
        language=result["language"],
    ).model_dump()


@router.post("/playground/messages/stream")
def playground_turn_stream(
    tenant_id: UUID,
    bot_id: UUID,
    body: PlaygroundTurnRequest,
    context: TenantContextDep,
    _: CsrfOk,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    """The playground turn as Server-Sent Events: the website widget's stream
    (same wrapper model, reconciliation and ``done`` authority) for staff."""
    _require_playground(context, bot_id, settings, count=True)
    from app.knowledge.service import get_bot as get_bot_scoped

    bot = get_bot_scoped(context, bot_id)
    turn = streaming.prepare_playground_stream(
        context.db,
        tenant_id=context.tenant_id,
        bot=bot,
        user_id=context.user.id,
        text=body.text,
        settings=settings,
        knowledge=body.knowledge,
    )
    return StreamingResponse(
        streaming.stream_events(turn, _playground_payload),
        media_type="text/event-stream; charset=utf-8",
        headers=streaming.SSE_HEADERS,
    )


@router.get("/playground/conversation", response_model=PlaygroundConversationResponse)
def playground_conversation(
    tenant_id: UUID,
    bot_id: UUID,
    context: TenantContextDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PlaygroundConversationResponse:
    from app.knowledge.service import get_bot as get_bot_scoped

    get_bot_scoped(context, bot_id)  # tenant scope (hidden bot → 404)
    conversation = get_or_create_playground_conversation(
        context.db,
        tenant_id=context.tenant_id,
        bot_id=bot_id,
        user_id=context.user.id,
    )
    return _conversation_response(context, conversation, settings)


@router.post("/playground/conversation/new", response_model=PlaygroundConversationResponse)
def playground_new_session(
    tenant_id: UUID,
    bot_id: UUID,
    context: TenantContextDep,
    _: CsrfOk,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PlaygroundConversationResponse:
    """Close this user's playground thread and start an empty one."""
    _require_playground(context, bot_id, settings, count=False)
    from app.knowledge.service import get_bot as get_bot_scoped

    get_bot_scoped(context, bot_id)
    conversation = reset_playground_conversation(
        context.db, tenant_id=context.tenant_id, bot_id=bot_id, user_id=context.user.id
    )
    return _conversation_response(context, conversation, settings)


def _conversation_response(
    context: TenantContextDep, conversation: Conversation, settings: Settings
) -> PlaygroundConversationResponse:
    rows = messages_of(context.db, conversation, settings=settings)
    return PlaygroundConversationResponse(
        conversation_id=str(conversation.id),
        message_count=len(rows),
        messages=[
            MessageOut(
                id=str(message.id),
                sender_type=message.sender_type,
                text=message.text,
                citations=message.citations,
                can_answer=message.can_answer,
                needs_human=message.needs_human,
                response_ms=message.response_ms,
                created_at=message.created_at.isoformat(),
            )
            for message in rows
        ],
    )


@router.post("/messages/{message_id}/feedback", status_code=200)
def message_feedback(
    tenant_id: UUID,
    bot_id: UUID,
    message_id: UUID,
    body: FeedbackRequest,
    context: TenantContextDep,
    _: CsrfOk,
) -> dict[str, object]:
    """Thumbs up/down on one AI message; idempotent per rater+rating (§7)."""
    context.require_client_permission("knowledge.write")
    record_feedback(
        context.db,
        tenant_id=context.tenant_id,
        bot_id=bot_id,
        message_id=message_id,
        user_id=context.user.id,
        rating=body.rating,
    )
    return {"status": "ok"}
