"""Inbox and contact acting tools: area switch, approvals, tenants and routes."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Bot, Contact, Conversation, FollowUp, McpAction, Message
from app.mcp_access.actions.inbox import ACTIONS
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import Person, join, make_person, make_tenant
from tests.test_mcp_server import _call


@pytest.fixture
def mcp_app(app: FastAPI) -> FastAPI:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True, mcp_enabled=True, meta_native_enabled=True
    )
    return app


def _organization(app: FastAPI, db: Session) -> tuple[Person, UUID, str]:
    """An Owner with a connection that may read and change the inbox."""
    person = make_person(app, "mcpinbox", db=db)
    tenant_id = make_tenant(db, "Clinic")
    join(db, tenant_id, person.user_id, "owner")
    response = person.client.post(
        "/api/v1/account/tokens",
        json={
            "name": "t",
            "access_level": "owner",
            "tenant_ids": [str(tenant_id)],
            "areas": ["inbox"],
        },
        headers=csrf_headers(person.client),
    )
    assert response.status_code == 201, response.text
    return person, tenant_id, str(response.json()["token"])


def _unblock(person: Person, tenant_id: UUID) -> None:
    response = person.client.put(
        f"/api/v1/tenants/{tenant_id}/mcp-access",
        json={"blocked": False, "blocked_areas": []},
        headers=csrf_headers(person.client),
    )
    assert response.status_code == 200, response.text


def _data(db: Session, tenant_id: UUID) -> tuple[UUID, UUID]:
    """A website conversation and its contact."""
    bot = Bot(id=uuid4(), tenant_id=tenant_id, name="Front desk")
    contact = Contact(id=uuid4(), tenant_id=tenant_id, display_name="Mona", phone="+201000000000")
    db.add_all([bot, contact])
    db.flush()
    conversation = Conversation(
        id=uuid4(), tenant_id=tenant_id, bot_id=bot.id, contact_id=contact.id
    )
    db.add(conversation)
    db.commit()
    return conversation.id, contact.id


def test_area_is_blocked_until_the_owner_turns_it_on(mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id, raw = _organization(mcp_app, db)
    conversation_id, contact_id = _data(db, tenant_id)
    org = str(tenant_id)
    failed, data = _call(mcp_app, raw, "list_conversations", organization_id=org)
    assert failed and data["error"]["code"] == "AREA_BLOCKED"
    _unblock(person, tenant_id)
    failed, data = _call(mcp_app, raw, "list_conversations", organization_id=org, limit=5)
    assert not failed, data
    assert [c["id"] for c in data["conversations"]] == [str(conversation_id)]
    failed, data = _call(
        mcp_app, raw, "get_contact", organization_id=org, contact_id=str(contact_id)
    )
    assert not failed and data["contact"]["display_name"] == "Mona"
    failed, data = _call(
        mcp_app,
        raw,
        "add_conversation_note",
        organization_id=org,
        conversation_id=str(conversation_id),
        text="Asked about prices",
    )
    assert not failed, data
    note = db.scalars(select(Message).where(Message.tenant_id == tenant_id)).one()
    assert note.sender_type == "system"


def test_sending_deleting_and_takeover_wait_for_a_person(mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id, raw = _organization(mcp_app, db)
    conversation_id, contact_id = _data(db, tenant_id)
    _unblock(person, tenant_id)
    conversation = {"conversation_id": str(conversation_id)}
    calls: list[tuple[str, dict[str, Any]]] = [
        ("take_over_conversation", conversation),
        ("send_reply", {**conversation, "text": "Hello"}),
        ("create_follow_up", {**conversation, "text": "Hi", "send_at": "2099-01-01T09:00:00Z"}),
        ("delete_contact", {"contact_id": str(contact_id), "erase_messages": True}),
    ]
    approvals = {}
    for tool, args in calls:
        failed, data = _call(mcp_app, raw, tool, organization_id=str(tenant_id), **args)
        assert not failed and data["status"] == "waiting_for_approval", (tool, data)
        approvals[tool] = data["approval_id"]
    db.expire_all()
    assert db.get(Conversation, conversation_id).mode == "ai"  # type: ignore[union-attr]
    assert db.get(Contact, contact_id) is not None
    assert db.scalar(select(func.count()).select_from(Message)) == 0
    assert db.scalar(select(func.count()).select_from(FollowUp)) == 0
    assert db.scalar(select(func.count()).select_from(McpAction)) == len(calls)
    # The stored arguments build a request the real route accepts once a person approves.
    response = person.client.post(
        f"/api/v1/tenants/{tenant_id}/mcp-actions/{approvals['delete_contact']}/approve",
        headers=csrf_headers(person.client),
    )
    assert response.json() == {"status": "done", "result_code": None, "result": None}, response.text
    db.expire_all()
    assert db.get(Contact, contact_id) is None


def test_another_organization_is_not_reachable(mcp_app: FastAPI, db: Session) -> None:
    person, tenant_id, raw = _organization(mcp_app, db)
    _unblock(person, tenant_id)
    other = make_tenant(db, "Other")
    conversation_id, contact_id = _data(db, other)
    for organization_id in (str(other), str(tenant_id)):
        for tool, args in (
            ("read_conversation", {"conversation_id": str(conversation_id)}),
            ("get_contact", {"contact_id": str(contact_id)}),
            ("add_conversation_note", {"conversation_id": str(conversation_id), "text": "x"}),
        ):
            failed, data = _call(mcp_app, raw, tool, organization_id=organization_id, **args)
            assert failed and data["error"]["code"] == "NOT_FOUND", (tool, data)
    assert db.scalar(select(func.count()).select_from(Message)) == 0


def test_every_action_matches_a_real_route(app: FastAPI) -> None:
    schema = app.openapi()
    for action in ACTIONS:
        operation = schema["paths"][action.route][action.method.lower()]
        query = {p["name"] for p in operation.get("parameters", []) if p["in"] == "query"}
        assert set(action.query) <= query, action.name
        body: dict[str, Any] = {}
        if "requestBody" in operation:
            body = operation["requestBody"]["content"]["application/json"]["schema"]
            body = schema["components"]["schemas"][body["$ref"].rsplit("/", 1)[1]]
        assert set(action.body) <= set(body.get("properties", {})), action.name
        assert set(body.get("required", [])) <= set(action.required), action.name
        assert set(action.required) <= set(action.body) | set(action.query), action.name
        assert action.reads or action.approval or action.name == "add_conversation_note"
