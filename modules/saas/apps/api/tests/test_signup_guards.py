"""W1.3: signup guards (docs/W1-ONBOARDING-DESIGN.md section 3).

Flags off first (identical behaviour: no limit, no filter, starter plan, no Owner). Then the
per-IP, per-email and platform-wide limits, the disposable-domain filter, the free plan on
POST /tenants, the Owner creator (D7), the provisioning limit and isolation between two
fresh signups.
"""

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session as OrmSession

from app.core.config import get_settings
from app.core.disposable import disposable_domains, is_disposable
from app.db.models import Membership, Tenant
from tests.conftest import build_test_settings, csrf_headers
from tests.helpers import PASSWORD, create_tenant, logged_in

GUARDS: dict[str, Any] = {"signup_guards_enabled": True}


def use(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def register(app: FastAPI, email: str, ip: str = "10.0.0.1") -> Any:
    return TestClient(app).post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD},
        headers={"X-Forwarded-For": ip},
    )


def counters(db: OrmSession, prefix: str) -> int:
    return int(
        db.scalar(
            text("SELECT count(*) FROM rate_limit_counters WHERE bucket_key LIKE :p"),
            {"p": f"{prefix}%"},
        )
        or 0
    )


# --- flags off: nothing changes ---------------------------------------------------------------


def test_flags_off_no_limit_no_filter_and_no_counters(app: FastAPI, db: OrmSession) -> None:
    for i in range(8):
        assert register(app, f"free{i}@mailinator.com").status_code == 201
    assert counters(db, "register-") == 0


def test_flags_off_tenant_is_free_and_creator_is_plain_admin(app: FastAPI, db: OrmSession) -> None:
    client, _ = logged_in(app, "plain@example.com")
    tenant_id = create_tenant(client)
    db.expire_all()
    # A client's own organization is free with or without the guards: sign-up no longer makes it.
    assert db.get(Tenant, tenant_id).plan_label == "free"  # type: ignore[union-attr]
    member = db.scalar(select(Membership).where(Membership.tenant_id == tenant_id))
    assert member is not None and member.role == "admin" and member.org_role is None


def test_with_self_serve_off_the_invitation_rule_still_applies_and_nothing_is_counted(
    app: FastAPI, db: OrmSession
) -> None:
    use(app, self_serve_signup=False, **GUARDS)
    response = register(app, "nobody@example.com")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "INVITATION_REQUIRED"
    assert counters(db, "register-") == 0


# --- limits ----------------------------------------------------------------------------------


def test_per_ip_limit_then_429(app: FastAPI, db: OrmSession) -> None:
    use(app, **GUARDS, signup_ip_hourly_limit=3)
    assert [register(app, f"ip{i}@example.com", "10.1.1.1").status_code for i in range(3)] == [
        201,
        201,
        201,
    ]
    blocked = register(app, "ip3@example.com", "10.1.1.1")
    assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "RATE_LIMITED"
    # Another address is not affected.
    assert register(app, "other@example.com", "10.9.9.9").status_code == 201
    # The raw address is never stored, only its digest.
    keys = " ".join(
        db.scalars(
            text("SELECT bucket_key FROM rate_limit_counters WHERE bucket_key LIKE 'register-ip%'")
        )
    )
    assert "10.1.1.1" not in keys


def test_per_email_limit_counts_refused_attempts_too(app: FastAPI, db: OrmSession) -> None:
    use(app, **GUARDS, signup_email_hourly_limit=3)
    codes = [register(app, "same@example.com", f"10.2.2.{i}").status_code for i in range(4)]
    assert codes == [201, 409, 409, 429]


def test_global_breaker_answers_signup_busy(app: FastAPI) -> None:
    use(app, **GUARDS, signup_global_hourly_limit=2)
    assert register(app, "g1@example.com", "10.3.3.1").status_code == 201
    assert register(app, "g2@example.com", "10.3.3.2").status_code == 201
    busy = register(app, "g3@example.com", "10.3.3.3")
    assert busy.status_code == 429 and busy.json()["error"]["code"] == "SIGNUP_BUSY"


