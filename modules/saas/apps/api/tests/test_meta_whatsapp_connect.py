"""D2a WhatsApp Embedded Signup connect and account routes (native, tenant-scoped).

Adapted from Many `test_connect_whatsapp_test_number.py` plus the Business Mind rules: flag off
answers 404, another tenant's ids answer 404, a number live in one organization is refused
for another (D0 decision 3). Meta answers come from a MockGraphTransport.
"""

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.meta.whatsapp.client as wa_client
from app.core.config import get_settings
from app.db.models import (
    ChannelConnection,
    ChannelCredential,
    Conversation,
    MetaChannelAccount,
    OAuthState,
    User,
)
from app.meta.credentials import read_credential
from app.meta.graph import GraphResponse
from app.meta.graph.testing import MockGraphTransport
from scripts.connect_whatsapp_test_number import connect as connect_test_number
from tests.helpers import TenantUsers, audit_actions, make_bot, seeded_tenant
from tests.test_meta_whatsapp_messaging import meta_settings, native_whatsapp


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockGraphTransport]:
    mock = MockGraphTransport()
    monkeypatch.setattr(wa_client, "transport_factory", lambda _config: mock)
    yield mock


BASE = "/api/v1/tenants/{tid}/meta/whatsapp"
PHONE = "106540352242922"
WABA = "102290129340398"
LONG_TOKEN = "long-lived-token-abcdefghijklmnop"


def tenant(app: Any, db: Session, prefix: str, settings: Any) -> TenantUsers:
    app.dependency_overrides[get_settings] = lambda: settings
    users = seeded_tenant(app, db, prefix=prefix)
    make_bot(users)
    return users


def queue_signup(mock: MockGraphTransport, *, phone: str = PHONE, waba: str = WABA) -> None:
    mock.reply({"access_token": "short-lived-token-123456"})
    mock.reply({"access_token": LONG_TOKEN, "expires_in": 5_000_000})
    mock.reply(
        {"data": {"is_valid": True, "app_id": "app-123", "scopes": ["whatsapp_business_messaging"]}}
    )
    mock.reply({"id": waba})
    mock.reply({"data": [{"id": phone}]})
    mock.reply({"success": True})
    mock.reply({"id": phone, "display_phone_number": "+1 555-010-0100", "verified_name": "Acme"})


def start(users: TenantUsers, role: str = "admin") -> Any:
    return users.call(role, "GET", BASE.format(tid=users.tenant_id) + "/connect/start")


def callback(users: TenantUsers, state: str, *, role: str = "admin", **body: Any) -> Any:
    payload = {"code": "auth-code-1", "phone_number_id": PHONE, "waba_id": WABA, "state": state}
    payload.update(body)
    return users.call(
        role, "POST", BASE.format(tid=users.tenant_id) + "/connect/callback", json=payload
    )


def connect(users: TenantUsers, mock: MockGraphTransport, **body: Any) -> Any:
    state = start(users).json()["state"]
    queue_signup(mock, phone=body.get("phone_number_id", PHONE))
    return callback(users, state, **body)


def test_flag_off_every_route_is_404_before_authentication(app: Any, db: Session) -> None:
    users = tenant(app, db, "wa-flagoff", meta_settings(meta_native_enabled=False))
    base = BASE.format(tid=users.tenant_id)
    account = f"{base}/accounts/{uuid4()}"
    routes = [
        ("GET", f"{base}/connect/start"),
        ("POST", f"{base}/connect/callback"),
        ("GET", f"{base}/accounts"),
        ("GET", account),
        ("PATCH", f"{account}/ai-settings"),
        ("DELETE", account),
        ("DELETE", f"{account}/hard"),
    ]
    for method, url in routes:
        for role in ("admin", "viewer", "staff"):
            response = users.call(role, method, url, json={})
            assert response.status_code == 404, (role, method, url, response.text)
            assert response.json() == {"detail": "Not Found"}
    from fastapi.testclient import TestClient

    anonymous = TestClient(app)
    assert anonymous.get(f"{base}/accounts").status_code == 404


def test_connect_start_issues_single_use_state(app: Any, db: Session) -> None:
    users = tenant(app, db, "wa-start", meta_settings())
    response = start(users)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["app_id"] == "app-123" and body["config_id"] == "cfg-456"
    assert body["graph_api_version"] == "v26.0" and len(body["state"]) >= 20
    assert db.scalar(select(func.count(OAuthState.state_hash))) == 1
    assert start(users, "viewer").status_code == 403
    users_unconfigured = meta_settings(whatsapp_embedded_signup_config_id="")
    app.dependency_overrides[get_settings] = lambda: users_unconfigured
    assert start(users).status_code == 503


