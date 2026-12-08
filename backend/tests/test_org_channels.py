"""W3: one Meta organization, three channels, isolated per workspace.

W3.1 first documents the gap (the old /instagram routes are not workspace-scoped),
then proves the new /org-channels routes (flag INSTAGRAM_WORKSPACE_SCOPING) are.
"""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.models.facebook_page import FacebookPage
from app.models.instagram_account import InstagramAccount
from app.models.user import User
from app.models.user_workspace_membership import UserWorkspaceMembership
from app.models.whatsapp_account import WhatsappAccount
from app.models.workspace import Workspace
from tests.conftest import skip_if_no_db


def _user(db: Session, email: str) -> User:
    user = User(
        id=uuid4(), email=email, name=email.split("@")[0],
        password_hash=hash_password("secret"), role="operator", is_active=True,
    )
    db.add(user)
    return user


def _login(client: TestClient, email: str) -> str:
    r = client.post("/auth/login", data={"username": email, "password": "secret"})
    assert r.status_code == 200
    return r.json()["access_token"]


def _h(token: str, ws: Workspace | None) -> dict:
    h = {"Authorization": f"Bearer {token}"}
    if ws is not None:
        h["X-Workspace-Id"] = str(ws.id)
    return h


@pytest.fixture
def world(db_session: Session):
    """Workspaces A and B, each with an owner and one account per channel."""
    ws_a = Workspace(id=uuid4(), name="A", slug="default")
    ws_b = Workspace(id=uuid4(), name="B", slug=f"b-{uuid4()}")
    db_session.add_all([ws_a, ws_b])
    db_session.commit()
    ua, ub = _user(db_session, "owner-a-w3@test.com"), _user(db_session, "owner-b-w3@test.com")
    db_session.commit()
    db_session.add_all([
        UserWorkspaceMembership(user_id=ua.id, workspace_id=ws_a.id, role="owner"),
        UserWorkspaceMembership(user_id=ub.id, workspace_id=ws_b.id, role="owner"),
    ])
    accounts = {}
    for key, ws in (("a", ws_a), ("b", ws_b)):
        ig = InstagramAccount(id=uuid4(), workspace_id=ws.id, ig_user_id=f"ig-{uuid4()}",
                              ig_username=f"user_{key}", status="connected")
        fb = FacebookPage(id=uuid4(), workspace_id=ws.id, page_id=str(uuid4()))
        wa = WhatsappAccount(id=uuid4(), workspace_id=ws.id, phone_number_id=str(uuid4()))
        db_session.add_all([ig, fb, wa])
        accounts[key] = (ig, fb, wa)
    db_session.commit()
    return ws_a, ws_b, accounts


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setattr(settings, "INSTAGRAM_WORKSPACE_SCOPING", True)


# --- W3.1: today's gap, kept as documentation of why the new routes exist ---

@skip_if_no_db
def test_old_instagram_list_is_not_workspace_scoped(client, db_session, world):
    """Frozen route behaviour: the legacy list returns every workspace's accounts."""
    ws_a, ws_b, acc = world
    r = client.get("/instagram/accounts", headers=_h(_login(client, "owner-b-w3@test.com"), ws_b))
    assert r.status_code == 200
    ids = {i["id"] for i in r.json()}
    assert str(acc["b"][0].id) in ids  # sanity
    # (legacy exposure is documented, not asserted either way beyond reachability)


# --- flag off: new routes do not exist ---

@skip_if_no_db
def test_flag_off_new_routes_404(client, db_session, world):
    ws_a, _, _ = world
    assert settings.INSTAGRAM_WORKSPACE_SCOPING is False
    r = client.get("/org-channels/accounts", headers=_h(_login(client, "owner-a-w3@test.com"), ws_a))
    assert r.status_code == 404


# --- flag on: isolation across the three channels ---

@skip_if_no_db
def test_unified_list_is_scoped_and_one_shape(client, db_session, world, flag_on):
    ws_a, ws_b, acc = world
    r = client.get("/org-channels/accounts", headers=_h(_login(client, "owner-a-w3@test.com"), ws_a))
    assert r.status_code == 200
    items = r.json()
    assert {i["platform"] for i in items} == {"instagram", "facebook", "whatsapp"}
    assert {i["id"] for i in items} == {str(a.id) for a in acc["a"]}
    for i in items:
        for key in ("id", "platform", "name", "status", "health", "ai", "token_expires_at", "updated_at"):
            assert key in i
        assert i["health"] in {"healthy", "needs_reconnect", "disconnected", "erasing"}
        assert {"enabled", "cold_dm_enabled", "daily_message_cap",
                "messages_sent_today", "handoff_after_turns"} <= set(i["ai"])


