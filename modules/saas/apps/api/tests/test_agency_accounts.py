"""Agency accounts: staff let one account create up to ten organizations."""

from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AuditEvent, Membership, User
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import Person, make_person, make_tenant


def _settings(app: FastAPI) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True, signup_creator_owner=True
    )


def _create(person: Person, name: str) -> tuple[int, dict[str, str]]:
    response = person.client.post(
        "/api/v1/tenants", json={"name": name}, headers=csrf_headers(person.client)
    )
    body = response.json()
    return response.status_code, body if response.status_code == 201 else body["error"]


def _set_agency(staff: Person, user_id: UUID, on: bool) -> int:
    return staff.client.patch(
        f"/api/v1/platform/users/{user_id}/agency",
        json={"agency": on},
        headers=csrf_headers(staff.client),
    ).status_code


def test_an_agency_account_creates_up_to_ten(app: FastAPI, db: Session) -> None:
    _settings(app)
    staff = make_person(app, "staff", staff=True, db=db)
    agency = make_person(app, "agency", db=db)
    assert _create(agency, "First")[0] == 201
    assert _create(agency, "Second")[1]["code"] == "ALREADY_PROVISIONED"
    assert "organization_limit" not in agency.client.get("/api/v1/auth/me").json()

    assert _set_agency(staff, agency.user_id, True) == 200
    for number in range(2, 11):
        assert _create(agency, f"Client {number}")[0] == 201
    me = agency.client.get("/api/v1/auth/me").json()
    assert (me["organizations_used"], me["organization_limit"]) == (10, 10)
    assert _create(agency, "Eleventh")[1]["code"] == "ORGANIZATION_LIMIT_REACHED"
    roles = db.scalars(
        select(Membership.org_role).where(Membership.user_id == agency.user_id)
    ).all()
    assert list(roles) == ["owner"] * 10

    # Another client's organization stays invisible to the agency account.
    other = make_tenant(db, "Stranger")
    assert agency.client.get(f"/api/v1/tenants/{other}").status_code == 404

    # Turning it off keeps the organizations and stops new ones.
    assert _set_agency(staff, agency.user_id, False) == 200
    assert len(agency.client.get("/api/v1/auth/me").json()["memberships"]) == 10
    assert _create(agency, "Again")[1]["code"] == "ALREADY_PROVISIONED"
    changes = db.scalars(
        select(AuditEvent.actor_user_id).where(AuditEvent.action == "platform.user.agency_changed")
    ).all()
    assert list(changes) == [staff.user_id, staff.user_id]


def test_only_platform_staff_grant_it(app: FastAPI, db: Session) -> None:
    _settings(app)
    person = make_person(app, "client", db=db)
    assert _create(person, "Mine")[0] == 201
    assert _set_agency(person, person.user_id, True) == 403
    assert db.get_one(User, person.user_id).organization_limit == 1
    staff = make_person(app, "staff", staff=True, db=db)
    assert _set_agency(staff, staff.user_id, True) == 404
