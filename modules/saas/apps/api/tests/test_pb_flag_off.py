"""Phase B3: ENTITLEMENTS_ENFORCED. Flag off equals today on every gated route; flag on
denies every gated route when locked; staff unlock; tenant isolation."""

from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.billing.entitlements import GATED_ROUTES, PLACEHOLDER_PLAN_ENTITLEMENTS
from app.core.config import get_settings
from tests.conftest import build_test_settings
from tests.helpers import TenantUsers, seeded_tenant


def _entitlement_keys(dependant: Dependant) -> set[str]:
    found: set[str] = set()
    for sub in dependant.dependencies:
        key = getattr(sub.call, "entitlement_key", None)
        if key is not None:
            found.add(key)
        found |= _entitlement_keys(sub)
    return found


def _api_routes(routes: list[Any]) -> list[APIRoute]:
    """Every APIRoute, also inside included routers (FastAPI keeps them wrapped)."""
    out: list[APIRoute] = []
    for route in routes:
        if isinstance(route, APIRoute):
            out.append(route)
        elif (inner := getattr(route, "original_router", None)) is not None:
            out.extend(_api_routes(list(inner.routes)))
    return out


def test_app_gates_exactly_the_reviewed_routes(app: FastAPI) -> None:
    gated: dict[tuple[str, str], str] = {}
    routes = _api_routes(list(app.routes))
    assert len(routes) > 100
    for route in routes:
        keys = _entitlement_keys(route.dependant)
        assert len(keys) <= 1, (route.path, keys)
        for method in route.methods or ():
            if keys:
                gated[(method, route.path)] = next(iter(keys))
    assert gated == GATED_ROUTES


def _settings(app: FastAPI, **overrides: Any) -> None:
    # META_NATIVE_ENABLED on so the Meta connect routes reach their handlers (and the gate).
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        meta_native_enabled=True, **overrides
    )


def _set(db: Session, users: TenantUsers, plan: str, state: str) -> None:
    db.execute(
        text(
            "UPDATE tenants SET plan_label = :p, lifecycle_state = :s WHERE id = CAST(:t AS uuid)"
        ),
        {"p": plan, "s": state, "t": str(users.tenant_id)},
    )
    db.commit()


def _call_all(users: TenantUsers, role: str = "admin") -> dict[tuple[str, str], tuple[int, Any]]:
    out: dict[tuple[str, str], tuple[int, Any]] = {}
    for method, template in sorted(GATED_ROUTES):
        url = template.replace("{tenant_id}", str(users.tenant_id))
        kwargs: dict[str, Any] = {} if method == "GET" else {"json": {}}
        response = users.call(role, method, url, **kwargs)
        try:
            body = response.json()
            code = body.get("error", {}).get("code") if isinstance(body, dict) else None
        except ValueError:
            code = None
        out[(method, template)] = (response.status_code, code)
    return out


def test_flag_off_every_gated_route_answers_as_today(app: FastAPI, db: Session) -> None:
    unlocked = seeded_tenant(app, db, "pb-off-open", plan_label="business")
    locked = seeded_tenant(app, db, "pb-off-locked", plan_label="free")
    try:
        _settings(app)  # ENTITLEMENTS_ENFORCED off (default)
        baseline = _call_all(unlocked)
        assert set(baseline) == set(GATED_ROUTES)
        for state in ("trial", "payment_required", "active", "past_due", "suspended"):
            _set(db, locked, "free", state)
            assert _call_all(locked) == baseline, state
        for status, code in baseline.values():
            assert status not in (402,) and code not in ("PAYMENT_REQUIRED", "PLAN_LOCKED")
        # The data and contacts exports really succeed today (and still do).
        assert baseline[("GET", "/api/v1/tenants/{tenant_id}/data/export")][0] == 200
        assert baseline[("GET", "/api/v1/tenants/{tenant_id}/contacts/export.csv")][0] == 200
        # Flag on with an unlocked organization on a plan that has every key: identical too.
        _settings(app, entitlements_enforced=True)
        assert _call_all(unlocked) == baseline
    finally:
        unlocked.cleanup()
        locked.cleanup()


def test_flag_on_denies_every_gated_route_when_locked_and_staff_unlocks(
    app: FastAPI, db: Session
) -> None:
    a = seeded_tenant(app, db, "pb-on-a", plan_label="business")
    b = seeded_tenant(app, db, "pb-on-b", plan_label="business")
    try:
        _settings(app)
        baseline = _call_all(b)
        _settings(app, entitlements_enforced=True)
        # Locked lifecycle: 402 on every gated route, for every client role.
        _set(db, a, "business", "payment_required")
        for key, (status, code) in _call_all(a).items():
            assert (status, code) == (402, "PAYMENT_REQUIRED"), (key, status, code)
        # Lower roles never get through either (their role check or the gate refuses).
        for role in ("editor", "viewer"):
            for key, (status, code) in _call_all(a, role).items():
                assert (status, code) in ((402, "PAYMENT_REQUIRED"), (403, "FORBIDDEN")), (
                    role,
                    key,
                    status,
                    code,
                )
        # Tenant isolation: B (active) is unaffected by A's state.
        assert _call_all(b) == baseline
        # Staff unlock through the audited override route; the gate opens again.
        response = a.call(
            "staff",
            "POST",
            f"/api/v1/platform/tenants/{a.tenant_id}/lifecycle",
            json={"state": "active", "reason": "Demo unlock"},
        )
        assert response.status_code == 200, response.text
        assert _call_all(a) == baseline
        # Plan without the key: 403 PLAN_LOCKED on exactly the routes of missing keys.
        _set(db, a, "free", "active")
        for key, (status, code) in _call_all(a).items():
            assert (status, code) == (403, "PLAN_LOCKED"), (key, status, code)
        _set(db, a, "starter", "active")
        starter_keys = PLACEHOLDER_PLAN_ENTITLEMENTS["starter"]
        for route, result in _call_all(a).items():
            if GATED_ROUTES[route] in starter_keys:
                assert result == baseline[route], route
            else:
                assert result == (403, "PLAN_LOCKED"), route
        # Staff working in a locked organization are not refused by the gate.
        _set(db, a, "free", "suspended")
        for result in _call_all(a, "staff").values():
            assert result[1] not in ("PAYMENT_REQUIRED", "PLAN_LOCKED")
    finally:
        a.cleanup()
        b.cleanup()


def test_flag_on_gate_runs_after_authentication(app: FastAPI, db: Session) -> None:
    from fastapi.testclient import TestClient

    users = seeded_tenant(app, db, "pb-on-anon", plan_label="free")
    anonymous = TestClient(app)
    try:
        _settings(app, entitlements_enforced=True)
        _set(db, users, "free", "suspended")
        for method, template in GATED_ROUTES:
            url = template.replace("{tenant_id}", str(users.tenant_id))
            assert anonymous.request(method, url).status_code == 401, (method, template)
    finally:
        users.cleanup()
        anonymous.close()
