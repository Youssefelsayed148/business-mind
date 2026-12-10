"""Tenant lifecycle states and their transitions (Phase B2).

The state is data on ``tenants.lifecycle_state``; it is separate from ``tenants.status``
(active/archived, which decides whether the organization exists for its members at all) and
from the plan label (which decides what the plan unlocks). Nothing reads it while
ENTITLEMENTS_ENFORCED is off.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy.orm import Session as OrmSession

from app.core.audit import record_audit
from app.core.errors import ApiError
from app.db.models import Tenant

LIFECYCLE_STATES: Final[tuple[str, ...]] = (
    "trial",
    "payment_required",
    "active",
    "past_due",
    "suspended",
)
DEFAULT_STATE: Final[str] = "active"

# Allowed transitions for ordinary (provider- or schedule-driven) changes. Staff may force any
# other change with ``force=True``; that is the audited override.
TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "trial": frozenset({"active", "payment_required", "suspended"}),
    "payment_required": frozenset({"active", "suspended"}),
    "active": frozenset({"past_due", "payment_required", "suspended"}),
    "past_due": frozenset({"active", "payment_required", "suspended"}),
    "suspended": frozenset({"active", "payment_required"}),
}

# States that lock every gated route while enforcement is on (the "payment needed" screen).
# past_due is a grace period: gated routes keep working and the UI shows a warning only.
LOCKED_STATES: Final[frozenset[str]] = frozenset({"payment_required", "suspended"})

AUDIT_ACTION: Final[str] = "platform.tenant.lifecycle_changed"


def allowed_next(state: str) -> list[str]:
    return sorted(TRANSITIONS.get(state, frozenset()))


def is_locked(state: str) -> bool:
    return state in LOCKED_STATES


def change_lifecycle(
    db: OrmSession,
    tenant: Tenant,
    to_state: str,
    *,
    actor_user_id: UUID | None,
    reason: str,
    force: bool = False,
    source: str = "staff",
) -> str:
    """Move ``tenant`` to ``to_state`` and add an audit event in the caller's transaction.

    Returns the previous state. Raises 422 for an unknown state and 409 for a transition the
    table does not allow (unless ``force``) or a change to the same state.
    """
    if to_state not in LIFECYCLE_STATES:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Unknown lifecycle state.",
            details={"allowed": list(LIFECYCLE_STATES)},
        )
    previous = tenant.lifecycle_state
    if previous == to_state:
        raise ApiError(409, "LIFECYCLE_UNCHANGED", "The organization is already in that state.")
    if not force and to_state not in TRANSITIONS.get(previous, frozenset()):
        raise ApiError(
            409,
            "INVALID_TRANSITION",
            "That lifecycle change is not allowed without a staff override.",
            details={"from": previous, "to": to_state, "allowed": allowed_next(previous)},
        )
    tenant.lifecycle_state = to_state
    tenant.lifecycle_changed_at = datetime.now(UTC)
    record_audit(
        db,
        action=AUDIT_ACTION,
        tenant_id=tenant.id,
        actor_user_id=actor_user_id,
        target_type="tenant",
        target_id=str(tenant.id),
        metadata={
            "from": previous,
            "to": to_state,
            "reason": reason,
            "forced": force,
            "source": source,
        },
    )
    return previous
