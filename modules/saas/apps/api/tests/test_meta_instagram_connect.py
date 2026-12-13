"""D5a Instagram connect: Unified Login and Instagram Login (native, tenant-scoped).

Adapted from Many `test_instagram_unified_login.py` (login URL with config id, code exchange
with the Meta app credentials, assigned accounts and client business id, subscribe per account,
a subscribe failure still connects, an account of another workspace is refused, a reconnect
only touches the requested account) and the legacy Instagram Login callback of
`routes_meta.py`, plus the Business Mind rules: single-use state bound to tenant and user, the
redirect URI comes from the stored state, a live account of one organization is refused for
another (D0 decision 3), tokens encrypted and never returned, the verified grant recorded with
subject namespace "unresolved". Graph calls go to a MockGraphTransport only.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.meta.instagram.client as ig_client
from app.core.config import get_settings
from app.db.models import (
    ChannelConnection,
    ChannelCredential,
    MetaChannelAccount,
    OAuthState,
    Tenant,
)
from app.meta.compliance.models import MetaGrant
from app.meta.credentials import read_credential
from app.meta.graph import GraphConfig
from app.meta.graph.testing import MockGraphTransport
from tests.helpers import TenantUsers, audit_actions, make_bot, seeded_tenant
from tests.test_meta_whatsapp_messaging import meta_settings

BASE = "/api/v1/tenants/{tid}/meta/instagram"
REDIRECT = "https://app.example.test/meta/instagram/callback"
BUSINESS = "9000009"
IG_1 = "17841000000000001"
IG_2 = "17841000000000002"
IG_SCOPED_USER = "26100000000000001"
SYSTEM_TOKEN = "ig-system-user-token-abcdefghijkl"
SHORT_TOKEN = "ig-short-lived-token-mnopqrstuvwx"
LONG_TOKEN = "ig-long-lived-token-yzabcdefghijkl"
CODE = "auth-code-0123456789"
SETTINGS: dict[str, Any] = {
    "instagram_unified_config_id": "ig-cfg-1",
    "instagram_oauth_redirect_uri": REDIRECT,
    "instagram_app_id": "ig-app-9",
    "instagram_app_secret": SecretStr("ig-secret-abcdefgh"),
}


@dataclass
class IgGraph:
    """One MockGraphTransport for every host, plus the host of each transport opened."""

    mock: MockGraphTransport = field(default_factory=MockGraphTransport)
    hosts: list[str] = field(default_factory=list)
    configs: list[GraphConfig] = field(default_factory=list)

    def factory(self, config: GraphConfig, host: str) -> MockGraphTransport:
        self.hosts.append(host)
        self.configs.append(config)
        return self.mock

    @property
    def paths(self) -> list[str]:
        return [call.path for call in self.mock.calls]


def install_graph(monkeypatch: pytest.MonkeyPatch) -> IgGraph:
    state = IgGraph()
    monkeypatch.setattr(ig_client, "transport_factory", state.factory)
    return state


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[IgGraph]:
    yield install_graph(monkeypatch)


def settings_on(**overrides: Any) -> Any:
    return meta_settings(**{**SETTINGS, **overrides})


def tenant(app: Any, db: Session, prefix: str, settings: Any | None = None) -> TenantUsers:
    current = settings or settings_on()
    app.dependency_overrides[get_settings] = lambda: current
    users = seeded_tenant(app, db, prefix=prefix)
    make_bot(users)
    return users


def start(users: TenantUsers, role: str = "admin", **params: Any) -> Any:
    return users.call(
        role, "GET", BASE.format(tid=users.tenant_id) + "/connect/start", params=params
    )


def callback(users: TenantUsers, state: str, *, role: str = "admin", **body: Any) -> Any:
    payload = {"code": CODE, "state": state, **body}
    return users.call(
        role, "POST", BASE.format(tid=users.tenant_id) + "/connect/callback", json=payload
    )


def queue_unified(
    mock: MockGraphTransport, accounts: tuple[str, ...] = (IG_1,), *, subscribe: int | None = None
) -> None:
    mock.reply({"access_token": SYSTEM_TOKEN, "token_type": "bearer"})
    mock.reply({"client_business_id": BUSINESS, "id": "5550001"})
    mock.reply({"data": [{"id": ig, "username": f"shop_{ig[-1]}"} for ig in accounts]})
    subscriptions = len(accounts) if subscribe is None else subscribe
    for _ in range(subscriptions):
        mock.reply({"success": True})
    if subscriptions:
        mock.reply({"data": []})  # no linked Page


def queue_instagram(mock: MockGraphTransport, ig_user_id: str = IG_1) -> None:
    mock.reply(
        {
            "data": [
                {
                    "access_token": SHORT_TOKEN,
                    "user_id": IG_SCOPED_USER,
                    "permissions": "instagram_business_basic,instagram_business_manage_messages",
                }
            ]
        }
    )
    mock.reply({"access_token": LONG_TOKEN, "token_type": "bearer", "expires_in": 5_184_000})
    mock.reply({"data": [{"id": "999", "user_id": ig_user_id, "username": "legacy_shop"}]})


def connect_unified(
    users: TenantUsers, g: IgGraph, accounts: tuple[str, ...] = (IG_1,), **kw: Any
) -> Any:
    reconnect = kw.pop("account_id", None)
    params = {"login": "unified", **({"account_id": reconnect} if reconnect else {})}
    state = start(users, **params).json()["state"]
    queue_unified(g.mock, accounts, subscribe=kw.pop("subscribe", None))
    return callback(users, state, **kw)


def connect_instagram(users: TenantUsers, g: IgGraph, ig_user_id: str = IG_1, **kw: Any) -> Any:
    state = start(users, login="instagram").json()["state"]
    queue_instagram(g.mock, ig_user_id)
    return callback(users, state, **kw)


def test_connect_start_builds_both_login_urls_with_a_single_use_state(
    app: Any, db: Session
) -> None:
    users = tenant(app, db, "ig-start")
    default = start(users)
    assert default.status_code == 200, default.text
    body = default.json()
    assert body["login"] == "unified"
    url = urlparse(body["authorize_url"])
    query = parse_qs(url.query)
    assert url.netloc == "www.facebook.com" and url.path == "/dialog/oauth"
    assert query["client_id"] == ["app-123"] and query["config_id"] == ["ig-cfg-1"]
    assert query["state"] == [body["state"]] and query["response_type"] == ["code"]
    assert query["redirect_uri"] == [REDIRECT]

    legacy = start(users, login="instagram").json()
    url = urlparse(legacy["authorize_url"])
    query = parse_qs(url.query)
    assert legacy["login"] == "instagram"
    assert url.netloc == "www.instagram.com" and url.path == "/oauth/authorize"
    assert query["client_id"] == ["ig-app-9"] and query["redirect_uri"] == [REDIRECT]
    assert "instagram_business_manage_comments" in query["scope"][0]
    assert "ig-secret-abcdefgh" not in legacy["authorize_url"]

    rows = db.scalars(select(OAuthState)).all()
    assert len(rows) == 2 and {row.provider for row in rows} == {"instagram"}
    assert {row.context["login"] for row in rows} == {"unified", "instagram"}
    assert all(row.context["redirect_uri"] == REDIRECT for row in rows)
    assert start(users, "viewer").status_code == 403
    assert start(users, login="other").status_code == 422


def test_connect_start_unconfigured_answers_503(app: Any, db: Session) -> None:
    users = tenant(app, db, "ig-unconf")
    no_redirect = settings_on(instagram_oauth_redirect_uri="")
    app.dependency_overrides[get_settings] = lambda: no_redirect
    assert start(users).json()["error"]["code"] == "INSTAGRAM_LOGIN_NOT_CONFIGURED"
    no_unified = settings_on(instagram_unified_config_id="")
    app.dependency_overrides[get_settings] = lambda: no_unified
    assert start(users, login="unified").status_code == 503
    # Without a Unified config the default is Instagram Login.
    assert start(users).json()["login"] == "instagram"
    # Instagram Login falls back to the Meta app id when no Instagram app id is set.
    fallback = settings_on(instagram_app_id="", instagram_unified_config_id="")
    app.dependency_overrides[get_settings] = lambda: fallback
    url = start(users, login="instagram").json()["authorize_url"]
    assert parse_qs(urlparse(url).query)["client_id"] == ["app-123"]


def test_unified_callback_connects_every_shared_account(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = settings_on()
    users = tenant(app, db, "ig-uni", settings)
    response = connect_unified(users, graph, (IG_1, IG_2))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conflicts"] == []
    assert sorted(item["ig_user_id"] for item in body["connected"]) == sorted([IG_1, IG_2])
    assert SYSTEM_TOKEN not in response.text and CODE not in response.text

    assert graph.paths == [
        "/oauth/access_token",
        "/me",
        "/me/assigned_instagram_accounts",
        f"/{IG_1}/subscribed_apps",
        f"/{IG_2}/subscribed_apps",
        "/me/accounts",
    ]
    assert graph.hosts == ["facebook", "facebook"]
    assert all(config.app_id == "app-123" for config in graph.configs)
    exchange = graph.mock.calls[0]
    assert exchange.params["code"] == CODE and exchange.params["redirect_uri"] == REDIRECT
    assert exchange.params["client_id"] == "app-123"
    assert exchange.params["client_secret"] == "app-secret-abcdefgh"
    assert graph.mock.calls[3].token == SYSTEM_TOKEN
    assert "messages" in str(graph.mock.calls[3].params["subscribed_fields"])

    for item in body["connected"]:
        assert item["status"] == "connected" and item["login"] == "unified"
        assert item["username"] == f"shop_{item['ig_user_id'][-1]}"
        assert item["token_expires_at"] is None and item["ai_enabled"] is True
        connection = db.get(ChannelConnection, UUID(item["connection_id"]))
        assert connection is not None
        assert connection.mode == "native" and connection.channel == "instagram"
        assert connection.many_base_url is None and connection.secret_ciphertext is None
        assert connection.tenant_id == users.tenant_id and connection.status == "active"
        credential = db.scalar(
            select(ChannelCredential).where(ChannelCredential.connection_id == connection.id)
        )
        assert credential is not None and credential.kind == "access_token"
        assert credential.expires_at is None and SYSTEM_TOKEN not in credential.ciphertext
        assert (
            read_credential(
                db,
                tenant_id=users.tenant_id,
                connection_id=connection.id,
                kind="access_token",
                key_value=settings.meta_token_encryption_keys,
            )
            == SYSTEM_TOKEN
        )
        grant = db.scalar(select(MetaGrant).where(MetaGrant.connection_id == connection.id))
        assert grant is not None and grant.platform == "instagram"
        assert grant.subject_namespace == "unresolved"
    assert audit_actions(db, "meta_instagram.connected", users.tenant_id)


def test_unified_subscribe_failure_still_connects(app: Any, db: Session, graph: IgGraph) -> None:
    users = tenant(app, db, "ig-sub")
    state = start(users).json()["state"]
    queue_unified(graph.mock, subscribe=0)
    graph.mock.reply({"error": {"code": 200, "message": "nope"}}, status_code=403)
    graph.mock.reply({"error": {"code": 200, "message": "no pages"}}, status_code=403)
    response = callback(users, state)
    assert response.status_code == 200, response.text
    assert response.json()["connected"][0]["status"] == "connected"
    assert db.scalar(select(func.count(MetaChannelAccount.id))) == 1


def linked_page(page_id: str, ig_user_id: str) -> dict[str, Any]:
    return {
        "id": page_id,
        "access_token": f"page-token-{page_id}",
        "instagram_business_account": {"id": ig_user_id},
    }


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        ([], "messages"),
        # A Facebook connection of the same Page keeps its fields.
        (
            [{"id": "app-123", "subscribed_fields": ["feed", "messaging_postbacks"]}],
            "feed,messages,messaging_postbacks",
        ),
        ([{"id": "another-app", "subscribed_fields": ["feed"]}], "messages"),
    ],
)
def test_unified_connect_subscribes_only_the_linked_page(
    app: Any, db: Session, graph: IgGraph, existing: list[Any], expected: str
) -> None:
    users = tenant(app, db, "ig-page")
    state = start(users).json()["state"]
    queue_unified(graph.mock, subscribe=0)
    graph.mock.reply({"success": True})
    # One Page is linked to the connected account, one to another, one to none.
    graph.mock.reply(
        {
            "data": [
                linked_page("7001", IG_2),
                linked_page("7002", IG_1),
                {"id": "7003", "access_token": "page-token-7003"},
            ]
        }
    )
    graph.mock.reply({"data": existing})
    graph.mock.reply({"success": True})
    response = callback(users, state)
    assert response.status_code == 200, response.text
    assert "page-token" not in response.text
    assert graph.paths[-2:] == ["/7002/subscribed_apps", "/7002/subscribed_apps"]
    read, write = graph.mock.calls[-2:]
    assert read.method == "GET" and write.method == "POST"
    assert read.token == write.token == "page-token-7002"
    assert write.params["subscribed_fields"] == expected
    assert graph.mock.pending == 0


def test_unified_page_subscription_refusal_still_connects(
    app: Any, db: Session, graph: IgGraph
) -> None:
    users = tenant(app, db, "ig-page-no")
    state = start(users).json()["state"]
    queue_unified(graph.mock, subscribe=0)
    graph.mock.reply({"success": True})
    graph.mock.reply({"data": [linked_page("7002", IG_1)]})
    graph.mock.reply({"data": []})
    graph.mock.reply({"error": {"code": 200, "message": "nope"}}, status_code=403)
    response = callback(users, state)
    assert response.status_code == 200, response.text
    assert response.json()["connected"][0]["status"] == "connected"
    assert graph.mock.pending == 0


def test_instagram_login_callback_uses_the_three_instagram_hosts(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = settings_on()
    users = tenant(app, db, "ig-legacy", settings)
    before = datetime.now(UTC)
    response = connect_instagram(users, graph)
    assert response.status_code == 200, response.text
    for secret in (SHORT_TOKEN, LONG_TOKEN, CODE, "ig-secret-abcdefgh"):
        assert secret not in response.text
    assert graph.hosts == ["instagram_api", "instagram", "instagram_versioned"]
    assert graph.paths == ["/oauth/access_token", "/access_token", "/me"]
    assert all(config.app_id == "ig-app-9" for config in graph.configs)
    exchange, long_lived, me = graph.mock.calls
    assert exchange.method == "POST" and exchange.data is not None
    assert exchange.data["redirect_uri"] == REDIRECT and exchange.data["code"] == CODE
    assert exchange.data["client_secret"] == "ig-secret-abcdefgh"
    assert exchange.data["grant_type"] == "authorization_code"
    assert (
        long_lived.token == SHORT_TOKEN and long_lived.params["grant_type"] == "ig_exchange_token"
    )
    assert me.token == LONG_TOKEN

    item = response.json()["connected"][0]
    assert item["ig_user_id"] == IG_1 and item["username"] == "legacy_shop"
    assert item["login"] == "instagram"
    expires = datetime.fromisoformat(item["token_expires_at"])
    assert before + timedelta(days=59) < expires < before + timedelta(days=61)
    credential = db.scalar(select(ChannelCredential))
    assert credential is not None and credential.scopes == [
        "instagram_business_basic",
        "instagram_business_manage_messages",
    ]
    assert (
        read_credential(
            db,
            tenant_id=users.tenant_id,
            connection_id=UUID(item["connection_id"]),
            kind="access_token",
            key_value=settings.meta_token_encryption_keys,
        )
        == LONG_TOKEN
    )
    grant = db.scalar(select(MetaGrant))
    assert grant is not None and grant.subject_namespace == "unresolved"
    from app.meta.compliance import subject_digest

    assert grant.subject_digest == subject_digest("app-123", IG_SCOPED_USER)


def test_meta_errors_answer_502_and_create_nothing(app: Any, db: Session, graph: IgGraph) -> None:
    users = tenant(app, db, "ig-err")
    # Unified code exchange refused (the code is redacted from Meta's message).
    state = start(users).json()["state"]
    graph.mock.reply({"error": {"code": 100, "message": f"bad code {CODE}"}}, status_code=400)
    response = callback(users, state)
    assert response.status_code == 502 and CODE not in response.text
    assert response.json()["error"]["code"] == "META_CONNECT_FAILED"
    # api.instagram.com error shape.
    state = start(users, login="instagram").json()["state"]
    graph.mock.reply(
        {"error_type": "OAuthException", "code": 400, "error_message": "Invalid code"},
        status_code=400,
    )
    assert callback(users, state).status_code == 502
    # A business id that is not a numeric Meta id is not trusted.
    state = start(users).json()["state"]
    graph.mock.reply({"access_token": SYSTEM_TOKEN})
    graph.mock.reply({"id": "not-a-number"})
    graph.mock.reply({"data": [{"id": IG_1, "username": "x"}]})
    assert callback(users, state).json()["error"]["code"] == "META_GRANT_INVALID"
    # No account shared in the login.
    state = start(users).json()["state"]
    queue_unified(graph.mock, ())
    assert callback(users, state).json()["error"]["code"] == "NO_ACCOUNTS_GRANTED"
    assert db.scalar(select(func.count(ChannelConnection.id))) == 0
    assert graph.mock.pending == 0


def test_state_is_single_use_and_bound_to_user_and_tenant(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = settings_on()
    users = tenant(app, db, "ig-state", settings)
    other = tenant(app, db, "ig-state-b", settings)
    state = start(users).json()["state"]
    assert callback(users, state, role="staff").status_code == 400
    assert callback(other, state).status_code == 400
    assert graph.mock.calls == []
    queue_unified(graph.mock)
    assert callback(users, state).status_code == 200
    calls = len(graph.mock.calls)
    assert callback(users, state).status_code == 400
    assert callback(users, "made-up-state").status_code == 400
    assert len(graph.mock.calls) == calls


def test_account_live_in_tenant_a_is_refused_for_tenant_b(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = settings_on()
    a = tenant(app, db, "ig-own-a", settings)
    b = tenant(app, db, "ig-own-b", settings)
    assert connect_unified(a, graph).status_code == 200
    refused = connect_unified(b, graph, subscribe=0)
    assert refused.status_code == 409, refused.text
    assert "another organization" in refused.json()["error"]["message"]
    assert graph.paths[-1] == "/me/assigned_instagram_accounts"  # never subscribed to A's
    legacy = connect_instagram(b, graph)
    assert legacy.status_code == 409

    # A login with one taken and one free account connects the free one, reports the other.
    mixed = connect_unified(b, graph, (IG_1, IG_2), subscribe=1)
    assert mixed.status_code == 200, mixed.text
    assert [item["ig_user_id"] for item in mixed.json()["connected"]] == [IG_2]
    assert mixed.json()["conflicts"] == [{"ig_user_id": IG_1, "username": "shop_1"}]
    assert graph.paths[-2:] == [f"/{IG_2}/subscribed_apps", "/me/accounts"]
    owners = {row.external_id: row.tenant_id for row in db.scalars(select(MetaChannelAccount))}
    assert owners == {IG_1: a.tenant_id, IG_2: b.tenant_id}

    # Once A disconnects, B may claim it.
    a_base = BASE.format(tid=a.tenant_id)
    account_id = a.call("admin", "GET", f"{a_base}/accounts").json()["items"][0]["id"]
    assert a.call("admin", "DELETE", f"{a_base}/accounts/{account_id}").status_code == 200
    assert connect_unified(b, graph).status_code == 200


def test_reconnect_only_touches_the_requested_account(
    app: Any, db: Session, graph: IgGraph
) -> None:
    users = tenant(app, db, "ig-re")
    base = BASE.format(tid=users.tenant_id)
    first = connect_unified(users, graph).json()["connected"][0]
    users.call("admin", "DELETE", f"{base}/accounts/{first['id']}")

    again = connect_unified(users, graph, (IG_1, IG_2), account_id=first["id"], subscribe=1)
    assert again.status_code == 200, again.text
    items = again.json()["connected"]
    assert [item["id"] for item in items] == [first["id"]]
    assert items[0]["connection_id"] == first["connection_id"]
    assert items[0]["status"] == "connected" and items[0]["connection_status"] == "active"
    assert db.scalar(select(func.count(MetaChannelAccount.id))) == 1
    assert audit_actions(db, "meta_instagram.reconnected", users.tenant_id)

    # A login that does not cover the account to reconnect changes nothing.
    mismatch = connect_unified(users, graph, (IG_2,), account_id=first["id"], subscribe=0)
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "RECONNECT_MISMATCH"
    assert db.scalar(select(func.count(MetaChannelAccount.id))) == 1
    # Reconnect of an unknown id is a 404 at start.
    assert start(users, account_id=str(uuid4())).status_code == 404


def test_reconnect_after_disconnect_in_same_tenant_reuses_the_connection(
    app: Any, db: Session, graph: IgGraph
) -> None:
    users = tenant(app, db, "ig-re2")
    first = connect_instagram(users, graph).json()["connected"][0]
    base = BASE.format(tid=users.tenant_id)
    users.call("admin", "DELETE", f"{base}/accounts/{first['id']}")
    again = connect_instagram(users, graph)
    assert again.status_code == 200, again.text
    item = again.json()["connected"][0]
    assert item["id"] == first["id"] and item["connection_id"] == first["connection_id"]
    assert db.scalar(select(func.count(ChannelConnection.id))) == 1
    assert db.scalar(select(func.count(ChannelCredential.id))) == 1


def test_login_sharing_more_accounts_than_the_plan_allows_connects_nothing(
    app: Any, db: Session, graph: IgGraph
) -> None:
    users = tenant(app, db, "ig-many")
    row = db.get(Tenant, users.tenant_id)
    assert row is not None
    row.plan_label = "starter"  # one Instagram account
    db.commit()

    response = connect_unified(users, graph, (IG_1, IG_2), subscribe=0)
    assert response.status_code == 429, response.text
    assert response.json()["error"]["code"] == "TOO_MANY_ACCOUNTS_SHARED"
    db.expire_all()
    assert db.scalars(select(MetaChannelAccount)).all() == []

    assert connect_unified(users, graph, (IG_1,)).status_code == 200
    # One shared account over the limit keeps the ordinary quota answer.
    over = connect_unified(users, graph, (IG_2,), subscribe=0)
    assert over.json()["error"]["code"] == "QUOTA_EXCEEDED"


def test_one_of_the_shared_accounts_can_be_chosen_and_swapped(
    app: Any, db: Session, graph: IgGraph
) -> None:
    users = tenant(app, db, "ig-pick")
    row = db.get(Tenant, users.tenant_id)
    assert row is not None
    row.plan_label = "starter"  # one Instagram account
    db.commit()

    refused = connect_unified(users, graph, (IG_1, IG_2), subscribe=0)
    assert refused.json()["error"]["details"]["accounts"] == [
        {"ig_user_id": IG_1, "username": "shop_1"},
        {"ig_user_id": IG_2, "username": "shop_2"},
    ]

    def pick(choice: str, shared: tuple[str, ...], subscribe: int) -> Any:
        state = start(users, ig_user_id=choice).json()["state"]
        queue_unified(graph.mock, shared, subscribe=subscribe)
        return callback(users, state)

    chosen = pick(IG_2, (IG_1, IG_2), 1)
    assert chosen.status_code == 200, chosen.text
    assert [a["ig_user_id"] for a in chosen.json()["connected"]] == [IG_2]

    # Swapping: disconnect, then pick the other one although Meta still shares both.
    account_id = chosen.json()["connected"][0]["id"]
    removed = users.call(
        "admin", "DELETE", BASE.format(tid=users.tenant_id) + f"/accounts/{account_id}"
    )
    assert removed.status_code in (200, 204), removed.text
    swapped = pick(IG_1, (IG_1, IG_2), 1)
    assert swapped.status_code == 200, swapped.text
    assert [a["ig_user_id"] for a in swapped.json()["connected"]] == [IG_1]

    missing = pick(IG_2, (IG_1,), 0)
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "ACCOUNT_NOT_SHARED"
    assert start(users, ig_user_id="not-an-id").status_code == 422


def test_choosing_an_account_of_another_organization_is_refused(
    app: Any, db: Session, graph: IgGraph
) -> None:
    first = tenant(app, db, "ig-owner")
    assert connect_unified(first, graph, (IG_1,)).status_code == 200
    second = tenant(app, db, "ig-other")
    state = start(second, ig_user_id=IG_1).json()["state"]
    queue_unified(graph.mock, (IG_1, IG_2), subscribe=0)

    response = callback(second, state)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ASSET_ALREADY_CONNECTED"
    db.expire_all()
    owners = db.scalars(select(MetaChannelAccount.tenant_id)).all()
    assert owners == [first.tenant_id]
