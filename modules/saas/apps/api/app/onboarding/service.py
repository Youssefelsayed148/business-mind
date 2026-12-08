"""W1.4 setup wizard state (docs/W1-ONBOARDING-DESIGN.md section 4).

Whether a step is DONE is derived from real data each time (a bot exists, knowledge exists, a
channel is connected, the playground was used), so it cannot drift. Only skips and dismissal are
stored (``onboarding_state``). A step that cannot be used yet is ``locked`` with a machine code
the web app turns into a plain sentence:

* ``workspace_pending``: the organization has no Many workspace yet (staff map it, decision D5);
* ``not_available_yet``: the screen for this step ships in a later phase (W2 bots and knowledge,
  W3.5 channels); the constants below are the single place to flip when it does;
* ``email_unverified``: the check is required and the user has not verified their address.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.base import utcnow
from app.db.models import Bot, ChannelConnection, Conversation, Tenant, User
from app.db.models.identity import OnboardingState
from app.db.models.knowledge import Source

STEP_KEYS = ("profile", "channels", "documents", "bot", "test")

# Flip these when the real screens exist (W2: client-owned bots and knowledge; W3.5: channels).
CLIENT_KNOWLEDGE_AVAILABLE = False
CLIENT_CHANNELS_AVAILABLE = False


@dataclass
class StepView:
    key: str
    status: str  # done | todo | skipped
    lock: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "status": self.status, "lock": self.lock}


def _state(db: OrmSession, tenant_id: UUID) -> OnboardingState | None:
    return db.get(OnboardingState, tenant_id)


def _derived_done(db: OrmSession, tenant: Tenant) -> dict[str, bool]:
    tid = tenant.id
    has_bot = bool(
        db.scalar(select(exists().where(Bot.tenant_id == tid, Bot.status != "archived")))
    )
    return {
        "profile": has_bot and bool(tenant.name.strip()),
        "channels": bool(
            db.scalar(
                select(
                    exists().where(
                        ChannelConnection.tenant_id == tid, ChannelConnection.status != "revoked"
                    )
                )
            )
        ),
        "documents": bool(db.scalar(select(exists().where(Source.tenant_id == tid)))),
        "bot": bool(
            db.scalar(select(exists().where(Bot.tenant_id == tid, Bot.status == "active")))
        ),
        "test": bool(
            db.scalar(
                select(
                    exists().where(
                        Conversation.tenant_id == tid, Conversation.source == "playground"
                    )
                )
            )
        ),
    }


def _lock(key: str, tenant: Tenant, settings: Settings, user: User) -> str | None:
    unverified = settings.email_verification_required and user.email_verified_at is None
    if key == "channels":
        if tenant.many_workspace_id is None:
            return "workspace_pending"
        if not CLIENT_CHANNELS_AVAILABLE:
            return "not_available_yet"
        return "email_unverified" if unverified else None
    if key in ("documents", "test"):
        if not (CLIENT_KNOWLEDGE_AVAILABLE or settings.client_owned_bots_enabled):
            return "not_available_yet"
        return "email_unverified" if unverified else None
    return None


def build_view(db: OrmSession, tenant: Tenant, user: User, settings: Settings) -> dict[str, Any]:
    state = _state(db, tenant.id)
    skipped = set(state.skipped_steps) if state else set()
    done = _derived_done(db, tenant)
    steps: list[StepView] = []
    for key in STEP_KEYS:
        status = "done" if done[key] else ("skipped" if key in skipped else "todo")
        steps.append(StepView(key, status, _lock(key, tenant, settings, user)))
    finished = sum(1 for s in steps if s.status in ("done", "skipped"))
    return {
        "enabled": True,
        "dismissed": bool(state and state.dismissed_at),
        "completed": finished == len(steps),
        "email": {
            "verified": user.email_verified_at is not None,
            "required": settings.email_verification_required,
        },
        "steps": [s.as_dict() for s in steps],
        "progress": {"done": sum(1 for s in steps if s.status == "done"), "total": len(steps)},
    }


def _ensure_state(db: OrmSession, tenant_id: UUID) -> OnboardingState:
    state = _state(db, tenant_id)
    if state is None:
        state = OnboardingState(tenant_id=tenant_id, skipped_steps=[], updated_at=utcnow())
        db.add(state)
    return state


def set_skipped(db: OrmSession, tenant_id: UUID, step: str, skipped: bool) -> None:
    state = _ensure_state(db, tenant_id)
    current = [s for s in state.skipped_steps if s != step]
    state.skipped_steps = [*current, step] if skipped else current  # reassign: JSONB change
    state.updated_at = utcnow()
    db.commit()


def set_dismissed(db: OrmSession, tenant_id: UUID, dismissed: bool) -> None:
    state = _ensure_state(db, tenant_id)
    state.dismissed_at = utcnow() if dismissed else None
    state.updated_at = utcnow()
    db.commit()
