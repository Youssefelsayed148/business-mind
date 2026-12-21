"""Short refs for objects shown to the model (design 7.2).

The model gets ``O1`` instead of a store order id, ``P2`` instead of a product id. Refs live in
``agent_refs`` for ONE conversation: a ref from another conversation, a ref of the wrong kind,
or a raw id never resolves. The same object keeps the same ref within a conversation.
"""

from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.db.models import AgentRef

PREFIX = {"order": "O", "product": "P", "ticket": "T", "refund": "R"}
_REF = re.compile(r"^([OPTR])([1-9][0-9]{0,3})$")


def issue(
    db: OrmSession, tenant_id: UUID, conversation_id: UUID, kind: str, external_id: str
) -> str:
    existing = db.scalar(
        select(AgentRef.ref).where(
            AgentRef.conversation_id == conversation_id,
            AgentRef.tenant_id == tenant_id,
            AgentRef.kind == kind,
            AgentRef.external_id == external_id,
        )
    )
    if existing is not None:
        return existing
    count = db.scalar(
        select(func.count())
        .select_from(AgentRef)
        .where(AgentRef.conversation_id == conversation_id, AgentRef.kind == kind)
    )
    ref = f"{PREFIX[kind]}{int(count or 0) + 1}"
    db.add(
        AgentRef(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            ref=ref,
            kind=kind,
            external_id=external_id,
        )
    )
    db.flush()
    return ref


def resolve(
    db: OrmSession, tenant_id: UUID, conversation_id: UUID, kind: str, ref: object
) -> str | None:
    """The real id behind ``ref`` for this conversation and kind, else None."""
    if not isinstance(ref, str):
        return None
    match = _REF.match(ref.strip().upper())
    if match is None or match.group(1) != PREFIX[kind]:
        return None
    return db.scalar(
        select(AgentRef.external_id).where(
            AgentRef.tenant_id == tenant_id,
            AgentRef.conversation_id == conversation_id,
            AgentRef.kind == kind,
            AgentRef.ref == match.group(0),
        )
    )
