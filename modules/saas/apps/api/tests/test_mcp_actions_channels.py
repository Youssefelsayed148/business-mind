"""Acting MCP tools for channels, automations, campaigns and templates. No Meta calls."""

from typing import Any
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import MetaChannelAccount
from app.mcp_access.actions.channels import ACTIONS
from app.meta.automations.models import CommentCampaign
from tests.helpers import csrf_headers
from tests.test_mcp_server import _call
from tests.test_meta_facebook_messaging import native_page
from tests.test_meta_whatsapp_messaging import meta_settings

# Everything that changes what customers see, deletes, disconnects, sends or submits.
NEEDS_APPROVAL = {
    "update_whatsapp_channel_ai_settings",
    "update_facebook_channel_ai_settings",
    "update_instagram_channel_ai_settings",
    "disconnect_whatsapp_account",
    "disconnect_facebook_page",
    "disconnect_instagram_account",
    "update_automation",
    "activate_automation",
    "delete_automation",
    "update_campaign_draft",
    "start_campaign",
    "resume_campaign",
    "cancel_campaign",
    "submit_whatsapp_template",
    "test_send_whatsapp_template",
    "delete_whatsapp_template",
}


def _setup(app: FastAPI, db: Session, prefix: str, page_id: str) -> tuple[Any, Any, str]:
    users, _connection, account = native_page(
        app, db, prefix=prefix, page_id=page_id, settings=meta_settings(mcp_enabled=True)
    )
    response = users.call(
        "admin",
        "POST",
        "/api/v1/account/tokens",
        json={
            "name": "t",
            "access_level": "owner",
            "tenant_ids": [str(users.tenant_id)],
            "areas": ["channels", "campaigns"],
        },
    )
    assert response.status_code == 201, response.text
    return users, account, str(response.json()["token"])


def _draft(app: FastAPI, raw: str, tenant_id: UUID, account: MetaChannelAccount) -> str:
    failed, data = _call(
        app,
        raw,
        "create_automation",
        organization_id=str(tenant_id),
        account_id=str(account.id),
        name="Price DM",
        message_template="Hi {{username}}",
        keywords=["price"],
    )
    assert not failed, data
    assert data["status"] == "draft"
    return str(data["id"])


def _status(db: Session, automation_id: str) -> str | None:
    db.expire_all()
    row = db.get(CommentCampaign, UUID(automation_id))
    return None if row is None else row.status


def test_draft_is_direct_and_activation_waits_for_a_person(app: FastAPI, db: Session) -> None:
    users, account, raw = _setup(app, db, "mcpch-a", "111000111")
    tenant_id = users.tenant_id
    automation_id = _draft(app, raw, tenant_id, account)
    ids = {"organization_id": str(tenant_id), "automation_id": automation_id}
    # A field that would make it live is not accepted.
    failed, data = _call(
        app,
        raw,
        "create_automation",
        organization_id=str(tenant_id),
        account_id=str(account.id),
        name="x",
        status="active",
    )
    assert failed and data["error"]["code"] == "VALIDATION_ERROR"
    for tool in ("activate_automation", "delete_automation"):
        failed, data = _call(app, raw, tool, **ids)
        assert not failed and data["status"] == "waiting_for_approval", data
        assert _status(db, automation_id) == "draft"
    failed, activate = _call(app, raw, "activate_automation", **ids)
    # The approval routes declare no legacy minimum role: they need identity v2.
    app.dependency_overrides[get_settings] = lambda: meta_settings(
        mcp_enabled=True, identity_v2_enabled=True
    )
    admin = users.as_user("admin")
    approved = admin.post(
        f"/api/v1/tenants/{tenant_id}/mcp-actions/{activate['approval_id']}/approve",
        headers=csrf_headers(admin),
    )
    assert approved.status_code == 200 and approved.json()["status"] == "done", approved.text
    assert _status(db, automation_id) == "active"


def test_another_organization_is_out_of_reach(app: FastAPI, db: Session) -> None:
    a, account_a, raw_a = _setup(app, db, "mcpch-ta", "111000111")
    b, account_b, raw_b = _setup(app, db, "mcpch-tb", "222000222")
    theirs = _draft(app, raw_b, b.tenant_id, account_b)
    for organization in (b.tenant_id, a.tenant_id):
        failed, data = _call(
            app,
            raw_a,
            "get_automation",
            organization_id=str(organization),
            automation_id=theirs,
        )
        assert failed and data["error"]["code"] == "NOT_FOUND", data
    failed, data = _call(
        app,
        raw_a,
        "pause_automation",
        organization_id=str(a.tenant_id),
        automation_id=theirs,
    )
    assert failed and data["error"]["code"] == "NOT_FOUND"
    failed, data = _call(
        app,
        raw_a,
        "create_automation",
        organization_id=str(a.tenant_id),
        account_id=str(account_b.id),
        name="x",
    )
    assert failed and data["error"]["code"] == "NOT_FOUND"
    assert _status(db, theirs) == "draft"
    assert account_a.id != account_b.id


def test_every_action_matches_the_api(app: FastAPI) -> None:
    spec = app.openapi()

    def fields(schema: dict[str, Any]) -> set[str]:
        if "$ref" in schema:
            return fields(spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]])
        found = set(schema.get("properties", {}))
        for option in schema.get("anyOf", []):
            found |= fields(option)
        return found

    for action in ACTIONS:
        operation = spec["paths"].get(action.route, {}).get(action.method.lower())
        assert operation is not None, action.name
        query = {p["name"] for p in operation.get("parameters", []) if p["in"] == "query"}
        assert set(action.query) <= query, action.name
        content = operation.get("requestBody", {}).get("content", {})
        accepted = fields(content.get("application/json", {}).get("schema", {}))
        assert set(action.body) <= accepted, action.name
        assert set(action.required) <= set(action.body) | set(action.query), action.name
        assert not {"status", "enabled", "scheduled_at"} & set(action.body), action.name
    assert {a.name for a in ACTIONS if a.approval} == NEEDS_APPROVAL
