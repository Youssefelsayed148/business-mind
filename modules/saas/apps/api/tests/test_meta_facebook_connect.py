"""D3a Facebook Login for Business connect and Page routes (native, tenant-scoped).

Adapted from Many `test_facebook_token_verification.py` (the callback stops before the token
exchange when debug_token fails) and the `routes_facebook.py` connect/accounts behaviour, plus
the Business Mind rules: flag off answers 404, another tenant's ids answer 404, a Page live in
one organization is refused for another (D0 decision 3), viewers read only, and the verified
grant is recorded so a Meta deauthorize callback disconnects the Page.
"""

import base64
import hashlib
import hmac
import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

import app.meta.facebook.client as fb_client
from app.core.config import get_settings
from app.db.models import (
    ChannelConnection,
    ChannelCredential,
    Conversation,
    MetaChannelAccount,
    OAuthState,
)
from app.meta.compliance.models import MetaGrant
from app.meta.credentials import read_credential
from app.meta.graph.testing import MockGraphTransport
from tests.helpers import TenantUsers, audit_actions, make_bot, seeded_tenant
from tests.test_meta_whatsapp_messaging import meta_settings

BASE = "/api/v1/tenants/{tid}/meta/facebook"
PAGE = "556677889900"
PAGE_2 = "667788990011"
USER = "10101010101"
USER_TOKEN = "fb-user-token-abcdefghijklmnop"
LONG_TOKEN = "fb-long-lived-user-token-qrstuvwx"
SETTINGS = {"facebook_login_config_id": "fb-cfg-789"}


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockGraphTransport]:
    mock = MockGraphTransport()
    monkeypatch.setattr(fb_client, "transport_factory", lambda _config: mock)
    yield mock


def settings_on(**overrides: Any) -> Any:
    return meta_settings(**{**SETTINGS, **overrides})


def tenant(app: Any, db: Session, prefix: str, settings: Any | None = None) -> TenantUsers:
    current = settings or settings_on()
    app.dependency_overrides[get_settings] = lambda: current
    users = seeded_tenant(app, db, prefix=prefix)
    make_bot(users)
    return users


def page_token(page_id: str) -> str:
    return f"page-token-{page_id}-0123456789"


def queue_login(
    mock: MockGraphTransport, pages: tuple[str, ...] = (PAGE,), *, subscribe: int | None = None
) -> None:
    mock.reply(
        {
            "data": {
                "is_valid": True,
                "app_id": "app-123",
                "type": "USER",
                "user_id": USER,
                "scopes": ["pages_messaging", "pages_manage_metadata"],
            }
        }
    )
    mock.reply({"access_token": LONG_TOKEN, "expires_in": 5_000_000})
    mock.reply(
        {
            "data": [
                {"id": page, "name": f"Page {page}", "access_token": page_token(page)}
                for page in pages
            ]
        }
    )
    for _ in range(len(pages) if subscribe is None else subscribe):
        mock.reply({"success": True})


def start(users: TenantUsers, role: str = "admin") -> Any:
    return users.call(role, "GET", BASE.format(tid=users.tenant_id) + "/connect/start")


def callback(users: TenantUsers, state: str, *, role: str = "admin", **body: Any) -> Any:
    payload = {"access_token": USER_TOKEN, "state": state, **body}
    return users.call(
        role, "POST", BASE.format(tid=users.tenant_id) + "/connect/callback", json=payload
    )


def connect(
    users: TenantUsers, mock: MockGraphTransport, pages: tuple[str, ...] = (PAGE,), **kw: Any
) -> Any:
    state = start(users).json()["state"]
    queue_login(mock, pages, subscribe=kw.pop("subscribe", None))
    return callback(users, state, **kw)


