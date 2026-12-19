"""Approval rules shared by every acting tool (docs/PLAN-MCP-WRITE-OAUTH.md)."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContext
from app.db.models import Bot, McpAction, Membership, Tenant, User
from app.mcp_access import approvals, preview
from app.mcp_access.actions import ACTIONS
from tests.conftest import build_test_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import Person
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


def _queue(app: FastAPI, token: str, tool: str, **args: str) -> dict[str, str]:
    failed, queued = _call(app, token, tool, **args)
    assert not failed, queued
    return dict(queued)


def _post(person: Person, tenant_id: UUID, queued: dict[str, str], what: str = "approve") -> Any:
    url = f"/api/v1/tenants/{tenant_id}/mcp-actions/{queued['approval_id']}/{what}"
    return person.client.post(url, headers=csrf_headers(person.client))


def test_a_target_changed_after_the_request_is_not_run(v2_app: FastAPI, db: Session) -> None:
    person, tenant_id, token = _connect(v2_app, db)
    bot_id = _bot(db, tenant_id, "Reviewed")
    queued = _queue(
        v2_app, token, "archive_bot", organization_id=str(tenant_id), bot_id=str(bot_id)
    )
    listed = person.client.get(f"/api/v1/tenants/{tenant_id}/mcp-actions").json()
    assert listed[0]["preview"]["Bot"]["name"] == "Reviewed"
    bot = db.get_one(Bot, bot_id)
    bot.name = "Swapped"
    db.commit()
    response = _post(person, tenant_id, queued)
    assert response.status_code == 409 and response.json()["error"]["code"] == "TARGET_CHANGED"
    db.refresh(bot)
    assert bot.status != "archived"


def test_a_viewer_cannot_ask_for_what_they_could_not_do(v2_app: FastAPI, db: Session) -> None:
    person, tenant_id, token = _connect(v2_app, db)
    membership = db.get_one(Membership, (tenant_id, person.user_id))
    membership.role, membership.org_role = "viewer", "viewer"
    db.commit()
    failed, code = _call(
        v2_app,
        token,
        "invite_member",
        organization_id=str(tenant_id),
        email="outsider@example.com",
        role="owner",
    )
    assert failed and code["error"]["code"] == "FORBIDDEN"


def test_read_tools_obey_the_owners_areas(v2_app: FastAPI, db: Session) -> None:
    _, tenant_id, token = _connect(v2_app, db)
    bot_id = _bot(db, tenant_id, "Desk")
    db.get_one(Tenant, tenant_id).mcp_blocked_areas = ["bots"]
    db.commit()
    failed, code = _call(
        v2_app, token, "get_bot", organization_id=str(tenant_id), bot_id=str(bot_id)
    )
    assert failed and code["error"]["code"] == "AREA_BLOCKED"


def test_a_decision_already_made_wins_over_a_loaded_row(v2_app: FastAPI, db: Session) -> None:
    person, tenant_id, token = _connect(v2_app, db)
    bot_id = _bot(db, tenant_id, "Desk")
    queued = _queue(
        v2_app, token, "archive_bot", organization_id=str(tenant_id), bot_id=str(bot_id)
    )
    action_id = UUID(queued["approval_id"])
    stale = db.get_one(McpAction, action_id)  # loaded while still pending
    assert stale.status == "pending"
    assert _post(person, tenant_id, queued, "reject").status_code == 200
    context = cast(
        TenantContext, SimpleNamespace(tenant_id=tenant_id, user=db.get_one(User, person.user_id))
    )
    with pytest.raises(ApiError) as refused:
        approvals._claim(db, context, action_id, "running")
    assert refused.value.code == "ALREADY_DECIDED"


def test_every_approval_tool_says_what_the_approver_sees() -> None:
    needing = {name for name, action in ACTIONS.items() if action.approval}
    assert needing == set(preview.LOOKS) | preview.NOTHING_TO_READ
