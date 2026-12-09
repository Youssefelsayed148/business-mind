import logging
import uuid

from openai import OpenAI
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.campaign import Campaign
from app.models.instagram_account import InstagramAccount
from app.models.message import Message

logger = logging.getLogger(__name__)

# Non-overridable safety instructions per vertical. These are appended
# regardless of what a client fills into their business profile, so a
# misconfigured or sparse profile can't accidentally leave out a hard
# safety boundary for a sensitive vertical.
_VERTICAL_SAFETY_INSTRUCTIONS = {
    "clinical": (
        "You must never provide medical advice, diagnoses, treatment "
        "recommendations, or medication guidance, even if asked directly. "
        "For any medical question, tell the user you can't advise on that "
        "and offer to help them book an appointment or connect with staff."
    ),
    "real_estate": (
        "You must never quote a final price, commit to availability, or "
        "confirm a legal/contractual term as final — always frame pricing "
        "and availability as needing confirmation from the team."
    ),
    "restaurant": (
        "Be careful with allergen and ingredient questions: if you are not "
        "certain the business profile covers the specific allergen or "
        "ingredient asked about, say you're not sure and offer to connect "
        "the user with staff rather than guessing."
    ),
    "general": "",
}

_HANDOFF_INSTRUCTION = (
    "If the user asks to speak to a human, seems frustrated, or asks "
    "something clearly outside what you've been told about this business, "
    "say you'll get a team member to help and do not attempt to answer."
)


class AIReplyResult:
    def __init__(self, success: bool, text: str | None = None, error: str | None = None):
        self.success = success
        self.text = text
        self.error = error


_PLATFORM_DISPLAY_NAMES = {
    "instagram": "Instagram",
    "whatsapp": "WhatsApp",
    "facebook": "Facebook",
}


def _base_prompt_parts(account: InstagramAccount, platform: str = "instagram") -> list[str]:
    """Shared prompt scaffolding for every AI DM path: identity + vertical,
    business profile, tone. Campaign-specific and origin-specific context is
    added by the callers below. The vertical safety instruction and handoff
    instruction are appended by `_finalize_prompt` so they can never be
    dropped or reordered by a caller.

    `platform` defaults to "instagram" so every pre-Phase-2 call site is
    unaffected; it only controls the display name used in the prompt text
    below, not any behavior."""
    vertical = account.business_vertical or "general"
    platform_name = _PLATFORM_DISPLAY_NAMES.get(platform, platform.capitalize())
    parts = [
        f"You are a helpful assistant messaging on behalf of a {platform_name} business account (vertical: {vertical}).",
        f"Business profile:\n{account.ai_business_profile.strip()}"
        if account.ai_business_profile
        else "No business profile has been configured yet — keep responses brief and generic.",
    ]
    if account.ai_tone_instructions:
        parts.append(f"Tone/style: {account.ai_tone_instructions.strip()}")
    return parts


def _finalize_prompt(account: InstagramAccount, parts: list[str], platform: str = "instagram") -> str:
    """Append the non-overridable safety + handoff instructions and join.

    Server-side injected based on account.business_vertical — applied
    identically on the campaign and cold-DM paths."""
    vertical = account.business_vertical or "general"
    platform_name = _PLATFORM_DISPLAY_NAMES.get(platform, platform.capitalize())
    safety = _VERTICAL_SAFETY_INSTRUCTIONS.get(vertical, "")
    if safety:
        parts.append(safety)
    parts.append(_HANDOFF_INSTRUCTION)
    parts.append(f"Keep replies short and conversational, suitable for a {platform_name} DM.")
    return "\n\n".join(p for p in parts if p)


def build_system_prompt(account: InstagramAccount, campaign: Campaign, platform: str = "instagram") -> str:
    parts = _base_prompt_parts(account, platform)
    parts.append(f"This conversation started from the campaign: {campaign.name}.")
    return _finalize_prompt(account, parts, platform)


def build_cold_dm_system_prompt(account: InstagramAccount, platform: str = "instagram") -> str:
    """Prompt for a lead who DM'd the business directly, with no campaign
    context. No campaign offer text, no campaign-specific hand-off override —
    only the account-level business profile, vertical safety rules and tone."""
    parts = _base_prompt_parts(account, platform)
    parts.append(
        "This person messaged the business directly and there is no prior "
        "campaign or offer context — answer only from the business profile above."
    )
    return _finalize_prompt(account, parts, platform)


def build_conversation_history(db: Session, conversation_id: uuid.UUID, max_turns: int) -> list[dict]:
    """Return the last `max_turns` messages for this conversation as
    OpenAI-style chat messages, oldest first."""
    rows = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(max_turns)
        .all()
    )
    rows.reverse()

    history = []
    for row in rows:
        role = "user" if row.direction == "inbound" else "assistant"
        content = row.rendered_body or row.content or ""
        if content:
            history.append({"role": role, "content": content})
    return history


def generate_reply(
    db: Session,
    account: InstagramAccount,
    campaign: Campaign | None,
    conversation_id: uuid.UUID,
    platform: str = "instagram",
) -> AIReplyResult:
    """Generate one AI reply for a conversation.

    `campaign` is None for cold-DM conversations, in which case the system
    prompt is built from account-level context only. `platform` defaults to
    "instagram" so every pre-Phase-2 call site is unaffected — it only
    changes the platform name used in the prompt text (see
    _base_prompt_parts/_finalize_prompt), not any other behavior."""
    if not settings.AI_ENABLED_GLOBAL:
        return AIReplyResult(success=False, error="ai_disabled_globally")
    if not settings.OPENAI_API_KEY:
        return AIReplyResult(success=False, error="no_api_key_configured")

    system_prompt = (
        build_system_prompt(account, campaign, platform)
        if campaign is not None
        else build_cold_dm_system_prompt(account, platform)
    )
    history = build_conversation_history(db, conversation_id, settings.AI_MAX_CONTEXT_TURNS)

    messages = [{"role": "system", "content": system_prompt}] + history

    try:
        client_kwargs = {"api_key": settings.OPENAI_API_KEY, "timeout": settings.AI_REQUEST_TIMEOUT_SECONDS}
        if settings.OPENAI_BASE_URL:
            client_kwargs["base_url"] = settings.OPENAI_BASE_URL
        client = OpenAI(**client_kwargs)
        response = client.chat.completions.create(
            model=settings.AI_MODEL_NAME,
            messages=messages,
            max_tokens=300,
        )
    except Exception as exc:
        # Fail closed: any error here means no reply gets sent, not a retry
        # storm. Caller is responsible for logging/handoff on failure.
        logger.warning("AI model call failed", extra={"conversation_id": str(conversation_id), "error": str(exc)})
        return AIReplyResult(success=False, error=str(exc))

    text = None
    if response.choices:
        text = (response.choices[0].message.content or "").strip()

    if not text:
        return AIReplyResult(success=False, error="empty_response")

    return AIReplyResult(success=True, text=text)