def test_guards_do_not_apply_when_the_flag_is_off_even_with_many_tries(app: FastAPI) -> None:
    use(app, signup_ip_hourly_limit=1)  # the numbers alone do nothing
    assert register(app, "a1@example.com", "10.4.4.4").status_code == 201
    assert register(app, "a2@example.com", "10.4.4.4").status_code == 201


# --- disposable domains -----------------------------------------------------------------------


def test_matcher() -> None:
    assert "mailinator.com" in disposable_domains()
    assert is_disposable("x@mailinator.com")
    assert is_disposable("x@MAILINATOR.COM")
    assert is_disposable("x@sub.mailinator.com")
    assert not is_disposable("x@notmailinator.com")
    assert not is_disposable("x@gmail.com")
    assert not is_disposable("no-at-sign")
    assert not is_disposable("x@")


def test_disposable_domain_refused_only_with_the_flag(app: FastAPI, db: OrmSession) -> None:
    use(app, signup_block_disposable=True)
    refused = register(app, "tmp@yopmail.com")
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "DISPOSABLE_EMAIL"
    assert register(app, "real@example.com").status_code == 201
    use(app)
    assert register(app, "tmp@yopmail.com").status_code == 201


# --- plan and role -------------------------------------------------------------------------------


def test_guards_put_a_new_organization_on_the_free_plan(app: FastAPI, db: OrmSession) -> None:
    use(app, **GUARDS)
    client, _ = logged_in(app, "free@example.com")
    tenant_id = create_tenant(client)
    db.expire_all()
    assert db.get(Tenant, tenant_id).plan_label == "free"  # type: ignore[union-attr]


def test_creator_becomes_owner_with_the_flag_on_both_paths(app: FastAPI, db: OrmSession) -> None:
    use(app, signup_creator_owner=True)
    a, _ = logged_in(app, "own-a@example.com")
    tenant_a = create_tenant(a)
    b, _ = logged_in(app, "own-b@example.com")
    provisioned = b.post(
        "/api/v1/provisioning/self-service",
        json={"client_name": "Beta Co", "bot_name": "Beta bot"},
        headers=csrf_headers(b),
    )
    assert provisioned.status_code == 201, provisioned.text
    tenant_b = provisioned.json()["result"]["tenant_id"]
    db.expire_all()
    roles = {
        str(m.tenant_id): (m.role, m.org_role)
        for m in db.scalars(
            select(Membership).where(Membership.tenant_id.in_([tenant_a, tenant_b]))
        )
    }
    assert roles[str(tenant_a)] == ("admin", "owner")
    assert roles[str(tenant_b)] == ("admin", "owner")


def test_provisioning_limit_per_ip(app: FastAPI) -> None:
    use(app, **GUARDS, provision_ip_hourly_limit=2)
    client, _ = logged_in(app, "prov@example.com")
    body = {"client_name": "Gamma Co", "bot_name": "Gamma bot"}
    headers = {**csrf_headers(client), "X-Forwarded-For": "10.7.7.7"}
    codes = [
        client.post("/api/v1/provisioning/self-service", json=body, headers=headers).status_code
        for _ in range(3)
    ]
    assert codes == [201, 201, 429]


# --- isolation between two fresh signups ----------------------------------------------------------


def test_two_new_signups_cannot_see_each_other(app: FastAPI, db: OrmSession) -> None:
    use(app, **GUARDS)
    a, _ = logged_in(app, "iso-a@example.com")
    b, _ = logged_in(app, "iso-b@example.com")
    tenant_a, tenant_b = create_tenant(a, "Alpha"), create_tenant(b, "Beta")
    for client, other in ((a, tenant_b), (b, tenant_a)):
        assert client.get(f"/api/v1/tenants/{other}/invitations").status_code == 404
        assert client.get(f"/api/v1/tenants/{other}/bots").status_code == 404
    assert a.get(f"/api/v1/tenants/{tenant_a}/bots").status_code == 200
