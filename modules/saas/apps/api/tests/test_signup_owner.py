"""A4 (decision D3): the self-serve sign-up creator becomes the organization's Owner.

The shared test settings pin ``signup_creator_owner`` off (fixtures model admin-led
organizations), so every test here sets it explicitly. Synthetic data only.
"""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings, get_settings
from app.db.models import AuditEvent, Invitation, Membership, Tenant, User
from app.identity.access import resolve_access
from tests.conftest import build_test_settings
from tests.helpers import PASSWORD, create_tenant, csrf_headers, logged_in
from tests.identity_helpers import join, make_person
from tests.test_platform import legacy_onboard, staff_login


def use(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


V2_OWNER: dict[str, Any] = {"identity_v2_enabled": True, "signup_creator_owner": True}


def url(tenant_id: UUID, path: str = "") -> str:
    return f"/api/v1/tenants/{tenant_id}{path}"


def membership(db: OrmSession, tenant_id: UUID | str, user_id: UUID | str) -> Membership:
    db.expire_all()
    row = db.scalar(
        select(Membership).where(
            Membership.tenant_id == UUID(str(tenant_id)), Membership.user_id == UUID(str(user_id))
        )
    )
    assert row is not None
    return row


def owner_org(app: FastAPI, db: OrmSession, label: str) -> tuple[TestClient, UUID, UUID]:
    """A creator who signed up and created an organization (room for more seats)."""
    client, payload = logged_in(app, f"{label}-{uuid4().hex[:8]}@example.com")
    tenant_id = create_tenant(client, name=f"Org {label}")
    db.execute(update(Tenant).where(Tenant.id == tenant_id).values(plan_label="business"))
    db.commit()
    return client, tenant_id, UUID(payload["id"])


def call(client: TestClient, method: str, path: str, **kwargs: Any) -> Any:
    return client.request(method, path, headers=csrf_headers(client), **kwargs)


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


# --- the default and the creator --------------------------------------------------------------


def test_the_setting_defaults_to_owner() -> None:
    assert Settings.model_fields["signup_creator_owner"].default is True
    assert Settings.model_construct().signup_creator_owner is True


def test_creator_is_owner_on_both_signup_paths(app: FastAPI, db: OrmSession) -> None:
    use(app, **V2_OWNER)
    a, a_user = logged_in(app, "owner-a@example.com")
    tenant_a = create_tenant(a)
    b, b_user = logged_in(app, "owner-b@example.com")
    provisioned = call(
        b,
        "POST",
        "/api/v1/provisioning/self-service",
        json={"client_name": "Beta Co", "bot_name": "Beta bot"},
    )
    assert provisioned.status_code == 201, provisioned.text
    tenant_b = UUID(provisioned.json()["result"]["tenant_id"])

    for client, tenant_id, user in ((a, tenant_a, a_user), (b, tenant_b, b_user)):
        row = membership(db, tenant_id, user["id"])
        # Dual-write: the legacy column stays admin, the organization role is Owner.
        assert (row.role, row.org_role, row.location_scope) == ("admin", "owner", "all")
        summary = client.get(url(tenant_id, "/summary"))
        assert summary.status_code == 200, summary.text
        assert summary.json()["role"] == "owner"

    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_b, AuditEvent.action == "self_service.admin_assigned"
        )
    )
    assert audit is not None and audit.metadata_json.get("org_role") == "owner"


def test_setting_off_keeps_the_admin_creator(app: FastAPI, db: OrmSession) -> None:
    use(app, identity_v2_enabled=True, signup_creator_owner=False)
    a, a_user = logged_in(app, "plain-a@example.com")
    tenant_a = create_tenant(a)
    b, b_user = logged_in(app, "plain-b@example.com")
    provisioned = call(
        b,
        "POST",
        "/api/v1/provisioning/self-service",
        json={"client_name": "Plain Co", "bot_name": "Plain bot"},
    )
    assert provisioned.status_code == 201, provisioned.text
    tenant_b = UUID(provisioned.json()["result"]["tenant_id"])
    for client, tenant_id, user in ((a, tenant_a, a_user), (b, tenant_b, b_user)):
        row = membership(db, tenant_id, user["id"])
        assert (row.role, row.org_role) == ("admin", None)
        assert client.get(url(tenant_id, "/summary")).json()["role"] == "admin"
    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.tenant_id == tenant_b, AuditEvent.action == "self_service.admin_assigned"
        )
    )
    assert audit is not None and "org_role" not in audit.metadata_json