def test_flag_off_every_route_is_404_before_authentication(app: Any, db: Session) -> None:
    users = tenant(app, db, "fb-flagoff", meta_settings(meta_native_enabled=False))
    base = BASE.format(tid=users.tenant_id)
    page = f"{base}/pages/{uuid4()}"
    routes = [
        ("GET", f"{base}/connect/start"),
        ("POST", f"{base}/connect/callback"),
        ("GET", f"{base}/pages"),
        ("GET", page),
        ("PATCH", f"{page}/ai-settings"),
        ("DELETE", page),
        ("DELETE", f"{page}/hard"),
    ]
    for method, url in routes:
        for role in ("admin", "viewer", "staff"):
            response = users.call(role, method, url, json={})
            assert response.status_code == 404, (role, method, url, response.text)
            assert response.json() == {"detail": "Not Found"}
    assert TestClient(app).get(f"{base}/pages").status_code == 404


def test_connect_start_issues_single_use_state(app: Any, db: Session) -> None:
    users = tenant(app, db, "fb-start")
    response = start(users)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["app_id"] == "app-123" and body["config_id"] == "fb-cfg-789"
    assert body["graph_api_version"] == "v26.0" and len(body["state"]) >= 20
    assert db.scalar(select(func.count(OAuthState.state_hash))) == 1
    assert start(users, "viewer").status_code == 403
    unconfigured = settings_on(facebook_login_config_id="")
    app.dependency_overrides[get_settings] = lambda: unconfigured
    assert start(users).status_code == 503


