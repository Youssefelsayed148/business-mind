"""D5a Instagram accounts: list, get, AI settings, disconnect, hard delete, media picker.

Adapted from Many `test_instagram_routes.py` (list and get with the token expiry, disconnect
sets the account disconnected and is idempotent, reconnect restores it),
`test_instagram_hard_delete.py` (removes only that account's conversations, needs the owner
permission, cannot cross workspaces) and the media picker of the frozen `routes_instagram.py`
with `accounts.fetch_instagram_media` (path depends on the login mode), plus the Business Mind
rules: flag off answers 404 before authentication, another tenant's ids answer 404 on every
route, viewers read only, tokens never returned.
"""

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    ChannelConnection,
    ChannelCredential,
    Conversation,
    MetaChannelAccount,
)
from app.meta.compliance.models import MetaGrant
from app.meta.graph import GraphTimeoutError
from tests.helpers import audit_actions
from tests.test_meta_instagram_connect import (
    BASE,
    IG_1,
    IG_2,
    LONG_TOKEN,
    SYSTEM_TOKEN,
    IgGraph,
    connect_instagram,
    connect_unified,
    install_graph,
    settings_on,
    tenant,
)
from tests.test_meta_whatsapp_messaging import meta_settings

MEDIA_PAGE = {
    "data": [
        {
            "id": "18000000000000001",
            "caption": "Summer sale " + "x" * 100,
            "media_type": "IMAGE",
            "media_url": "https://cdn.example.test/1.jpg",
            "permalink": "https://www.instagram.com/p/abc/",
            "timestamp": "2026-12-01T10:00:00+0000",
        },
        {
            "id": "18000000000000002",
            "media_type": "VIDEO",
            "thumbnail_url": "https://cdn.example.test/2-thumb.jpg",
            "media_url": "https://cdn.example.test/2.mp4",
        },
        {"caption": "no id, skipped"},
    ],
    "paging": {"cursors": {"after": "QVFIUmxyZA=="}, "next": "https://graph.example/next"},
}


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[IgGraph]:
    yield install_graph(monkeypatch)


def test_flag_off_every_route_is_404_before_authentication(app: Any, db: Session) -> None:
    users = tenant(app, db, "ig-flagoff", meta_settings(meta_native_enabled=False))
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
        ("GET", f"{account}/media"),
    ]
    for method, url in routes:
        for role in ("admin", "viewer", "staff"):
            response = users.call(role, method, url, json={})
            assert response.status_code == 404, (role, method, url, response.text)
            assert response.json() == {"detail": "Not Found"}
    anonymous = TestClient(app)
    assert anonymous.get(f"{base}/accounts").status_code == 404
    assert anonymous.get(f"{base}/connect/start").status_code == 404


def test_anonymous_gets_401_with_the_flag_on(app: Any, db: Session) -> None:
    users = tenant(app, db, "ig-anon")
    base = BASE.format(tid=users.tenant_id)
    anonymous = TestClient(app)
    assert anonymous.get(f"{base}/accounts").status_code == 401
    assert anonymous.post(f"{base}/connect/callback", json={}).status_code == 401


def test_list_get_settings_disconnect_and_roles(app: Any, db: Session, graph: IgGraph) -> None:
    users = tenant(app, db, "ig-acc")
    item = connect_instagram(users, graph).json()["connected"][0]
    base = BASE.format(tid=users.tenant_id)
    url = f"{base}/accounts/{item['id']}"
    listed = users.call("viewer", "GET", f"{base}/accounts")
    assert listed.status_code == 200 and [i["id"] for i in listed.json()["items"]] == [item["id"]]
    got = users.call("viewer", "GET", url).json()
    assert got["ig_user_id"] == IG_1 and got["username"] == "legacy_shop"
    assert got["token_expires_at"] is not None and got["health_status"] == "healthy"
    assert LONG_TOKEN not in listed.text

    # Viewer is read-only; editor cannot change settings.
    for method, suffix in (("PATCH", "/ai-settings"), ("DELETE", ""), ("DELETE", "/hard")):
        response = users.call("viewer", method, url + suffix, json={"ai_enabled": False})
        assert response.status_code == 403, (method, suffix)
    assert users.call("editor", "PATCH", f"{url}/ai-settings", json={}).status_code == 403

    updated = users.call("admin", "PATCH", f"{url}/ai-settings", json={"ai_enabled": False})
    assert updated.status_code == 200 and updated.json()["ai_enabled"] is False
    connection = db.get(ChannelConnection, UUID(item["connection_id"]))
    assert connection is not None
    db.refresh(connection)
    assert connection.ai_enabled is False
    assert audit_actions(db, "meta_instagram.settings_updated", users.tenant_id)

    gone = users.call("admin", "DELETE", url)
    assert gone.status_code == 200 and gone.json()["status"] == "disconnected"
    assert gone.json()["connection_status"] == "paused"
    assert gone.json()["token_expires_at"] is None
    assert db.scalar(select(func.count(ChannelCredential.id))) == 0
    # Idempotent, as in Many.
    again = users.call("admin", "DELETE", url)
    assert again.status_code == 200 and again.json()["status"] == "disconnected"
    assert audit_actions(db, "meta_instagram.disconnected", users.tenant_id)


