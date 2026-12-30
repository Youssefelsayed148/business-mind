"""D4a/D8: the assistant's automation tools use the native automations (Facebook and Instagram
listed and turned on or off natively). D8: there is no Many path any more; with
META_NATIVE_ENABLED off the assistant offers no automations."""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AuditEvent, Bot, ChannelConnection, MetaChannelAccount
from app.meta.automations.models import AutomationLog, CommentCampaign, CommentCampaignKeyword
from app.meta.credentials import store_credential
from tests.test_assistant import ask, model, org, post, settings

KEY = Fernet.generate_key().decode("ascii")


def native(**o: Any) -> Any:
    return settings(meta_native_enabled=True, meta_token_encryption_keys=SecretStr(KEY), **o)


@pytest.fixture
def ready_native(v2_app: FastAPI, db: Session) -> FastAPI:
    v2_app.dependency_overrides[get_settings] = lambda: native()
    return v2_app


def comment_automation(db: Session, tenant_id: UUID, *, status: str = "active") -> CommentCampaign:
    bot = db.scalar(select(Bot).where(Bot.tenant_id == tenant_id))
    assert bot is not None
    connection = ChannelConnection(
        tenant_id=tenant_id,
        bot_id=bot.id,
        channel="messenger",
        display_name="Acme Page",
        mode="native",
        status="active",
        ai_enabled=True,
        health_status="healthy",
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=tenant_id,
        connection_id=connection.id,
        platform="facebook",
        external_id=str(uuid4().int)[:15],
        display_name="Acme Page",
        status="connected",
        settings={},
    )
    db.add(account)
    store_credential(
        db,
        tenant_id=tenant_id,
        connection_id=connection.id,
        kind="page_token",
        token="fb-page-token-0123456789abcdef",
        key_value=SecretStr(KEY),
    )
    db.flush()
    now = datetime.now(UTC)
    row = CommentCampaign(
        tenant_id=tenant_id,
        account_id=account.id,
        platform="facebook",
        name="Price DM",
        status=status,
        target_scope="any_post",
        match_type="contains",
        message_template="Hi {{username}}",
        cooldown_hours=168,
        delivery_mode="instant",
        comment_reply_enabled=False,
        total_triggers=4,
        successful_sends=3,
        failed_sends=1,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    db.add(
        CommentCampaignKeyword(tenant_id=tenant_id, campaign_id=row.id, normalized_keyword="price")
    )
    db.commit()
    return row


def test_native_list_and_toggle(ready_native: FastAPI, db: Session, monkeypatch) -> None:
    o = org(ready_native, db)
    row = comment_automation(db, o.tenant_id)
    p = o.people["admin"]
    status = p.client.get(f"/api/v1/assistant/{o.tenant_id}/status").json()
    assert status["automations"] is True
    fake = model(
        monkeypatch,
        {"tool": "list_automations", "args": {}},
        {"answer": "Price DM is on.", "propose": {"action": "turn_off", "automation_ref": "A1"}},
    )
    response = ask(p, o.tenant_id)
    assert response.status_code == 200, response.text
    prop = response.json()["proposal"]
    assert prop["platform"] == "facebook" and prop["name"] == "Price DM"
    seen = json.dumps(fake.seen[-1])
    assert "Price DM" in seen

    confirmed = post(p, o.tenant_id, "confirm", {"token": prop["token"]})
    assert confirmed.status_code == 200, confirmed.text
    db.refresh(row)
    assert row.status == "paused"
    log = db.scalar(select(AutomationLog).where(AutomationLog.campaign_id == row.id))
    assert log is not None and log.action == "campaign_paused"
    assert log.details == {"via": "assistant"}
    assert db.query(AuditEvent).filter(AuditEvent.action == "meta_automation.paused").count() == 1


def test_native_without_many_workspace(v2_app: FastAPI, db: Session, monkeypatch) -> None:
    v2_app.dependency_overrides[get_settings] = lambda: native()
    o = org(v2_app, db)
    db.execute(
        text("UPDATE tenants SET many_workspace_id = NULL WHERE id = :t"), {"t": o.tenant_id}
    )
    db.commit()
    comment_automation(db, o.tenant_id, status="paused")
    p = o.people["admin"]
    assert p.client.get(f"/api/v1/assistant/{o.tenant_id}/status").json()["automations"] is True
    fake = model(monkeypatch, {"tool": "list_automations", "args": {}}, {"answer": "ok"})
    assert ask(p, o.tenant_id).status_code == 200
    assert "Price DM" in json.dumps(fake.seen[-1])


def test_flag_off_offers_no_automations(v2_app: FastAPI, db: Session, monkeypatch) -> None:
    v2_app.dependency_overrides[get_settings] = lambda: settings(meta_native_enabled=False)
    o = org(v2_app, db)
    comment_automation(db, o.tenant_id)
    p = o.people["admin"]
    assert p.client.get(f"/api/v1/assistant/{o.tenant_id}/status").json()["automations"] is False