def test_staff_created_organization_still_invites_an_admin(app: FastAPI, db: OrmSession) -> None:
    use(app, **V2_OWNER)
    staff = staff_login(app, db, "staff-a4@example.com")
    form = {
        "client_name": "Staff Org",
        "admin_email": "first-admin@example.com",
        "bot_name": "Staff bot",
    }
    body = legacy_onboard(app, db, staff, form, "a4-staff-1")
    tenant_id = UUID(body["result"]["tenant_id"])
    invitation = db.scalar(select(Invitation).where(Invitation.tenant_id == tenant_id))
    assert invitation is not None and invitation.role == "admin"
    # Staff do not become members, and nobody is Owner until a person is promoted.
    assert db.scalars(select(Membership).where(Membership.tenant_id == tenant_id)).all() == []


# --- with identity v2 off ---------------------------------------------------------------------


def test_with_identity_v2_off_the_owner_counts_as_admin(app: FastAPI, db: OrmSession) -> None:
    use(app, signup_creator_owner=True)
    client, tenant_id, user_id = owner_org(app, db, "legacy")
    row = membership(db, tenant_id, user_id)
    assert (row.role, row.org_role) == ("admin", "owner")
    # Legacy routes read the stored legacy role: the Owner is an admin there.
    me = client.get("/api/v1/auth/me").json()
    assert {m["tenant_id"]: m["role"] for m in me["memberships"]}[str(tenant_id)] == "admin"
    assert client.get(url(tenant_id, "/members")).status_code == 200
    # The v2-only summary route stays closed while the flag is off.
    assert client.get(url(tenant_id, "/summary")).status_code == 404


def test_with_identity_v2_off_the_last_owner_cannot_leave_or_be_demoted(
    app: FastAPI, db: OrmSession
) -> None:
    use(app, signup_creator_owner=True)
    owner, tenant_id, owner_id = owner_org(app, db, "legacy-last")
    other = make_person(app, "legacy-admin", db=db)
    join(db, tenant_id, other.user_id, "admin", org_role=None)  # a legacy second admin

    left = call(owner, "DELETE", url(tenant_id, f"/members/{owner_id}"))
    assert left.status_code == 403 and code(left) == "LAST_OWNER", left.text
    demoted = call(
        other.client, "PATCH", url(tenant_id, f"/members/{owner_id}"), json={"role": "editor"}
    )
    assert demoted.status_code == 403 and code(demoted) == "LAST_OWNER", demoted.text
    removed = call(other.client, "DELETE", url(tenant_id, f"/members/{owner_id}"))
    assert removed.status_code == 403 and code(removed) == "LAST_OWNER", removed.text
    row = membership(db, tenant_id, owner_id)
    assert (row.status, row.role, row.org_role) == ("active", "admin", "owner")


# --- Owner-only actions (identity v2 on) ------------------------------------------------------


def test_owner_holds_owner_only_permissions_and_admin_does_not(
    app: FastAPI, db: OrmSession
) -> None:
    use(app, **V2_OWNER)
    owner, tenant_id, owner_id = owner_org(app, db, "perm")
    admin = make_person(app, "perm-admin", db=db)
    join(db, tenant_id, admin.user_id, "admin")
    viewer = make_person(app, "perm-viewer", db=db)
    join(db, tenant_id, viewer.user_id, "viewer")

    tenant = db.get(Tenant, tenant_id)
    assert tenant is not None
    granted = {}
    for label, user_id in (("owner", owner_id), ("admin", admin.user_id)):
        user = db.get(User, user_id)
        assert user is not None
        access = resolve_access(
            db, user=user, tenant=tenant, membership=membership(db, tenant_id, user_id)
        )
        assert access is not None
        granted[label] = access.permissions
    for permission in ("channels.hard_delete", "team.manage_admins", "agency.manage"):
        assert permission in granted["owner"]
        assert permission not in granted["admin"]
    # Deleting an organization is platform staff only, for Owner and Admin alike.
    assert "org.delete" not in granted["owner"] and "org.delete" not in granted["admin"]

    # Only an Owner can hand out the Admin role or change an Admin.
    promote = {"role": "admin"}
    refused = call(
        admin.client, "PATCH", url(tenant_id, f"/team/members/{viewer.user_id}"), json=promote
    )
    assert refused.status_code == 403 and code(refused) == "OWNER_REQUIRED", refused.text
    allowed = call(owner, "PATCH", url(tenant_id, f"/team/members/{viewer.user_id}"), json=promote)
    assert allowed.status_code == 200, allowed.text
    # An Admin cannot demote or remove the Owner.
    demote = call(
        admin.client, "PATCH", url(tenant_id, f"/team/members/{owner_id}"), json={"role": "viewer"}
    )
    assert demote.status_code == 403 and code(demote) == "OWNER_REQUIRED", demote.text
    remove = call(admin.client, "DELETE", url(tenant_id, f"/team/members/{owner_id}"))
    assert remove.status_code == 403 and code(remove) == "OWNER_REQUIRED", remove.text