def test_media_picker_follows_the_login_mode(app: Any, db: Session, graph: IgGraph) -> None:
    users = tenant(app, db, "ig-media")
    base = BASE.format(tid=users.tenant_id)
    legacy = connect_instagram(users, graph).json()["connected"][0]
    unified = connect_unified(users, graph, (IG_2,)).json()["connected"][0]
    graph.hosts.clear()

    graph.mock.reply(MEDIA_PAGE)
    response = users.call(
        "viewer", "GET", f"{base}/accounts/{legacy['id']}/media", params={"limit": 2}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["account_id"] == legacy["id"] and body["next_cursor"] == "QVFIUmxyZA=="
    assert [item["media_id"] for item in body["media"]] == [
        "18000000000000001",
        "18000000000000002",
    ]
    first, video = body["media"]
    assert first["label"] == ("Summer sale " + "x" * 100)[:80]
    assert video["label"] == "Untitled post"
    assert video["thumbnail_url"] == "https://cdn.example.test/2-thumb.jpg"
    assert LONG_TOKEN not in response.text
    call = graph.mock.last
    assert graph.hosts == ["instagram_versioned"] and call.path == "/me/media"
    assert call.token == LONG_TOKEN and call.params["limit"] == 2

    graph.mock.reply({"data": []})
    after = users.call(
        "viewer",
        "GET",
        f"{base}/accounts/{unified['id']}/media",
        params={"after": "QVFIUmxyZA=="},
    )
    assert after.status_code == 200 and after.json() == {
        "account_id": unified["id"],
        "media": [],
        "next_cursor": None,
    }
    assert graph.hosts[-1] == "facebook" and graph.mock.last.path == f"/{IG_2}/media"
    assert graph.mock.last.token == SYSTEM_TOKEN
    assert graph.mock.last.params["after"] == "QVFIUmxyZA=="

    # Bounds and unsafe cursors are refused before any Graph call.
    calls = len(graph.mock.calls)
    url = f"{base}/accounts/{legacy['id']}/media"
    for params in ({"limit": 0}, {"limit": 51}, {"after": "a/b"}):
        assert users.call("viewer", "GET", url, params=params).status_code == 422
    assert len(graph.mock.calls) == calls

    # Meta failure: 502 without Meta's text or the token.
    graph.mock.reply({"error": {"code": 190, "message": f"expired {LONG_TOKEN}"}}, status_code=400)
    failed = users.call("viewer", "GET", url)
    assert failed.status_code == 502 and failed.json()["error"]["code"] == "META_MEDIA_FAILED"
    assert LONG_TOKEN not in failed.text
    graph.mock.fail(GraphTimeoutError("Request timed out"))
    assert users.call("viewer", "GET", url).status_code == 502

    # A disconnected account has no token: reconnect first.
    users.call("admin", "DELETE", f"{base}/accounts/{legacy['id']}")
    gone = users.call("viewer", "GET", url)
    assert gone.status_code == 409 and gone.json()["error"]["code"] == "RECONNECT_REQUIRED"
    assert graph.mock.pending == 0


def _conversation(db: Session, connection: ChannelConnection, external: str) -> None:
    db.add(
        Conversation(
            tenant_id=connection.tenant_id,
            bot_id=connection.bot_id,
            channel="instagram",
            connection_id=connection.id,
            external_conversation_id=external,
            mode="ai",
            status="open",
            source="channel",
        )
    )


def test_hard_delete_removes_only_that_accounts_data(app: Any, db: Session, graph: IgGraph) -> None:
    users = tenant(app, db, "ig-hard")
    items = connect_unified(users, graph, (IG_1, IG_2)).json()["connected"]
    doomed, kept = sorted(items, key=lambda item: item["ig_user_id"])
    for item, external in ((doomed, "24681357902468"), (kept, "13579246801357")):
        connection = db.get(ChannelConnection, UUID(item["connection_id"]))
        assert connection is not None
        _conversation(db, connection, external)
    db.commit()
    url = BASE.format(tid=users.tenant_id) + f"/accounts/{doomed['id']}/hard"
    assert users.call("admin", "DELETE", url).status_code == 403  # Owner/staff only
    assert users.call("staff", "DELETE", url).status_code == 204
    assert users.call("staff", "DELETE", url).status_code == 404
    db.expire_all()
    for model in (
        ChannelConnection,
        MetaChannelAccount,
        ChannelCredential,
        Conversation,
        MetaGrant,
    ):
        assert db.scalar(select(func.count()).select_from(model)) == 1, model
    remaining = db.scalar(select(Conversation))
    assert remaining is not None and str(remaining.connection_id) == kept["connection_id"]
    assert db.get(MetaChannelAccount, UUID(kept["id"])) is not None
    assert audit_actions(db, "meta_instagram.hard_deleted", users.tenant_id)


def test_tenant_b_gets_404_for_tenant_a_ids_on_every_route(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = settings_on()
    a = tenant(app, db, "ig-iso-a", settings)
    b = tenant(app, db, "ig-iso-b", settings)
    account_id = connect_instagram(a, graph).json()["connected"][0]["id"]
    b_base = BASE.format(tid=b.tenant_id)
    for method, suffix, body in (
        ("GET", f"/accounts/{account_id}", None),
        ("PATCH", f"/accounts/{account_id}/ai-settings", {"ai_enabled": False}),
        ("DELETE", f"/accounts/{account_id}", None),
        ("DELETE", f"/accounts/{account_id}/hard", None),
        ("GET", f"/accounts/{account_id}/media", None),
    ):
        response = b.call(
            "staff" if suffix.endswith("/hard") else "admin", method, b_base + suffix, json=body
        )
        assert response.status_code == 404, (method, suffix, response.text)
    assert b.call("admin", "GET", f"{b_base}/accounts").json()["items"] == []
    # Reconnect of A's account from B's tenant is unknown there.
    start = b.call("admin", "GET", f"{b_base}/connect/start", params={"account_id": account_id})
    assert start.status_code == 404
    a_base = BASE.format(tid=a.tenant_id)
    for method, suffix in (
        ("GET", "/connect/start"),
        ("POST", "/connect/callback"),
        ("GET", "/accounts"),
        ("GET", f"/accounts/{account_id}"),
        ("PATCH", f"/accounts/{account_id}/ai-settings"),
        ("DELETE", f"/accounts/{account_id}"),
        ("GET", f"/accounts/{account_id}/media"),
    ):
        assert b.call("admin", method, a_base + suffix, json={}).status_code == 404, suffix
    account = db.get(MetaChannelAccount, UUID(account_id))
    assert account is not None and account.status == "connected"
    assert graph.mock.pending == 0


def test_location_limited_member_sees_only_accounts_in_their_locations(
    app: Any, db: Session, graph: IgGraph
) -> None:
    from sqlalchemy import text

    from app.db.models import Location, MembershipLocation

    users = tenant(app, db, "ig-loc", settings_on(identity_v2_enabled=True))
    item = connect_instagram(users, graph).json()["connected"][0]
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
    assert users.call("viewer", "GET", f"{base}/accounts/{item['id']}").status_code == 404
    assert users.call("viewer", "GET", f"{base}/accounts/{item['id']}/media").status_code == 404
    connection = db.get(ChannelConnection, UUID(item["connection_id"]))
    assert connection is not None
    connection.location_id = north.id
    db.commit()
    listed = users.call("viewer", "GET", f"{base}/accounts").json()["items"]
    assert [row["id"] for row in listed] == [item["id"]]
