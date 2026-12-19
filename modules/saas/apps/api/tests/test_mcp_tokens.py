"""MCP access tokens and the AI access switch (docs/PLAN-MCP-ACCESS.md, step 1)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.auth.security import hash_token
from app.core.config import get_settings
from app.core.errors import ApiError
from app.db.models import ApiToken, Membership, User
from app.mcp_access import tokens
from tests.conftest import build_test_settings
from tests.helpers import PASSWORD, audit_actions, csrf_headers
from tests.identity_helpers import Person, join, make_person, make_tenant

TOKENS = "/api/v1/account/tokens"


@pytest.fixture
def mcp_app(app: FastAPI) -> FastAPI:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True, mcp_enabled=True
    )
    return app


def _member(app: FastAPI, db: Session, role: str = "admin") -> tuple[Person, UUID]:
    person = make_person(app, f"mcp-{role}", db=db)
    tenant_id = make_tenant(db)
    join(db, tenant_id, person.user_id, role)
    return person, tenant_id


def _create(person: Person, tenant_ids: list[UUID], **body: Any) -> Any:
    payload = {"name": "Claude", "access_level": "read", **body}
    payload["tenant_ids"] = [str(t) for t in tenant_ids]
    return person.client.post(TOKENS, json=payload, headers=csrf_headers(person.client))


def _refused(db: Session, raw: str) -> bool:
    db.expire_all()
    try:
        tokens.authenticate(db, build_test_settings(), raw)
    except ApiError as error:
        assert error.status_code == 401
        return True
    return False


def test_flag_off_answers_like_unknown_routes(app: FastAPI, db: Session) -> None:
    person, tenant_id = _member(app, db, "owner")
    for response in (
        person.client.get(TOKENS),
        _create(person, [tenant_id]),
        person.client.get(f"/api/v1/tenants/{tenant_id}/mcp-access"),
    ):
        assert response.status_code == 404 and response.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("level", ["read", "write", "owner"])
def test_token_is_shown_once_and_only_its_hash_is_stored(
    mcp_app: FastAPI, db: Session, level: str
) -> None:
    person, tenant_id = _member(mcp_app, db)
    created = _create(person, [tenant_id], access_level=level)
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    raw = created.json()["token"]
    row = db.get(ApiToken, UUID(created.json()["id"]))
    assert row is not None and row.token_hash == hash_token(raw) and raw not in row.prefix
    listed = person.client.get(TOKENS).json()
    assert [t["access_level"] for t in listed] == [level]
    assert "token" not in listed[0]
    access = tokens.authenticate(db, build_test_settings(), raw)
    assert access.tenant_ids == {tenant_id} and access.user.id == person.user_id
    assert [a["tenant_id"] for a in audit_actions(db, "mcp.token_created")] == [tenant_id]


def test_only_the_persons_own_organizations_and_csrf(mcp_app: FastAPI, db: Session) -> None:
    person, mine = _member(mcp_app, db)
    other = make_tenant(db, "Other")
    assert _create(person, [mine, other]).status_code == 404
    no_csrf = person.client.post(
        TOKENS, json={"name": "x", "access_level": "read", "tenant_ids": [str(mine)]}
    )
    assert no_csrf.status_code == 403
    assert _create(person, [mine], expires_days=91).status_code == 422
    assert _create(person, [mine], access_level="all").status_code == 422


def test_platform_staff_cannot_hold_a_token(mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id = _member(mcp_app, db)
    raw = _create(person, [tenant_id]).json()["token"]
    db.execute(update(User).where(User.id == person.user_id).values(is_platform_staff=True))
    db.commit()
    assert _refused(db, raw)
    assert _create(person, [tenant_id]).status_code == 403


def test_removed_membership_cuts_that_organization_only(mcp_app: FastAPI, db: Session) -> None:
    person, first = _member(mcp_app, db)
    second = make_tenant(db, "Second")
    join(db, second, person.user_id, "admin")
    raw = _create(person, [first, second]).json()["token"]
    db.execute(update(Membership).where(Membership.tenant_id == first).values(status="revoked"))
    db.commit()
    assert tokens.authenticate(db, build_test_settings(), raw).tenant_ids == {second}


def test_only_the_owner_blocks_ai_access(mcp_app: FastAPI, db: Session) -> None:
    admin, tenant_id = _member(mcp_app, db)
    owner = make_person(mcp_app, "mcp-owner", db=db)
    join(db, tenant_id, owner.user_id, "owner")
    raw = _create(admin, [tenant_id]).json()["token"]
    url = f"/api/v1/tenants/{tenant_id}/mcp-access"
    refused = admin.client.put(url, json={"blocked": True}, headers=csrf_headers(admin.client))
    assert refused.status_code == 403
    done = owner.client.put(url, json={"blocked": True}, headers=csrf_headers(owner.client))
    assert done.status_code == 200, done.text
    assert admin.client.get(url).json() == {"blocked": True, "blocked_areas": ["inbox"]}
    db.expire_all()
    assert tokens.authenticate(db, build_test_settings(), raw).tenant_ids == frozenset()
    assert _create(admin, [tenant_id]).json()["error"]["code"] == "AI_ACCESS_BLOCKED"
    assert len(audit_actions(db, "mcp.access_blocked")) == 1


def test_revoked_expired_unknown_and_foreign_tokens(mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id = _member(mcp_app, db)
    stranger, _ = _member(mcp_app, db)
    first = _create(person, [tenant_id]).json()
    second = _create(person, [tenant_id]).json()
    url = f"{TOKENS}/{first['id']}"
    assert stranger.client.delete(url, headers=csrf_headers(stranger.client)).status_code == 404
    assert person.client.delete(url, headers=csrf_headers(person.client)).status_code == 204
    assert _refused(db, first["token"]) and not _refused(db, second["token"])
    db.execute(update(ApiToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert _refused(db, second["token"]) and _refused(db, "bm_unknown")
    assert person.client.get(TOKENS).json() == []


def test_a_token_is_not_a_login_on_the_rest_api(mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id = _member(mcp_app, db)
    raw = _create(person, [tenant_id]).json()["token"]
    person.client.cookies.clear()
    bearer = {"Authorization": f"Bearer {raw}"}
    assert person.client.get(f"/api/v1/tenants/{tenant_id}", headers=bearer).status_code == 401
    assert person.client.get(TOKENS, headers=bearer).status_code == 401


@pytest.mark.parametrize("action", ["sign_out_everywhere", "change_password"])
def test_credential_actions_revoke_tokens(mcp_app: FastAPI, db: Session, action: str) -> None:
    person, tenant_id = _member(mcp_app, db)
    raw = _create(person, [tenant_id]).json()["token"]
    if action == "sign_out_everywhere":
        response = person.client.post(
            "/api/v1/auth/sessions/revoke-all",
            json={"keep_current": True},
            headers=csrf_headers(person.client),
        )
    else:
        response = person.client.post(
            "/api/v1/auth/change-password",
            json={"current_password": PASSWORD, "new_password": PASSWORD + "-next"},
            headers=csrf_headers(person.client),
        )
    assert response.status_code == 200, response.text
    assert _refused(db, raw)