def test_the_last_owner_cannot_leave_or_be_demoted(app: FastAPI, db: OrmSession) -> None:
    use(app, **V2_OWNER)
    owner, tenant_id, owner_id = owner_org(app, db, "last")
    staff = make_person(app, "last-staff", staff=True, db=db)

    # The Owner cannot leave or demote themselves.
    left = call(owner, "DELETE", url(tenant_id, f"/team/members/{owner_id}"))
    assert left.status_code == 403 and code(left) == "SELF_EDIT", left.text
    legacy_left = call(owner, "DELETE", url(tenant_id, f"/members/{owner_id}"))
    assert legacy_left.status_code == 403 and code(legacy_left) == "SELF_EDIT", legacy_left.text
    # Even platform staff cannot demote or remove the only Owner.
    demoted = call(
        staff.client, "PATCH", url(tenant_id, f"/team/members/{owner_id}"), json={"role": "admin"}
    )
    assert demoted.status_code == 403 and code(demoted) == "LAST_OWNER", demoted.text
    removed = call(staff.client, "DELETE", url(tenant_id, f"/team/members/{owner_id}"))
    assert removed.status_code == 403 and code(removed) == "LAST_OWNER", removed.text
    row = membership(db, tenant_id, owner_id)
    assert (row.status, row.org_role) == ("active", "owner")


def test_a_second_owner_lets_the_first_one_step_down(app: FastAPI, db: OrmSession) -> None:
    use(app, **V2_OWNER)
    owner, tenant_id, owner_id = owner_org(app, db, "handover")
    second = make_person(app, "handover-second", db=db)
    join(db, tenant_id, second.user_id, "owner")
    stepped = call(
        second.client, "PATCH", url(tenant_id, f"/team/members/{owner_id}"), json={"role": "admin"}
    )
    assert stepped.status_code == 200, stepped.text
    assert membership(db, tenant_id, owner_id).org_role == "admin"


@pytest.mark.parametrize("role", ["admin", "viewer"])
def test_an_invited_second_user_is_not_owner(app: FastAPI, db: OrmSession, role: str) -> None:
    use(app, **V2_OWNER)
    owner, tenant_id, owner_id = owner_org(app, db, f"invite-{role}")
    email = f"second-{role}-{uuid4().hex[:8]}@example.com"
    invited = call(
        owner, "POST", url(tenant_id, "/team/invitations"), json={"email": email, "role": role}
    )
    assert invited.status_code == 202, invited.text
    token = invited.json()["link_path"].split("token=", 1)[1]
    accepted = TestClient(app).post(
        "/api/v1/invitations/accept-new", json={"token": token, "password": PASSWORD}
    )
    assert accepted.status_code == 200, accepted.text
    rows = db.scalars(
        select(Membership).where(Membership.tenant_id == tenant_id, Membership.status == "active")
    ).all()
    roles = {str(m.user_id): m.org_role for m in rows}
    assert roles.pop(str(owner_id)) == "owner"
    assert list(roles.values()) == [role]


# --- tenant isolation -------------------------------------------------------------------------


def test_an_owner_has_no_reach_into_another_organization(app: FastAPI, db: OrmSession) -> None:
    use(app, **V2_OWNER)
    a, tenant_a, a_id = owner_org(app, db, "iso-a")
    b, tenant_b, b_id = owner_org(app, db, "iso-b")
    b_viewer = make_person(app, "iso-b-viewer", db=db)
    join(db, tenant_b, b_viewer.user_id, "viewer")

    assert a.get(url(tenant_b, "/summary")).status_code == 404
    assert a.get(url(tenant_b, "/team/members")).status_code == 404
    promote = call(
        a, "PATCH", url(tenant_b, f"/team/members/{b_viewer.user_id}"), json={"role": "admin"}
    )
    assert promote.status_code == 404, promote.text
    remove_owner = call(a, "DELETE", url(tenant_b, f"/team/members/{b_id}"))
    assert remove_owner.status_code == 404, remove_owner.text
    # A's Owner role is not a membership anywhere else; B is untouched.
    assert (
        db.scalars(select(Membership).where(Membership.user_id == a_id)).all()[0].tenant_id
        == tenant_a
    )
    assert len(db.scalars(select(Membership).where(Membership.user_id == a_id)).all()) == 1
    assert membership(db, tenant_b, b_viewer.user_id).org_role == "viewer"
    assert membership(db, tenant_b, b_id).org_role == "owner"
