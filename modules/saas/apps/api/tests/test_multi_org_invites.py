"""One account invited into several client organizations (MCP plan, step 0)."""

from typing import Any

from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.core.config import get_settings
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import join, make_person, make_tenant


def test_one_account_accepts_invites_from_two_clients_and_works_in_both(
    app: FastAPI, db: Session
) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True, client_owned_bots_enabled=True
    )
    consultant = make_person(app, "consultant", db=db)
    tenants = []
    for name in ("Alpha", "Beta"):
        tenant_id = make_tenant(db, name)
        owner = make_person(app, f"{name.lower()}-owner", db=db)
        join(db, tenant_id, owner.user_id, "owner")
        invited = owner.client.post(
            f"/api/v1/tenants/{tenant_id}/team/invitations",
            json={"email": consultant.email, "role": "admin"},
            headers=csrf_headers(owner.client),
        )
        assert invited.status_code == 202, invited.text
        link: str = invited.json()["link_path"]
        accepted = consultant.client.post(
            "/api/v1/invitations/accept",
            json={"token": link.rsplit("=", 1)[-1]},
            headers=csrf_headers(consultant.client),
        )
        assert accepted.status_code == 200, accepted.text
        tenants.append(str(tenant_id))

    me: dict[str, Any] = consultant.client.get("/api/v1/auth/me").json()
    assert {m["tenant_id"]: m["role"] for m in me["memberships"]} == dict.fromkeys(tenants, "admin")
    for tenant_id in tenants:
        base = f"/api/v1/tenants/{tenant_id}"
        for path in ("/summary", "/bots", "/channels", "/team/members"):
            response = consultant.client.get(base + path)
            assert response.status_code == 200, (path, response.text)
        created = consultant.client.post(
            base + "/bots", json={"name": "Bot"}, headers=csrf_headers(consultant.client)
        )
        assert created.status_code == 201, created.text
