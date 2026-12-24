"""The action ledger (design 7.5): every write the agent proposes, its confirmation and result.

* ``propose`` records a proposal with a server-written summary and an idempotency key derived
  from conversation + tool + object + arguments, so the same proposal is never doubled.
* ``confirm_by_code`` is the customer's confirmation: ``YES 1234`` typed in the same
  conversation, where 1234 is ``signing.confirm_code(action_id)``.
* ``confirm_plain`` accepts a plain "yes" only when one request is open and it was the last
  thing the customer was sent. Either way it is the customer's own message: a model step can
  never confirm. Autonomous: runs at once. Supervised: waits for a staff approval.
* ``execute`` runs the store call once, under a row lock, with the ledger key as the store's
  idempotency key. A timeout after sending becomes ``unknown`` and the store is re-read
  before anything is said; a write is never retried blindly.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.agent import signing
from app.agent.connectors.base import StoreConnector, StoreError, StoreOutcomeUnknown, StoreRefused
from app.db.models import AgentAction, AgentTurn, Contact, Conversation, Message

PROPOSAL_LIFETIME = timedelta(minutes=10)
APPROVAL_LIFETIME = timedelta(hours=24)
# A finished action of these tools may be asked for again (same items, or an earlier address).
REPEATABLE = ("place_order", "change_address")
CONFIRM_WORDS = r"(?:yes|y|ok|okay|confirm|نعم|ايوه|أيوه|اه|تأكيد|موافق)"
_CONFIRM = re.compile(rf"^\s*{CONFIRM_WORDS}[\s,.:!-]*(\d{{4}})\s*[.!]?\s*$", re.I)

_PLAIN = re.compile(
    r"^\s*(?:yes|y|yep|yeah|yes please|ok|okay|sure|confirm|confirmed|"
    r"نعم|[اأ]يوه|[اأ]يوة|[اآ]ه|تمام|موافق|موافقة|تأكيد|تاكيد|[اأ]كيد|ماشي)[\s.,!،]*$",
    re.I,
)


@dataclass(frozen=True)
class Outcome:
    status: str  # done | failed | unknown | awaiting_approval | expired | no_match
    message_key: str
    result: dict[str, Any] | None = None


# tool -> (execute(connector, action) -> result dict, reread(connector, action) -> applied?)
Executor = Callable[[StoreConnector, AgentAction], dict[str, Any]]
Rereader = Callable[[StoreConnector, AgentAction], bool]
EXECUTORS: dict[str, tuple[Executor, Rereader]] = {}
# tool -> check(db, action, now) run just before the store call; a message key refuses it.
Check = Callable[[OrmSession, AgentAction, datetime], str | None]
CHECKS: dict[str, Check] = {}


def idempotency_key(
    conversation_id: UUID, tool: str, object_id: str | None, args: dict[str, Any]
) -> str:
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    raw = f"{conversation_id}|{tool}|{object_id or ''}|{canonical}"
    return "agt_" + hashlib.sha256(raw.encode()).hexdigest()[:40]


def propose(
    db: OrmSession,
    *,
    tenant_id: UUID,
    conversation_id: UUID,
    contact_id: UUID | None,
    tool: str,
    object_kind: str | None,
    object_id: str | None,
    arguments: dict[str, Any],
    summary: str,
    now: datetime,
) -> AgentAction:
    base = idempotency_key(conversation_id, tool, object_id, arguments)
    previous = db.scalars(
        select(AgentAction)
        .where(
            AgentAction.tenant_id == tenant_id,
            AgentAction.idempotency_key.startswith(base, autoescape=True),
        )
        .order_by(AgentAction.created_at.desc())
        .with_for_update()
    ).all()
    key = base
    if previous:
        existing = previous[0]
        if existing.status in ("proposed", "expired", "failed"):
            existing.status = "proposed"
            existing.summary = summary
            existing.result_code = existing.result = None
            existing.confirmed_via = existing.decided_by = None
            existing.created_at = existing.updated_at = now
            existing.expires_at = now + PROPOSAL_LIFETIME
            db.flush()
            return existing
        if existing.status != "done" or tool not in REPEATABLE:
            return existing
        key = f"{base}_{len(previous) + 1}"
    action = AgentAction(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        contact_id=contact_id,
        tool=tool,
        object_kind=object_kind,
        object_id=object_id,
        arguments=arguments,
        summary=summary,
        status="proposed",
        idempotency_key=key,
        created_at=now,
        expires_at=now + PROPOSAL_LIFETIME,
        updated_at=now,
    )
    db.add(action)
    db.flush()
    return action


def parse_confirmation(text: str) -> str | None:
    match = _CONFIRM.match(text or "")
    return match.group(1) if match else None


def is_plain_yes(text: str) -> bool:
    return _PLAIN.match(text or "") is not None


def open_proposals(
    db: OrmSession, *, tenant_id: UUID, conversation_id: UUID, now: datetime
) -> list[AgentAction]:
    return list(
        db.scalars(
            select(AgentAction)
            .where(
                AgentAction.tenant_id == tenant_id,
                AgentAction.conversation_id == conversation_id,
                AgentAction.status == "proposed",
                AgentAction.expires_at > now,
            )
            .with_for_update()
        )
    )


def find_plain(
    db: OrmSession,
    *,
    tenant_id: UUID,
    conversation_id: UUID,
    visitor_message: Message,
    now: datetime,
) -> tuple[AgentAction, str] | None:
    """The one request a plain "yes" can mean, and the language it was shown in.

    It must be the only open request, shown by the latest agent turn, and that turn's message
    must be the only thing sent to the customer since (and not known to have failed).
    """
    turn = db.scalar(
        select(AgentTurn)
        .where(
            AgentTurn.tenant_id == tenant_id,
            AgentTurn.conversation_id == conversation_id,
            AgentTurn.mode != "shadow",
        )
        .order_by(AgentTurn.created_at.desc())
        .limit(1)
    )
    shown = [s for s in (turn.steps if turn else []) if s.get("step") == "proposal"]
    if turn is None or len(shown) != 1:
        return None
    sent = db.scalars(
        select(Message)
        .where(
            Message.tenant_id == tenant_id,
            Message.conversation_id == conversation_id,
            Message.sender_type.not_in(("visitor", "automation")),
            Message.created_at >= turn.created_at,
        )
        .order_by(Message.created_at)
        .limit(2)
    ).all()
    if len(sent) != 1 or sent[0].sender_type != "ai" or sent[0].delivery_status == "failed":
        return None
    if sent[0].created_at >= visitor_message.created_at:
        return None  # the "yes" was written before the summary was sent
    waiting = open_proposals(db, tenant_id=tenant_id, conversation_id=conversation_id, now=now)
    if len(waiting) != 1 or str(waiting[0].id) != shown[0].get("action_id"):
        return None
    return waiting[0], str(shown[0].get("language") or "en")


def find_by_code(
    db: OrmSession, *, key: str, tenant_id: UUID, conversation_id: UUID, code: str
) -> AgentAction | None:
    for action in db.scalars(
        select(AgentAction)
        .where(
            AgentAction.tenant_id == tenant_id,
            AgentAction.conversation_id == conversation_id,
            AgentAction.status == "proposed",
        )
        .order_by(AgentAction.created_at.desc())
        .limit(10)
        .with_for_update()
    ):
        if signing.confirm_code(key, action.id) == code:
            return action
    return None


def find_confirmed(
    db: OrmSession, *, key: str, tenant_id: UUID, conversation_id: UUID, code: str
) -> AgentAction | None:
    """An action this code already confirmed, so a repeated "YES 1234" says so."""
    for action in db.scalars(
        select(AgentAction)
        .where(
            AgentAction.tenant_id == tenant_id,
            AgentAction.conversation_id == conversation_id,
            AgentAction.status.in_(("confirmed", "running", "done", "unknown")),
        )
        .order_by(AgentAction.created_at.desc())
        .limit(10)
    ):
        if signing.confirm_code(key, action.id) == code:
            return action
    return None


def confirm_by_code(
    db: OrmSession,
    *,
    key: str,
    tenant_id: UUID,
    conversation_id: UUID,
    code: str,
    autonomy: str,
    connector: StoreConnector | None,
    now: datetime,
) -> tuple[Outcome, AgentAction | None]:
    action = find_by_code(
        db, key=key, tenant_id=tenant_id, conversation_id=conversation_id, code=code
    )
    if action is None:
        earlier = find_confirmed(
            db, key=key, tenant_id=tenant_id, conversation_id=conversation_id, code=code
        )
        if earlier is None:
            return Outcome("no_match", "confirm_no_match"), None
        message = "confirm_awaiting_staff" if earlier.status == "confirmed" else "action_already"
        return Outcome("already", message), earlier
    if action.expires_at <= now:
        action.status, action.updated_at = "expired", now
        db.flush()
        return Outcome("expired", "confirm_expired"), action
    return confirm(
        db, action, via="customer_code", autonomy=autonomy, connector=connector, now=now
    ), action


def confirm(
    db: OrmSession,
    action: AgentAction,
    *,
    via: str,
    autonomy: str,
    connector: StoreConnector | None,
    now: datetime,
) -> Outcome:
    """The customer said yes to this open request. Caller holds the row (FOR UPDATE)."""
    action.status = "confirmed"
    action.confirmed_via = via
    action.updated_at = now
    if autonomy != "autonomous":
        action.expires_at = now + APPROVAL_LIFETIME
        db.flush()
        return Outcome("awaiting_approval", "confirm_awaiting_staff")
    db.flush()
    return execute(db, action, connector, now=now)


def execute(
    db: OrmSession, action: AgentAction, connector: StoreConnector | None, *, now: datetime
) -> Outcome:
    """Run a confirmed action once. Caller holds the row (FOR UPDATE) in this transaction.

    Commits twice: "running" before the store call and the result right after it, so a later
    error in the turn cannot erase the record of something the store already did.
    """
    if action.status != "confirmed":
        return Outcome(action.status, "action_not_runnable")
    if connector is None or action.tool not in EXECUTORS:
        action.status, action.result_code, action.updated_at = "failed", "STORE_UNAVAILABLE", now
        db.flush()
        return Outcome("failed", "action_failed")
    check = CHECKS.get(action.tool)
    refused = check(db, action, now) if check is not None else None
    if refused is not None:
        action.status, action.result_code, action.updated_at = "failed", refused.upper(), now
        db.commit()
        return Outcome("failed", refused)
    action.status, action.updated_at = "running", now
    db.commit()
    outcome = _call_store(db, action, connector, now=now)
    db.commit()
    return outcome


def _call_store(
    db: OrmSession, action: AgentAction, connector: StoreConnector, *, now: datetime
) -> Outcome:
    run, reread = EXECUTORS[action.tool]
    try:
        result = run(connector, action)
    except StoreOutcomeUnknown:
        try:
            applied = reread(connector, action)
        except StoreError:
            applied = None
        if applied:
            action.status, action.result_code = "done", "REREAD_APPLIED"
            action.result = {"reread": True}
        elif applied is False:
            action.status, action.result_code = "failed", "NOT_APPLIED"
        else:
            action.status, action.result_code = "unknown", "OUTCOME_UNKNOWN"
        action.updated_at = now
        db.flush()
        return Outcome(
            action.status,
            {"done": "action_done", "failed": "action_failed"}.get(action.status, "action_unknown"),
            action.result,
        )
    except StoreRefused as exc:
        action.status, action.result_code, action.updated_at = "failed", exc.code[:60], now
        db.flush()
        return Outcome("failed", "action_refused")
    except StoreError as exc:
        action.status, action.result_code, action.updated_at = "failed", exc.code[:60], now
        db.flush()
        return Outcome("failed", "action_failed")
    action.status, action.result_code, action.result, action.updated_at = "done", "OK", result, now
    db.flush()
    return Outcome("done", "action_done", result)


def lock_customer(db: OrmSession, action: AgentAction) -> None:
    """Serialise checks that count one customer's actions."""
    model = Contact if action.contact_id is not None else Conversation
    row_id = action.contact_id or action.conversation_id
    db.execute(select(model.id).where(model.id == row_id).with_for_update())


def lock(db: OrmSession, tenant_id: UUID, action_id: UUID) -> AgentAction | None:
    return db.scalar(
        select(AgentAction)
        .where(AgentAction.tenant_id == tenant_id, AgentAction.id == action_id)
        .with_for_update()
    )
