"""``/mcp`` read tools: flag, token, level, organization, role, audit and rate limit."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AuditEvent, Bot, Membership
from app.mcp_access import server
from app.mcp_access.actions import ACTIONS
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import Person, join, make_person, make_tenant

ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def mcp_app(app: FastAPI) -> FastAPI:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True, mcp_enabled=True, meta_native_enabled=True
    )
    return app


def _bot(db: Session, tenant_id: UUID, name: str = "Front desk") -> UUID:
    bot = Bot(id=uuid4(), tenant_id=tenant_id, name=name)
    db.add(bot)
    db.commit()
    return bot.id


def _person(app: FastAPI, db: Session, role: str = "admin") -> tuple[Person, UUID]:
    person = make_person(app, f"mcpsrv-{role}", db=db)
    tenant_id = make_tenant(db, "Clinic")
    join(db, tenant_id, person.user_id, role)
    return person, tenant_id


def _token(person: Person, tenant_ids: list[UUID], level: str = "read") -> str:
    response = person.client.post(
        "/api/v1/account/tokens",
        json={
            "name": "t",
            "access_level": level,
            "tenant_ids": [str(t) for t in tenant_ids],
            "areas": ["bots", "channels", "campaigns", "team"],
        },
        headers=csrf_headers(person.client),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["token"])


def _rpc(app: FastAPI, raw: str | None, method: str, params: Any = None, **headers: str) -> Any:
    if raw:
        headers["Authorization"] = f"Bearer {raw}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return TestClient(app).post("/mcp", json=body, headers={**ACCEPT, **headers})


def _call(app: FastAPI, raw: str, tool: str, **args: Any) -> tuple[bool, Any]:
    response = _rpc(app, raw, "tools/call", {"name": tool, "arguments": args})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    return result.get("isError", False), json.loads(result["content"][0]["text"])


def _tools(app: FastAPI, raw: str) -> list[str]:
    response = _rpc(app, raw, "tools/list")
    assert response.status_code == 200, response.text
    return [t["name"] for t in response.json()["result"]["tools"]]


def test_flag_off_token_and_origin(app: FastAPI, mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id = _person(mcp_app, db)
    raw = _token(person, [tenant_id])
    hello = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    started = _rpc(mcp_app, raw, "initialize", hello)
    assert started.status_code == 200, started.text
    assert started.json()["result"]["serverInfo"]["name"] == "business-mind"
    for bad in (None, "bm_unknown"):
        refused = _rpc(mcp_app, bad, "tools/list")
        assert refused.status_code == 401 and refused.headers["www-authenticate"] == "Bearer"
    bearer = {**ACCEPT, "Authorization": f"Bearer {raw}"}
    for method in ("GET", "DELETE"):
        assert TestClient(mcp_app).request(method, "/mcp", headers=bearer).status_code == 405
    # A signed-in browser session is not a token.
    assert person.client.post("/mcp", json={}, headers=ACCEPT).status_code == 401
    assert _rpc(mcp_app, raw, "tools/list", Origin="https://evil.example").status_code == 403
    app.dependency_overrides[get_settings] = lambda: build_test_settings(mcp_enabled=False)
    off = _rpc(app, raw, "tools/list")
    assert off.status_code == 404 and off.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("level", ["read", "owner", "write"])
def test_levels(mcp_app: FastAPI, db: Session, level: str) -> None:
    person, tenant_id = _person(mcp_app, db)
    bot_id = _bot(db, tenant_id)
    raw = _token(person, [tenant_id], level)
    directory = ["list_organizations", "list_bots"]
    offered = _tools(mcp_app, raw)
    reading = directory if level == "write" else list(server.TOOLS)
    assert offered[: len(reading)] == reading
    changing = {name for name in offered if name in ACTIONS and not ACTIONS[name].reads}
    assert bool(changing) == (level != "read")
    failed, orgs = _call(mcp_app, raw, "list_organizations")
    assert not failed and orgs["organizations"] == [
        {"organization_id": str(tenant_id), "name": "Clinic", "my_role": "admin"}
    ]
    failed, bots = _call(mcp_app, raw, "list_bots", organization_id=str(tenant_id))
    assert bots["bots"] == [{"bot_id": str(bot_id), "name": "Front desk", "status": "draft"}]
    ids = {"organization_id": str(tenant_id), "bot_id": str(bot_id)}
    for tool in server.TOOLS:
        if tool in directory:
            continue
        needed = {k: ids[k] for k in server.TOOLS[tool][2]}
        failed, data = _call(mcp_app, raw, tool, **needed)
        if level == "write":
            assert failed and data["error"]["code"] == "FORBIDDEN", tool
        else:
            assert not failed, (tool, data)
            assert "widget_locator" not in json.dumps(data)


def test_only_the_tokens_organizations(mcp_app: FastAPI, db: Session) -> None:
    person, first = _person(mcp_app, db)
    second = make_tenant(db, "Second")
    join(db, second, person.user_id, "admin")
    other_bot = _bot(db, second, "Other bot")
    raw = _token(person, [first])
    for tenant_id in (second, uuid4()):
        failed, data = _call(mcp_app, raw, "list_bots", organization_id=str(tenant_id))
        assert failed and data["error"]["code"] == "NOT_FOUND"
    # Another organization's bot under an allowed one is not found either.
    failed, data = _call(mcp_app, raw, "get_bot", organization_id=str(first), bot_id=str(other_bot))
    assert failed and data["error"]["code"] == "NOT_FOUND"
    failed, data = _call(mcp_app, raw, "get_bot", organization_id=str(first), bot_id="../../x")
    assert failed and data["error"]["code"] == "VALIDATION_ERROR"
    db.expire_all()
    rows = db.scalars(select(AuditEvent).where(AuditEvent.action == "mcp.tool_call")).all()
    assert second not in {row.tenant_id for row in rows}
    assert {row.metadata_json["result"] for row in rows} == {"NOT_FOUND", "VALIDATION_ERROR"}


def test_role_and_membership_are_checked_on_every_call(mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id = _person(mcp_app, db)
    raw = _token(person, [tenant_id])
    assert not _call(mcp_app, raw, "list_bots", organization_id=str(tenant_id))[0]
    db.execute(
        update(Membership)
        .where(Membership.user_id == person.user_id)
        .values(role="viewer", org_role="viewer")
    )
    db.commit()
    _, orgs = _call(mcp_app, raw, "list_organizations")
    assert orgs["organizations"][0]["my_role"] == "viewer"
    db.execute(
        update(Membership).where(Membership.user_id == person.user_id).values(status="revoked")
    )
    db.commit()
    failed, data = _call(mcp_app, raw, "list_bots", organization_id=str(tenant_id))
    assert failed and data["error"]["code"] == "NOT_FOUND"


def test_the_apis_own_role_rules_apply(app: FastAPI, db: Session) -> None:
    """With the older role table, knowledge sources are staff only: the tool says so too."""
    app.dependency_overrides[get_settings] = lambda: build_test_settings(mcp_enabled=True)
    person, tenant_id = _person(app, db, "owner")
    bot_id = _bot(db, tenant_id)
    raw = _token(person, [tenant_id], "owner")
    ids = {"organization_id": str(tenant_id), "bot_id": str(bot_id)}
    failed, data = _call(app, raw, "list_knowledge", **ids)
    assert failed and data["error"]["code"] == "FORBIDDEN"
    failed, data = _call(app, raw, "list_automations", organization_id=str(tenant_id))
    assert failed and data["error"]["code"] == "NOT_AVAILABLE"  # native Meta is off


def test_rate_limit_per_token(
    mcp_app: FastAPI, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "RATE_LIMIT_PER_MINUTE", 2)
    person, tenant_id = _person(mcp_app, db)
    raw = _token(person, [tenant_id])
    codes = [_rpc(mcp_app, raw, "tools/list").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_allowlist_holds_only_existing_get_routes(mcp_app: FastAPI) -> None:
    paths = mcp_app.openapi()["paths"]
    assert all("get" in paths[route] for route in server.ALLOWED_ROUTES)
    assert "/mcp" not in paths


def test_a_crashing_tool_is_audited_and_says_nothing(
    mcp_app: FastAPI, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(call: Any) -> Any:
        raise RuntimeError("internal detail")

    monkeypatch.setitem(server.TOOLS, "list_organizations", (boom, "d", (), ()))
    person, tenant_id = _person(mcp_app, db)
    failed, data = _call(mcp_app, _token(person, [tenant_id]), "list_organizations")
    assert failed and data["error"] == {"code": "INTERNAL_ERROR", "message": "The request failed."}
    row = db.scalars(select(AuditEvent).where(AuditEvent.action == "mcp.tool_call")).one()
    assert row.metadata_json["result"] == "INTERNAL_ERROR"


def test_missing_mfa_is_checked_on_use(app: FastAPI, mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id = _person(mcp_app, db)
    raw = _token(person, [tenant_id])
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True, mcp_enabled=True, mfa_enforce_admins=True
    )
    assert not _call(app, raw, "list_bots", organization_id=str(tenant_id))[0]  # in grace
    db.execute(
        update(Membership)
        .where(Membership.user_id == person.user_id)
        .values(created_at=datetime.now(UTC) - timedelta(days=60))
    )
    db.commit()
    failed, data = _call(app, raw, "list_bots", organization_id=str(tenant_id))
    assert failed and data["error"]["code"] == "NOT_FOUND"