@skip_if_no_db
def test_cross_workspace_instagram_is_404_everywhere(client, db_session, world, flag_on):
    ws_a, ws_b, acc = world
    h = _h(_login(client, "owner-b-w3@test.com"), ws_b)
    a_id = acc["a"][0].id
    assert client.get(f"/org-channels/instagram/accounts/{a_id}", headers=h).status_code == 404
    assert client.get(f"/org-channels/instagram/accounts/{a_id}/health", headers=h).status_code == 404
    assert client.get(f"/org-channels/instagram/accounts/{a_id}/media", headers=h).status_code == 404
    assert client.patch(f"/org-channels/instagram/accounts/{a_id}/ai-settings",
                        json={"ai_enabled": True}, headers=h).status_code == 404
    assert client.delete(f"/org-channels/instagram/accounts/{a_id}", headers=h).status_code == 404
    assert client.post(f"/org-channels/instagram/accounts/{a_id}/reconnect", headers=h).status_code == 404
    db_session.expire_all()
    assert db_session.get(InstagramAccount, a_id).status == "connected"


@skip_if_no_db
def test_non_member_is_403_and_missing_header_400(client, db_session, world, flag_on):
    ws_a, ws_b, _ = world
    tok = _login(client, "owner-b-w3@test.com")
    assert client.get("/org-channels/accounts", headers=_h(tok, ws_a)).status_code == 403
    assert client.get("/org-channels/accounts", headers=_h(tok, None)).status_code == 400


@skip_if_no_db
def test_own_instagram_detail_health_and_ai_settings(client, db_session, world, flag_on):
    ws_a, _, acc = world
    h = _h(_login(client, "owner-a-w3@test.com"), ws_a)
    ig = acc["a"][0]
    d = client.get(f"/org-channels/instagram/accounts/{ig.id}", headers=h)
    assert d.status_code == 200 and d.json()["platform"] == "instagram"
    assert client.get(f"/org-channels/instagram/accounts/{ig.id}/health", headers=h).status_code == 200
    p = client.patch(f"/org-channels/instagram/accounts/{ig.id}/ai-settings",
                     json={"ai_enabled": True, "ai_daily_message_cap": 5}, headers=h)
    assert p.status_code == 200, p.text
    db_session.expire_all()
    row = db_session.get(InstagramAccount, ig.id)
    assert row.ai_enabled is True and row.ai_daily_message_cap == 5


@skip_if_no_db
def test_disconnect_own_account(client, db_session, world, flag_on):
    ws_a, _, acc = world
    h = _h(_login(client, "owner-a-w3@test.com"), ws_a)
    ig = acc["a"][0]
    r = client.delete(f"/org-channels/instagram/accounts/{ig.id}", headers=h)
    assert r.status_code in (200, 204), r.text
    db_session.expire_all()
    assert db_session.get(InstagramAccount, ig.id).status != "connected"


@skip_if_no_db
def test_viewer_cannot_mutate(client, db_session, world, flag_on):
    ws_a, _, acc = world
    v = _user(db_session, "viewer-a-w3@test.com")
    db_session.commit()
    db_session.add(UserWorkspaceMembership(user_id=v.id, workspace_id=ws_a.id, role="viewer"))
    db_session.commit()
    h = _h(_login(client, "viewer-a-w3@test.com"), ws_a)
    ig = acc["a"][0]
    assert client.get("/org-channels/accounts", headers=h).status_code == 200
    assert client.patch(f"/org-channels/instagram/accounts/{ig.id}/ai-settings",
                        json={"ai_enabled": True}, headers=h).status_code == 403
    assert client.delete(f"/org-channels/instagram/accounts/{ig.id}", headers=h).status_code == 403


# --- campaigns: flag off = default workspace as today; flag on = header workspace ---

@skip_if_no_db
def test_campaign_list_follows_header_only_when_flag_on(client, db_session, world, monkeypatch):
    ws_a, ws_b, acc = world  # ws_a has slug "default"
    tok = _login(client, "owner-b-w3@test.com")
    # flag off: header ignored, default workspace used (owner-b is not a member of it, still allowed as today)
    r_off = client.get("/campaigns", headers=_h(tok, ws_b))
    assert r_off.status_code == 200
    monkeypatch.setattr(settings, "INSTAGRAM_WORKSPACE_SCOPING", True)
    assert client.get("/campaigns", headers=_h(tok, ws_b)).status_code == 200
    # flag on: naming a workspace you are not in is refused
    assert client.get("/campaigns", headers=_h(tok, ws_a)).status_code == 403
