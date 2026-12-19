"""Approval rules shared by every acting tool (docs/PLAN-MCP-WRITE-OAUTH.md)."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Bot, Membership
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.test_mcp_actions_bots import _approve, _connect
from tests.test_mcp_server import _bot, _call


@pytest.fixture
def legacy_app(app: FastAPI, tmp_path: Path) -> FastAPI:
    """Identity v2 off: the older role check reads the route's declared minimum."""
    settings = build_test_settings(
        identity_v2_enabled=False,
        client_owned_bots_enabled=True,
        mcp_enabled=True,
        upload_dir=str(tmp_path),
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.state.settings = settings
    return app


@pytest.fixture
def v2_app(app: FastAPI, tmp_path: Path) -> FastAPI:
    settings = build_test_settings(
        identity_v2_enabled=True,
        client_owned_bots_enabled=True,
        mcp_enabled=True,
        upload_dir=str(tmp_path),
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.state.settings = settings
    return app


def test_approving_works_with_identity_v2_off(legacy_app: FastAPI, db: Session) -> None:
    person, tenant_id, token = _connect(legacy_app, db)
    bot_id = _bot(db, tenant_id, "Old name")
    _, queued = _call(
        legacy_app, token, "archive_bot", organization_id=str(tenant_id), bot_id=str(bot_id)
    )
    assert _approve(person, tenant_id, queued)["status"] == "done"


def test_a_request_from_someone_who_left_cannot_run(v2_app: FastAPI, db: Session) -> None:
    person, tenant_id, token = _connect(v2_app, db)
    bot_id = _bot(db, tenant_id, "Stays")
    _, queued = _call(
        v2_app, token, "archive_bot", organization_id=str(tenant_id), bot_id=str(bot_id)
    )
    membership = db.scalars(
        select(Membership).where(
            Membership.tenant_id == tenant_id, Membership.user_id == person.user_id
        )
    ).one()
    membership.status = "revoked"
    db.commit()
    # The requester is also the only approver here, so the organization is now hidden.
    url = f"/api/v1/tenants/{tenant_id}/mcp-actions/{queued['approval_id']}/approve"
    assert person.client.post(url, headers=csrf_headers(person.client)).status_code == 404
    bot = db.get_one(Bot, bot_id)
    db.refresh(bot)
    assert bot.status != "archived"