def test_callback_creates_native_connection_account_and_encrypted_token(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    users = tenant(app, db, "wa-cb", settings)
    response = connect(users, graph)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["phone_number_id"] == PHONE and body["whatsapp_business_account_id"] == WABA
    assert body["display_name"] == "Acme" and body["status"] == "connected"
    assert body["display_phone_number"] == "+1 555-010-0100"
    assert LONG_TOKEN not in response.text

    connection = db.get(ChannelConnection, UUID(body["connection_id"]))
    assert connection is not None
    assert connection.mode == "native" and connection.channel == "whatsapp"
    assert connection.many_base_url is None and connection.secret_ciphertext is None
    assert connection.status == "active" and connection.tenant_id == users.tenant_id
    credential = db.scalar(
        select(ChannelCredential).where(ChannelCredential.connection_id == connection.id)
    )
    assert credential is not None and LONG_TOKEN not in credential.ciphertext
    assert credential.scopes == ["whatsapp_business_messaging"]
    assert credential.expires_at is not None
    token = read_credential(
        db,
        tenant_id=users.tenant_id,
        connection_id=connection.id,
        kind="access_token",
        key_value=settings.meta_token_encryption_keys,
    )
    assert token == LONG_TOKEN
    paths = [call.path for call in graph.calls]
    assert paths == [
        "/oauth/access_token",
        "/oauth/access_token",
        "/debug_token",
        f"/{WABA}",
        f"/{WABA}/phone_numbers",
        f"/{WABA}/subscribed_apps",
        f"/{PHONE}",
    ]
    assert audit_actions(db, "meta_whatsapp.connected", users.tenant_id)


def test_state_is_single_use_and_bound_to_the_user(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "wa-state", meta_settings())
    state = start(users).json()["state"]
    # Another user of the same tenant cannot finish this user's flow.
    assert callback(users, state, role="staff").status_code == 400
    assert graph.calls == []
    queue_signup(graph)
    assert callback(users, state).status_code == 200
    calls = len(graph.calls)
    queue_signup(graph)
    assert callback(users, state).status_code == 400  # single use
    assert callback(users, "made-up-state").status_code == 400
    assert len(graph.calls) == calls


def test_grant_mismatch_and_meta_errors_create_nothing(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "wa-grant", meta_settings())
    state = start(users).json()["state"]
    queue_signup(graph, phone="777")  # the WABA does not grant the claimed number
    response = callback(users, state)
    assert response.status_code == 502 and response.json()["error"]["code"] == "META_GRANT_INVALID"

    state = start(users).json()["state"]
    graph.reply({"error": {"code": 100, "message": "Invalid code auth-code-1"}}, status_code=400)
    response = callback(users, state)
    assert response.status_code == 502 and "auth-code-1" not in response.text
    assert db.scalar(select(func.count(MetaChannelAccount.id))) == 0
    assert db.scalar(select(func.count(ChannelConnection.id))) == 0


def test_number_live_in_tenant_a_is_refused_for_tenant_b(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    a = tenant(app, db, "wa-own-a", settings)
    b = tenant(app, db, "wa-own-b", settings)
    assert connect(a, graph).status_code == 200
    refused = connect(b, graph)
    assert refused.status_code == 409, refused.text
    assert "already connected to another organization" in refused.json()["error"]["message"]
    assert db.scalar(select(func.count(ChannelConnection.id))) == 1

    # Once A disconnects, B may claim it.
    account_id = a.call("admin", "GET", BASE.format(tid=a.tenant_id) + "/accounts").json()["items"][
        0
    ]["id"]
    assert (
        a.call("admin", "DELETE", BASE.format(tid=a.tenant_id) + f"/accounts/{account_id}")
    ).status_code == 200
    assert connect(b, graph).status_code == 200


def test_reconnect_in_same_tenant_reuses_the_connection(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "wa-re", meta_settings())
    first = connect(users, graph).json()
    url = BASE.format(tid=users.tenant_id) + f"/accounts/{first['id']}"
    users.call("admin", "DELETE", url)
    again = connect(users, graph)
    assert again.status_code == 200
    assert again.json()["id"] == first["id"]
    assert again.json()["connection_id"] == first["connection_id"]
    assert again.json()["connection_status"] == "active"
    assert db.scalar(select(func.count(ChannelConnection.id))) == 1


def test_accounts_list_get_settings_disconnect_and_roles(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    users = tenant(app, db, "wa-acct", meta_settings())
    account = connect(users, graph).json()
    base = BASE.format(tid=users.tenant_id)
    url = f"{base}/accounts/{account['id']}"
    listed = users.call("viewer", "GET", f"{base}/accounts")
    assert listed.status_code == 200 and [i["id"] for i in listed.json()["items"]] == [
        account["id"]
    ]
    assert users.call("viewer", "GET", url).json()["phone_number_id"] == PHONE

    patch = {"ai_enabled": False, "opt_in_welcome_message": " Hi! ", "opt_in_keywords": ["Join"]}
    assert users.call("editor", "PATCH", f"{url}/ai-settings", json=patch).status_code == 403
    updated = users.call("admin", "PATCH", f"{url}/ai-settings", json=patch)
    assert updated.status_code == 200, updated.text
    assert updated.json()["ai_enabled"] is False
    assert updated.json()["opt_in_welcome_message"] == "Hi!"
    assert updated.json()["opt_in_keywords"] == ["Join"]
    bad = users.call("admin", "PATCH", f"{url}/ai-settings", json={"opt_in_keywords": [" "]})
    assert bad.status_code == 422

    assert users.call("viewer", "DELETE", url).status_code == 403
    gone = users.call("admin", "DELETE", url)
    assert gone.status_code == 200 and gone.json()["status"] == "disconnected"
    assert gone.json()["connection_status"] == "paused"
    assert db.scalar(select(func.count(ChannelCredential.id))) == 0
    assert audit_actions(db, "meta_whatsapp.disconnected", users.tenant_id)


def test_hard_delete_cascades_through_the_connection(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    users, connection, account = native_whatsapp(app, db, prefix="wa-hard", settings=settings)
    db.add(
        Conversation(
            tenant_id=users.tenant_id,
            bot_id=connection.bot_id,
            channel="whatsapp",
            connection_id=connection.id,
            external_conversation_id="15550001111",
            mode="ai",
            status="open",
            source="channel",
        )
    )
    db.commit()
    url = BASE.format(tid=users.tenant_id) + f"/accounts/{account.id}/hard"
    # Legacy roles: staff only (Owner with identity v2).
    assert users.call("admin", "DELETE", url).status_code == 403
    assert users.call("staff", "DELETE", url).status_code == 204
    db.expire_all()
    for model in (ChannelConnection, MetaChannelAccount, ChannelCredential, Conversation):
        assert db.scalar(select(func.count()).select_from(model)) == 0, model


def test_tenant_b_gets_404_for_tenant_a_ids_on_every_route(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    a = tenant(app, db, "wa-iso-a", settings)
    b = tenant(app, db, "wa-iso-b", settings)
    account_id = connect(a, graph).json()["id"]
    b_base = BASE.format(tid=b.tenant_id)
    for method, suffix, body in (
        ("GET", f"/accounts/{account_id}", None),
        ("PATCH", f"/accounts/{account_id}/ai-settings", {"ai_enabled": False}),
        ("DELETE", f"/accounts/{account_id}", None),
        ("DELETE", f"/accounts/{account_id}/hard", None),
    ):
        response = b.call(
            "staff" if suffix.endswith("/hard") else "admin", method, b_base + suffix, json=body
        )
        assert response.status_code == 404, (method, suffix, response.text)
    assert b.call("admin", "GET", f"{b_base}/accounts").json()["items"] == []
    # B's admin addressing tenant A's path is hidden too.
    a_base = BASE.format(tid=a.tenant_id)
    for method, suffix in (
        ("GET", "/connect/start"),
        ("POST", "/connect/callback"),
        ("GET", "/accounts"),
        ("GET", f"/accounts/{account_id}"),
        ("PATCH", f"/accounts/{account_id}/ai-settings"),
        ("DELETE", f"/accounts/{account_id}"),
    ):
        assert b.call("admin", method, a_base + suffix, json={}).status_code == 404, suffix
    # A's state cannot be finished from B.
    state = start(a).json()["state"]
    queue_signup(graph)
    assert callback(b, state).status_code == 400
    account = db.get(MetaChannelAccount, UUID(account_id))
    assert account is not None and account.status == "connected"


def test_connect_saves_an_unresolved_grant_for_compliance_callbacks(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    from app.meta.compliance import subject_digest
    from app.meta.compliance.models import MetaGrant

    settings = meta_settings()
    users = tenant(app, db, "wa-grant", settings)
    state = start(users).json()["state"]
    graph.reply({"access_token": "short-lived-token-123456"})
    graph.reply({"access_token": LONG_TOKEN, "expires_in": 5_000_000})
    graph.reply(
        {
            "data": {
                "is_valid": True,
                "app_id": "app-123",
                "user_id": "7712345",
                "scopes": ["whatsapp_business_messaging"],
            }
        }
    )
    graph.reply({"id": WABA})
    graph.reply({"data": [{"id": PHONE}]})
    graph.reply({"success": True})
    graph.reply({"id": PHONE, "verified_name": "Acme"})
    response = callback(users, state)
    assert response.status_code == 200, response.text
    grant = db.scalar(
        select(MetaGrant).where(MetaGrant.connection_id == UUID(response.json()["connection_id"]))
    )
    assert grant is not None and grant.tenant_id == users.tenant_id
    assert grant.platform == "whatsapp" and grant.subject_namespace == "unresolved"
    assert grant.subject_digest == subject_digest(settings.meta_app_id, "7712345")
    assert "7712345" not in grant.subject_ciphertext


def test_connect_without_a_grantor_id_saves_no_grant(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    from app.meta.compliance.models import MetaGrant

    settings = meta_settings()
    users = tenant(app, db, "wa-nogrant", settings)
    assert connect(users, graph).status_code == 200
    assert db.scalar(select(func.count()).select_from(MetaGrant)) == 0


def test_location_limited_member_sees_only_numbers_in_their_locations(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    from sqlalchemy import text

    from app.db.models import Location, MembershipLocation

    users = tenant(app, db, "wa-loc", meta_settings(identity_v2_enabled=True))
    account = connect(users, graph).json()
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
    assert users.call("viewer", "GET", f"{base}/accounts").json()["items"] == []
    assert users.call("viewer", "GET", f"{base}/accounts/{account['id']}").status_code == 404
    connection = db.get(ChannelConnection, UUID(account["connection_id"]))
    assert connection is not None
    connection.location_id = north.id
    db.commit()
    listed = users.call("viewer", "GET", f"{base}/accounts").json()["items"]
    assert [row["id"] for row in listed] == [account["id"]]
    assert users.call("viewer", "GET", f"{base}/accounts/{account['id']}").status_code == 200


def test_test_number_script_connects_with_a_typed_token(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    users = tenant(app, db, "wa-testnum", settings)
    queue_signup(graph)
    # The code and long-lived exchanges do not happen: the token is already in hand.
    graph._queue.popleft()
    graph._queue.popleft()
    actor = db.scalar(select(User).order_by(User.created_at.desc()))
    assert actor is not None
    account = connect_test_number(
        db,
        settings,
        tenant_id=users.tenant_id,
        actor_email=actor.email,
        waba_id=WABA,
        phone_number_id=PHONE,
        token=LONG_TOKEN,
    )
    assert account.display_name == "Acme"
    connection = db.scalar(
        select(ChannelConnection).where(ChannelConnection.tenant_id == users.tenant_id)
    )
    assert connection is not None and connection.mode == "native" and connection.ai_enabled
    stored = read_credential(
        db,
        tenant_id=users.tenant_id,
        connection_id=connection.id,
        kind="access_token",
        key_value=settings.meta_token_encryption_keys,
    )
    assert stored == LONG_TOKEN and graph.pending == 0


def test_test_number_script_keeps_a_never_expiring_token_open_ended(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    users = tenant(app, db, "wa-testperm", settings)
    queue_signup(graph)
    graph._queue.popleft()
    graph._queue.popleft()
    permanent = graph._queue.popleft()
    assert isinstance(permanent, GraphResponse)
    permanent.body["data"]["expires_at"] = 0
    graph._queue.appendleft(permanent)
    actor = db.scalar(select(User).order_by(User.created_at.desc()))
    assert actor is not None
    connect_test_number(
        db,
        settings,
        tenant_id=users.tenant_id,
        actor_email=actor.email,
        waba_id=WABA,
        phone_number_id=PHONE,
        token=LONG_TOKEN,
    )
    credential = db.scalar(
        select(ChannelCredential).where(ChannelCredential.tenant_id == users.tenant_id)
    )
    assert credential is not None and credential.expires_at is None
