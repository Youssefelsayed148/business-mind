"""W1.4 setup wizard state (docs/W1-ONBOARDING-DESIGN.md section 4).

Whether a step is DONE is derived from real data each time (a bot exists, knowledge exists, a
channel is connected, the playground was used), so it cannot drift. Only skips and dismissal are
stored (``onboarding_state``). A step that cannot be used yet is ``locked`` with a machine code
the web app turns into a plain sentence:

* ``workspace_pending``: the organization has no Many workspace yet (staff map it, decision D5).
  Only while ``META_NATIVE_ENABLED`` is off; with it on, channels are connected natively (A3);
* ``not_available_yet``: the screen for this step is switched off (channels: the native Meta
  flag; documents and test: ``CLIENT_OWNED_BOTS_ENABLED``);
* ``email_unverified``: the check is required and the user has not verified their address.

A3 (true state): with ``META_NATIVE_ENABLED`` on, the channels step is done only by an active
native connection; the documents step is done only by an indexed (``ingested``) source.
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


@dataclass
class StepView:
    key: str
    status: str  # done | todo | skipped
    lock: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "status": self.status, "lock": self.lock}


def _state(db: OrmSession, tenant_id: UUID) -> OnboardingState | None:
    return db.get(OnboardingState, tenant_id)


def _derived_done(db: OrmSession, tenant: Tenant, settings: Settings) -> dict[str, bool]:
    tid = tenant.id
    if settings.meta_native_enabled:
        channel_done = (
            (ChannelConnection.tenant_id == tid)
            & (ChannelConnection.mode == "native")
            & (ChannelConnection.status == "active")
        )
    else:
        channel_done = (ChannelConnection.tenant_id == tid) & (
            ChannelConnection.status != "revoked"
        )
    has_bot = bool(
        db.scalar(select(exists().where(Bot.tenant_id == tid, Bot.status != "archived")))
    )
    return {
        "profile": has_bot and bool(tenant.name.strip()),
        "channels": bool(db.scalar(select(exists().where(channel_done)))),
        "documents": bool(
            db.scalar(select(exists().where(Source.tenant_id == tid, Source.status == "ingested")))
        ),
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
        if not settings.meta_native_enabled:
            # Delegated (Many) channels: unchanged until the native engine is switched on.
            return "workspace_pending" if tenant.many_workspace_id is None else "not_available_yet"
        return "email_unverified" if unverified else None
    if key in ("documents", "test"):
        if not settings.client_owned_bots_enabled:
            return "not_available_yet"
        return "email_unverified" if unverified else None
    return None


def build_view(db: OrmSession, tenant: Tenant, user: User, settings: Settings) -> dict[str, Any]:
    state = _state(db, tenant.id)
    skipped = set(state.skipped_steps) if state else set()
    done = _derived_done(db, tenant, settings)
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
