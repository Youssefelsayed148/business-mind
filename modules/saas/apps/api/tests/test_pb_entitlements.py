"""Phase B1: entitlement keys per plan, the server-side helper and the tenant read route."""

from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.billing.entitlements import (
    ENTITLEMENT_KEYS,
    GATED_ROUTES,
    PLACEHOLDER_PLAN_ENTITLEMENTS,
    entitlements_for,
    require_entitlement,
    requires_entitlement,
)
from app.core.config import get_settings
from app.core.errors import ApiError
from app.db.models import Tenant
from app.quotas.plans import PLAN_LABELS
from tests.conftest import build_test_settings
from tests.helpers import seeded_tenant


def _tenant(plan: str = "business", state: str = "active") -> Tenant:
    return Tenant(name="T", slug="t", plan_label=plan, lifecycle_state=state)


def test_every_plan_has_entitlements_and_keys_are_known() -> None:
    assert set(PLACEHOLDER_PLAN_ENTITLEMENTS) == set(PLAN_LABELS)
    for keys in PLACEHOLDER_PLAN_ENTITLEMENTS.values():
        assert keys <= set(ENTITLEMENT_KEYS)
    assert set(GATED_ROUTES.values()) <= set(ENTITLEMENT_KEYS)
    assert entitlements_for("free") == frozenset()
    assert entitlements_for("no-such-plan") == frozenset()
    assert "followups" in entitlements_for("pro")
    assert "followups" not in entitlements_for("starter")


def test_helper_is_a_no_op_while_the_flag_is_off() -> None:
    off = build_test_settings()
    assert off.entitlements_enforced is False
    for state in ("trial", "payment_required", "active", "past_due", "suspended"):
        for key in ENTITLEMENT_KEYS:
            require_entitlement(_tenant("free", state), key, settings=off)


def test_helper_with_the_flag_on() -> None:
    on = build_test_settings(entitlements_enforced=True)
    require_entitlement(_tenant("business"), "followups", settings=on)
    require_entitlement(_tenant("pro", "trial"), "followups", settings=on)
    # past_due is a grace period: still allowed.
    require_entitlement(_tenant("pro", "past_due"), "followups", settings=on)
    with pytest.raises(ApiError) as plan_locked:
        require_entitlement(_tenant("starter"), "followups", settings=on)
    assert plan_locked.value.status_code == 403 and plan_locked.value.code == "PLAN_LOCKED"
    for state in ("payment_required", "suspended"):
        with pytest.raises(ApiError) as payment:
            require_entitlement(_tenant("business", state), "data_export", settings=on)
        assert payment.value.status_code == 402 and payment.value.code == "PAYMENT_REQUIRED"
    # Staff are never refused.
    require_entitlement(_tenant("free", "suspended"), "data_export", settings=on, is_staff=True)
    with pytest.raises(ApiError):
        require_entitlement(_tenant(), "unknown-key", settings=on)
    with pytest.raises(ValueError):
        requires_entitlement("unknown-key")


def _settings(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def test_entitlements_route_flag_off_404_flag_on_reads_own_tenant(
    app: FastAPI, db: Session
) -> None:
    a = seeded_tenant(app, db, "pb-ent-a", plan_label="starter")
    b = seeded_tenant(app, db, "pb-ent-b", plan_label="business")
    anonymous = TestClient(app)
    try:
        url_a = f"/api/v1/tenants/{a.tenant_id}/entitlements"
        url_b = f"/api/v1/tenants/{b.tenant_id}/entitlements"
        # Flag off (default): every member gets the unknown-route 404; anonymous still 401.
        for role in ("admin", "editor", "viewer", "staff"):
            response = a.call(role, "GET", url_a)
            assert response.status_code == 404, (role, response.text)
            assert response.json() == {"detail": "Not Found"}
        assert anonymous.get(url_a).status_code == 401

        _settings(app, entitlements_enforced=True)
        db.execute(
            text("UPDATE tenants SET lifecycle_state = 'past_due' WHERE id = CAST(:t AS uuid)"),
            {"t": str(a.tenant_id)},
        )
        db.commit()
        for role in ("admin", "editor", "viewer", "staff"):
            response = a.call(role, "GET", url_a)
            assert response.status_code == 200, (role, response.text)
        body = a.call("viewer", "GET", url_a).json()
        assert body["enforced"] is True
        assert body["plan_label"] == "starter"
        assert body["lifecycle_state"] == "past_due"
        assert body["locked"] is False
        assert body["entitlements"] == {
            "channels_meta": True,
            "data_export": True,
            "followups": False,
        }
        # Tenant isolation: A's members cannot read B, B reads its own state.
        for role in ("admin", "editor", "viewer"):
            assert a.call(role, "GET", url_b).status_code == 404
        other = b.call("viewer", "GET", url_b).json()
        assert other["lifecycle_state"] == "active" and other["plan_label"] == "business"
        assert anonymous.get(url_a).status_code == 401
    finally:
        a.cleanup()
        b.cleanup()
        anonymous.close()


def test_existing_and_new_tenants_default_to_active(app: FastAPI, db: Session) -> None:
    users = seeded_tenant(app, db, "pb-default")
    try:
        tenant = db.get(Tenant, UUID(str(users.tenant_id)))
        assert tenant is not None and tenant.lifecycle_state == "active"
        assert tenant.lifecycle_changed_at is None
    finally:
        users.cleanup()
