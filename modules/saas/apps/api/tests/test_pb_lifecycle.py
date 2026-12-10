"""Phase B2: lifecycle states, allowed transitions, staff override and audit."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.billing.lifecycle import (
    AUDIT_ACTION,
    LIFECYCLE_STATES,
    LOCKED_STATES,
    TRANSITIONS,
    change_lifecycle,
)
from app.core.errors import ApiError
from app.db.models import Tenant
from tests.helpers import audit_actions, seeded_tenant


def test_transition_table_is_closed_and_has_no_self_loops() -> None:
    assert LIFECYCLE_STATES == ("trial", "payment_required", "active", "past_due", "suspended")
    assert set(TRANSITIONS) == set(LIFECYCLE_STATES)
    for state, targets in TRANSITIONS.items():
        assert targets <= set(LIFECYCLE_STATES)
        assert state not in targets
    # Every state can reach active again (staff can always unlock without a force).
    for state in LIFECYCLE_STATES:
        if state != "active":
            assert "active" in TRANSITIONS[state], state
    assert LOCKED_STATES == {"payment_required", "suspended"}
    # Nothing returns to trial without a staff override.
    assert all("trial" not in targets for targets in TRANSITIONS.values())


def test_change_lifecycle_rules(app: FastAPI, db: Session) -> None:
    users = seeded_tenant(app, db, "pb-life-unit")
    try:
        tenant = db.get(Tenant, users.tenant_id)
        assert tenant is not None
        actor = users.users["staff"]["id"]
        with pytest.raises(ApiError) as unknown:
            change_lifecycle(db, tenant, "frozen", actor_user_id=actor, reason="x x x")
        assert unknown.value.status_code == 422
        with pytest.raises(ApiError) as same:
            change_lifecycle(db, tenant, "active", actor_user_id=actor, reason="x x x")
        assert same.value.code == "LIFECYCLE_UNCHANGED"
        with pytest.raises(ApiError) as invalid:
            change_lifecycle(db, tenant, "trial", actor_user_id=actor, reason="x x x")
        assert invalid.value.status_code == 409 and invalid.value.code == "INVALID_TRANSITION"
        assert tenant.lifecycle_state == "active"
        previous = change_lifecycle(
            db, tenant, "trial", actor_user_id=actor, reason="Override", force=True
        )
        assert previous == "active" and tenant.lifecycle_state == "trial"
        db.commit()
        events = audit_actions(db, AUDIT_ACTION, users.tenant_id)
        assert len(events) == 1
        assert events[0]["metadata_json"]["forced"] is True
    finally:
        users.cleanup()


def _post(users: Any, role: str, tenant_id: Any, **body: Any) -> Any:
    return users.call(role, "POST", f"/api/v1/platform/tenants/{tenant_id}/lifecycle", json=body)


def test_staff_override_route_is_audited_and_tenant_scoped(app: FastAPI, db: Session) -> None:
    a = seeded_tenant(app, db, "pb-life-a")
    b = seeded_tenant(app, db, "pb-life-b")
    try:
        url = f"/api/v1/platform/tenants/{a.tenant_id}/lifecycle"
        # Clients (every role) are refused; only staff reach the route.
        for role in ("admin", "editor", "viewer"):
            assert a.call(role, "GET", url).status_code == 403
            assert _post(a, role, a.tenant_id, state="suspended", reason="No").status_code == 403
        view = a.call("staff", "GET", url)
        assert view.status_code == 200, view.text
        assert view.json()["lifecycle_state"] == "active"
        assert view.json()["allowed_next"] == ["past_due", "payment_required", "suspended"]
        assert view.json()["entitlements_enforced"] is False

        suspended = _post(a, "staff", a.tenant_id, state="suspended", reason="Unpaid invoice")
        assert suspended.status_code == 200, suspended.text
        assert suspended.json()["lifecycle_state"] == "suspended"
        assert suspended.json()["locked"] is True
        # Not in the table: refused unless forced.
        refused = _post(a, "staff", a.tenant_id, state="trial", reason="Retry trial")
        assert (
            refused.status_code == 409 and refused.json()["error"]["code"] == "INVALID_TRANSITION"
        )
        forced = _post(a, "staff", a.tenant_id, state="trial", reason="Retry trial", force=True)
        assert forced.status_code == 200 and forced.json()["lifecycle_state"] == "trial"
        bad = _post(a, "staff", a.tenant_id, state="frozen", reason="Unknown state")
        assert bad.status_code == 422
        short = _post(a, "staff", a.tenant_id, state="active", reason="  ")
        assert short.status_code == 422
        assert _post(a, "staff", uuid4(), state="active", reason="Missing").status_code == 404

        events = audit_actions(db, AUDIT_ACTION, a.tenant_id)
        assert [(e["metadata_json"]["from"], e["metadata_json"]["to"]) for e in events] == [
            ("active", "suspended"),
            ("suspended", "trial"),
        ]
        assert [e["metadata_json"]["forced"] for e in events] == [False, True]
        assert all(str(e["actor_user_id"]) == a.users["staff"]["id"] for e in events)
        history = a.call("staff", "GET", url).json()["history"]
        assert [h["to"] for h in history] == ["trial", "suspended"]

        # Tenant B untouched, no events for it.
        db.expire_all()
        tenant_b = db.get(Tenant, b.tenant_id)
        assert tenant_b is not None and tenant_b.lifecycle_state == "active"
        assert audit_actions(db, AUDIT_ACTION, b.tenant_id) == []
    finally:
        a.cleanup()
        b.cleanup()


def test_staff_post_needs_csrf(app: FastAPI, db: Session) -> None:
    users = seeded_tenant(app, db, "pb-life-csrf")
    try:
        response = users.as_user("staff").post(
            f"/api/v1/platform/tenants/{users.tenant_id}/lifecycle",
            json={"state": "suspended", "reason": "No token"},
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "CSRF_MISSING"
    finally:
        users.cleanup()
