"""Acting tools for bots, knowledge and team."""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Bot, Source
from app.mcp_access.actions import bots
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import Person, join, make_person, make_tenant
from tests.test_mcp_server import _bot, _call


@pytest.fixture
def acting_app(app: FastAPI, tmp_path: Path) -> FastAPI:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True,
        client_owned_bots_enabled=True,
        mcp_enabled=True,
        storage_root=str(tmp_path),
    )
    return app


def _connect(app: FastAPI, db: Session) -> tuple[Person, UUID, str]:
    person = make_person(app, "mcpact", db=db)
    tenant_id = make_tenant(db, "Clinic")
    join(db, tenant_id, person.user_id, "owner")
    response = person.client.post(
        "/api/v1/account/tokens",
        json={
            "name": "t",
            "access_level": "owner",
            "tenant_ids": [str(tenant_id)],
            "areas": ["bots", "team"],
        },
        headers=csrf_headers(person.client),
    )
    assert response.status_code == 201, response.text
    return person, tenant_id, str(response.json()["token"])


def _approve(person: Person, tenant_id: UUID, queued: Any) -> Any:
    assert queued["status"] == "waiting_for_approval", queued
    response = person.client.post(
        f"/api/v1/tenants/{tenant_id}/mcp-actions/{queued['approval_id']}/approve",
        headers=csrf_headers(person.client),
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_direct_tools_work_and_approval_tools_wait(acting_app: FastAPI, db: Session) -> None:
    person, tenant_id, raw = _connect(acting_app, db)
    org = str(tenant_id)
    failed, bot = _call(acting_app, raw, "create_bot", organization_id=org, name="Desk")
    assert not failed and bot["status"] == "draft", bot
    ids = {"organization_id": org, "bot_id": bot["id"]}
    failed, data = _call(acting_app, raw, "update_bot", **ids, status="active")
    assert failed and data["error"]["code"] == "VALIDATION_ERROR"

    failed, added = _call(
        acting_app, raw, "add_knowledge", **ids, filename="hours.txt", content="Open 9 to 5."
    )
    assert not failed, added
    source_id = added["result"][0]["id"]

    failed, queued = _call(acting_app, raw, "update_bot", **ids, name="Reception")
    assert not failed
    assert db.get_one(Bot, UUID(bot["id"])).name == "Desk"
    assert _approve(person, tenant_id, queued)["status"] == "done"

    failed, queued = _call(
        acting_app,
        raw,
        "replace_knowledge",
        **ids,
        source_id=source_id,
        filename="hours.txt",
        content="Open 10 to 6.",
    )
    assert not failed
    assert _approve(person, tenant_id, queued)["status"] == "done"

    failed, queued = _call(acting_app, raw, "delete_knowledge", **ids, source_id=source_id)
    assert not failed
    assert db.scalar(select(Source.status).where(Source.id == UUID(source_id))) == "stored"
    assert _approve(person, tenant_id, queued)["status"] == "done"

    db.expire_all()
    assert db.get_one(Bot, UUID(bot["id"])).name == "Reception"
    assert db.get_one(Source, UUID(source_id)).status == "removed"


def test_team_changes_wait_for_a_person(acting_app: FastAPI, db: Session) -> None:
    person, tenant_id, raw = _connect(acting_app, db)
    other = make_person(acting_app, "mcpact-agent", db=db)
    join(db, tenant_id, other.user_id, "agent")
    ids = {"organization_id": str(tenant_id), "user_id": str(other.user_id)}
    failed, queued = _call(acting_app, raw, "change_role", **ids, role="manager")
    assert not failed
    before = _call(acting_app, raw, "list_members", organization_id=str(tenant_id))[1]
    assert {"agent", "owner"} == {m["role"] for m in before["result"]}
    assert _approve(person, tenant_id, queued)["status"] == "done"
    after = _call(acting_app, raw, "list_members", organization_id=str(tenant_id))[1]
    assert {"manager", "owner"} == {m["role"] for m in after["result"]}


def test_another_organization_is_out_of_reach(acting_app: FastAPI, db: Session) -> None:
    _person, tenant_id, raw = _connect(acting_app, db)
    other = make_tenant(db, "Other")
    other_bot = str(_bot(db, other, "Theirs"))
    failed, data = _call(acting_app, raw, "create_bot", organization_id=str(other), name="x")
    assert failed and data["error"]["code"] == "NOT_FOUND"
    failed, data = _call(
        acting_app,
        raw,
        "add_knowledge",
        organization_id=str(tenant_id),
        bot_id=other_bot,
        filename="a.txt",
        content="x",
    )
    assert failed and data["error"]["code"] == "NOT_FOUND"
    assert db.scalars(select(Source).where(Source.tenant_id == other)).all() == []


def test_every_action_matches_a_real_route(acting_app: FastAPI) -> None:
    spec = acting_app.openapi()

    def resolve(schema: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in schema:
            found: dict[str, Any] = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
            return found
        return schema

    for action in bots.ACTIONS:
        operation = spec["paths"].get(action.route, {}).get(action.method.lower())
        assert operation is not None, action.name
        content = operation.get("requestBody", {}).get("content", {})
        accepted: set[str] = set()
        for media in content.values():
            accepted |= set(resolve(media["schema"]).get("properties", {}))
        declared = set(action.body) | set(action.fixed)
        if action.upload_field:
            declared.add(action.upload_field)
        assert declared <= accepted, action.name