def test_callback_connects_every_granted_page_with_encrypted_tokens(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = settings_on()
    users = tenant(app, db, "fb-cb", settings)
    response = connect(users, graph, (PAGE, PAGE_2))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conflicts"] == []
    assert sorted(item["page_id"] for item in body["connected"]) == sorted([PAGE, PAGE_2])
    for secret in (USER_TOKEN, LONG_TOKEN, page_token(PAGE), page_token(PAGE_2)):
        assert secret not in response.text

    paths = [call.path for call in graph.calls]
    assert paths == [
        "/debug_token",
        "/oauth/access_token",
        "/me/accounts",
        f"/{PAGE}/subscribed_apps",
        f"/{PAGE_2}/subscribed_apps",
    ]
    assert graph.calls[3].token == page_token(PAGE)
    for item in body["connected"]:
        assert item["status"] == "connected" and item["page_name"] == f"Page {item['page_id']}"
        connection = db.get(ChannelConnection, UUID(item["connection_id"]))
        assert connection is not None
        assert connection.mode == "native" and connection.channel == "messenger"
        assert connection.many_base_url is None and connection.secret_ciphertext is None
        assert connection.tenant_id == users.tenant_id and connection.status == "active"
        credential = db.scalar(
            select(ChannelCredential).where(ChannelCredential.connection_id == connection.id)
        )
        assert credential is not None and credential.kind == "page_token"
        assert page_token(item["page_id"]) not in credential.ciphertext
        assert "pages_messaging" in credential.scopes
        assert read_credential(
            db,
            tenant_id=users.tenant_id,
            connection_id=connection.id,
            kind="page_token",
            key_value=settings.meta_token_encryption_keys,
        ) == page_token(item["page_id"])
    # The verified grant is recorded per Page for the compliance callbacks.
    assert db.scalar(select(func.count(MetaGrant.id))) == 2
    assert audit_actions(db, "meta_facebook.connected", users.tenant_id)


def test_token_verification_failure_stops_before_the_exchange(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "fb-verify")
    for answer in (
        {"data": {"is_valid": True, "app_id": "another-app", "user_id": USER}},
        {"data": {"is_valid": False, "app_id": "app-123", "user_id": USER}},
        {"error": {"code": 190, "message": f"bad token {USER_TOKEN}"}},
    ):
        state = start(users).json()["state"]
        graph.reply(answer, status_code=400 if "error" in answer else 200)
        response = callback(users, state)
        assert response.status_code == 502, response.text
        assert USER_TOKEN not in response.text
        assert graph.last.path == "/debug_token"
    assert [call.path for call in graph.calls] == ["/debug_token"] * 3
    # A non-user token (for example a Page token) is refused too.
    state = start(users).json()["state"]
    graph.reply({"data": {"is_valid": True, "app_id": "app-123", "type": "PAGE"}})
    assert callback(users, state).json()["error"]["code"] == "META_GRANT_INVALID"
    assert db.scalar(select(func.count(ChannelConnection.id))) == 0


def test_no_page_granted_and_subscription_failure_create_nothing(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "fb-none")
    response = connect(users, graph, ())
    assert response.status_code == 400 and response.json()["error"]["code"] == "NO_PAGES_GRANTED"
    state = start(users).json()["state"]
    queue_login(graph, subscribe=0)
    graph.reply({"error": {"code": 200, "message": "permission"}}, status_code=403)
    assert callback(users, state).status_code == 502
    assert db.scalar(select(func.count(ChannelConnection.id))) == 0


def test_state_is_single_use_and_bound_to_the_user(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "fb-state")
    state = start(users).json()["state"]
    assert callback(users, state, role="staff").status_code == 400
    assert graph.calls == []
    queue_login(graph)
    assert callback(users, state).status_code == 200
    calls = len(graph.calls)
    assert callback(users, state).status_code == 400
    assert callback(users, "made-up-state").status_code == 400
    assert len(graph.calls) == calls


def test_page_live_in_tenant_a_is_refused_for_tenant_b(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = settings_on()
    a = tenant(app, db, "fb-own-a", settings)
    b = tenant(app, db, "fb-own-b", settings)
    assert connect(a, graph).status_code == 200
    refused = connect(b, graph, subscribe=0)
    assert refused.status_code == 409, refused.text
    assert "already connected to another organization" in refused.json()["error"]["message"]
    assert graph.last.path == "/me/accounts"  # never subscribed to A's Page

    # A grant with one taken and one free Page connects the free one and reports the other.
    mixed = connect(b, graph, (PAGE, PAGE_2), subscribe=1)
    assert mixed.status_code == 200, mixed.text
    assert [item["page_id"] for item in mixed.json()["connected"]] == [PAGE_2]
    assert mixed.json()["conflicts"] == [{"page_id": PAGE, "page_name": f"Page {PAGE}"}]
    assert graph.last.path == f"/{PAGE_2}/subscribed_apps"
    owners = {row.external_id: row.tenant_id for row in db.scalars(select(MetaChannelAccount))}
    assert owners == {PAGE: a.tenant_id, PAGE_2: b.tenant_id}

    # Once A disconnects, B may claim it.
    page_id = a.call("admin", "GET", BASE.format(tid=a.tenant_id) + "/pages").json()["items"][0][
        "id"
    ]
    assert (
        a.call("admin", "DELETE", BASE.format(tid=a.tenant_id) + f"/pages/{page_id}").status_code
        == 200
    )
    assert connect(b, graph).status_code == 200


def test_reconnect_in_same_tenant_reuses_the_connection(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "fb-re")
    first = connect(users, graph).json()["connected"][0]
    users.call("admin", "DELETE", BASE.format(tid=users.tenant_id) + f"/pages/{first['id']}")
    again = connect(users, graph)
    assert again.status_code == 200
    item = again.json()["connected"][0]
    assert item["id"] == first["id"] and item["connection_id"] == first["connection_id"]
    assert item["connection_status"] == "active" and item["status"] == "connected"
    assert db.scalar(select(func.count(ChannelConnection.id))) == 1
    assert audit_actions(db, "meta_facebook.reconnected", users.tenant_id)


def test_pages_list_get_settings_disconnect_and_roles(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "fb-pages")
    page = connect(users, graph).json()["connected"][0]
    base = BASE.format(tid=users.tenant_id)
    url = f"{base}/pages/{page['id']}"
    listed = users.call("viewer", "GET", f"{base}/pages")
    assert listed.status_code == 200 and [i["id"] for i in listed.json()["items"]] == [page["id"]]
    assert users.call("viewer", "GET", url).json()["page_id"] == PAGE

    # Viewer is read-only: no connect, no settings, no disconnect, no delete.
    assert start(users, "viewer").status_code == 403
    for method, suffix in (("PATCH", "/ai-settings"), ("DELETE", ""), ("DELETE", "/hard")):
        response = users.call("viewer", method, url + suffix, json={"ai_enabled": False})
        assert response.status_code == 403, (method, suffix)
    assert users.call("editor", "PATCH", f"{url}/ai-settings", json={}).status_code == 403

    updated = users.call("admin", "PATCH", f"{url}/ai-settings", json={"ai_enabled": False})
    assert updated.status_code == 200 and updated.json()["ai_enabled"] is False
    connection = db.get(ChannelConnection, UUID(page["connection_id"]))
    assert connection is not None
    db.refresh(connection)
    assert connection.ai_enabled is False

    gone = users.call("admin", "DELETE", url)
    assert gone.status_code == 200 and gone.json()["status"] == "disconnected"
    assert gone.json()["connection_status"] == "paused"
    assert db.scalar(select(func.count(ChannelCredential.id))) == 0
    assert audit_actions(db, "meta_facebook.disconnected", users.tenant_id)


def test_hard_delete_cascades_through_the_connection(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "fb-hard")
    page = connect(users, graph).json()["connected"][0]
    connection = db.get(ChannelConnection, UUID(page["connection_id"]))
    assert connection is not None
    db.add(
        Conversation(
            tenant_id=users.tenant_id,
            bot_id=connection.bot_id,
            channel="messenger",
            connection_id=connection.id,
            external_conversation_id="24681357902468",
            mode="ai",
            status="open",
            source="channel",
        )
    )
    db.commit()
    url = BASE.format(tid=users.tenant_id) + f"/pages/{page['id']}/hard"
    assert users.call("admin", "DELETE", url).status_code == 403  # Owner/staff only
    assert users.call("staff", "DELETE", url).status_code == 204
    db.expire_all()
    for model in (
        ChannelConnection,
        MetaChannelAccount,
        ChannelCredential,
        Conversation,
        MetaGrant,
    ):
        assert db.scalar(select(func.count()).select_from(model)) == 0, model


def test_tenant_b_gets_404_for_tenant_a_ids_on_every_route(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = settings_on()
    a = tenant(app, db, "fb-iso-a", settings)
    b = tenant(app, db, "fb-iso-b", settings)
    page_id = connect(a, graph).json()["connected"][0]["id"]
    b_base = BASE.format(tid=b.tenant_id)
    for method, suffix, body in (
        ("GET", f"/pages/{page_id}", None),
        ("PATCH", f"/pages/{page_id}/ai-settings", {"ai_enabled": False}),
        ("DELETE", f"/pages/{page_id}", None),
        ("DELETE", f"/pages/{page_id}/hard", None),
    ):
        response = b.call(
            "staff" if suffix.endswith("/hard") else "admin", method, b_base + suffix, json=body
        )
        assert response.status_code == 404, (method, suffix, response.text)
    assert b.call("admin", "GET", f"{b_base}/pages").json()["items"] == []
    a_base = BASE.format(tid=a.tenant_id)
    for method, suffix in (
        ("GET", "/connect/start"),
        ("POST", "/connect/callback"),
        ("GET", "/pages"),
        ("GET", f"/pages/{page_id}"),
        ("PATCH", f"/pages/{page_id}/ai-settings"),
        ("DELETE", f"/pages/{page_id}"),
    ):
        assert b.call("admin", method, a_base + suffix, json={}).status_code == 404, suffix
    state = start(a).json()["state"]
    assert callback(b, state).status_code == 400
    account = db.get(MetaChannelAccount, UUID(page_id))
    assert account is not None and account.status == "connected"


def _signed_request(subject: str, secret: str) -> str:
    def b64(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

    body = {"algorithm": "HMAC-SHA256", "user_id": subject, "issued_at": 1_700_000_000}
    encoded = b64(json.dumps(body, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest()
    return b64(signature) + "." + encoded


def test_deauthorize_callback_for_the_granting_user_disconnects_the_page(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = settings_on(meta_public_base_url="https://api.example.test")
    users = tenant(app, db, "fb-deauth", settings)
    page = connect(users, graph).json()["connected"][0]
    client = TestClient(app)
    response = client.post(
        "/api/meta/compliance/deauthorize",
        data={"signed_request": _signed_request(USER, "app-secret-abcdefgh")},
    )
    assert response.status_code == 200, response.text
    db.expire_all()
    account = db.get(MetaChannelAccount, UUID(page["id"]))
    assert account is not None and account.status == "disconnected"
    assert db.scalar(select(func.count(ChannelCredential.id))) == 0


def test_location_limited_member_sees_only_pages_in_their_locations(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    from sqlalchemy import text

    from app.db.models import Location, MembershipLocation

    # Location limits are part of the permission-table model (identity v2).
    users = tenant(app, db, "fb-loc", settings_on(identity_v2_enabled=True))
    page = connect(users, graph).json()["connected"][0]
    base = BASE.format(tid=users.tenant_id)
    north = Location(tenant_id=users.tenant_id, name="North")
    db.add(north)
    db.flush()
    viewer_id = UUID(users.users["viewer"]["id"])
    db.add(MembershipLocation(tenant_id=users.tenant_id, user_id=viewer_id, location_id=north.id))
    db.execute(
        text(
            "UPDATE memberships SET location_scope = 'limited' "
            "WHERE tenant_id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)"
        ),
        {"tid": str(users.tenant_id), "uid": str(viewer_id)},
    )
    db.commit()

    # An organization-wide Page (no location) is hidden from a north-only member.
    assert users.call("viewer", "GET", f"{base}/pages").json()["items"] == []
    assert users.call("viewer", "GET", f"{base}/pages/{page['id']}").status_code == 404
    assert len(users.call("admin", "GET", f"{base}/pages").json()["items"]) == 1

    connection = db.get(ChannelConnection, UUID(page["connection_id"]))
    assert connection is not None
    connection.location_id = north.id
    db.commit()
    listed = users.call("viewer", "GET", f"{base}/pages").json()["items"]
    assert [item["id"] for item in listed] == [page["id"]]
    assert users.call("viewer", "GET", f"{base}/pages/{page['id']}").status_code == 200


def test_one_page_per_organization_refused_before_subscribing(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "one-page")
    db.execute(
        text("UPDATE tenants SET plan_label='free' WHERE id=CAST(:t AS uuid)"),
        {"t": str(users.tenant_id)},
    )
    db.commit()
    both = connect(users, graph, (PAGE, PAGE_2), subscribe=0)
    assert both.status_code == 429, both.text
    assert both.json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert graph.last.path == "/me/accounts"  # nothing was subscribed

    first = connect(users, graph, (PAGE,))
    assert first.status_code == 200, first.text
    second = connect(users, graph, (PAGE_2,), subscribe=0)
    assert second.status_code == 429, second.text
    # Disconnecting frees the slot; the old Page then cannot come back on top of the new one.
    account_id = first.json()["connected"][0]["id"]
    base = f"/api/v1/tenants/{users.tenant_id}/meta/facebook/pages"
    assert users.call("admin", "DELETE", f"{base}/{account_id}").status_code == 200
    swapped = connect(users, graph, (PAGE_2,))
    assert swapped.status_code == 200, swapped.text
    back = connect(users, graph, (PAGE,), subscribe=None)
    assert back.status_code == 429, back.text
