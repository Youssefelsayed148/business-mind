"""Instagram Unified Login: URL, code exchange, account list, subscribe, and
flag-off behaviour. HTTP is mocked; no database or Meta call is made."""
import asyncio
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import settings
from app.integrations.meta import accounts, messaging, oauth, oauth_unified
from app.integrations.meta.errors import MetaAPIError
from app.services.meta_grant_identity import _unified_instagram_identity


@pytest.fixture
def unified(monkeypatch):
    monkeypatch.setattr(settings, "INSTAGRAM_UNIFIED_LOGIN", True)
    monkeypatch.setattr(settings, "INSTAGRAM_UNIFIED_CONFIG_ID", "cfg_1")
    monkeypatch.setattr(settings, "META_APP_ID", "111")
    monkeypatch.setattr(settings, "META_APP_SECRET", "sec")


def _route(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(
        oauth_unified.httpx, "AsyncClient",
        lambda *a, **k: real(transport=httpx.MockTransport(handler)),
    )


def test_flag_off_keeps_instagram_login(monkeypatch):
    monkeypatch.setattr(settings, "INSTAGRAM_UNIFIED_LOGIN", False)
    assert oauth.build_oauth_url("s").startswith("https://www.instagram.com/oauth/authorize")
    assert messaging.MetaMessagingClient().base_url.startswith("https://graph.instagram.com/")


def test_flag_on_login_url_uses_config_id(unified):
    url = oauth.build_oauth_url("st8")
    parsed = urlparse(url)
    q = parse_qs(parsed.query)
    assert parsed.netloc == "www.facebook.com" and parsed.path == "/dialog/oauth"
    assert q["client_id"] == ["111"] and q["config_id"] == ["cfg_1"]
    assert q["state"] == ["st8"] and q["response_type"] == ["code"]
    assert q["redirect_uri"][0].endswith("/meta/connect/callback")


def test_flag_on_without_config_id_fails(unified, monkeypatch):
    monkeypatch.setattr(settings, "INSTAGRAM_UNIFIED_CONFIG_ID", "")
    with pytest.raises(MetaAPIError):
        oauth.build_oauth_url("s")


def test_flag_on_messaging_uses_facebook_host(unified):
    assert messaging.MetaMessagingClient().base_url.startswith("https://graph.facebook.com/")


def test_exchange_uses_meta_app_credentials(unified, monkeypatch):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"access_token": "tok"})

    _route(monkeypatch, handler)
    data = asyncio.run(oauth_unified.exchange_unified_code("c0de", "https://x/cb"))
    assert data["access_token"] == "tok"
    assert seen[0].url.host == "graph.facebook.com"
    p = seen[0].url.params
    assert p["client_id"] == "111" and p["client_secret"] == "sec" and p["code"] == "c0de"


def test_exchange_error_raises(unified, monkeypatch):
    _route(monkeypatch, lambda r: httpx.Response(400, json={"error": {"message": "bad code"}}))
    with pytest.raises(MetaAPIError):
        asyncio.run(oauth_unified.exchange_unified_code("x", "https://x/cb"))


def test_assigned_accounts_and_business_id(unified, monkeypatch):
    def handler(req):
        if req.url.path.endswith("/me/assigned_instagram_accounts"):
            return httpx.Response(200, json={"data": [{"id": "17841", "username": "shop"}, {"username": "noid"}]})
        return httpx.Response(200, json={"client_business_id": "9000009", "id": "sysuser"})

    _route(monkeypatch, handler)
    assert asyncio.run(oauth_unified.fetch_assigned_accounts("t")) == [{"ig_user_id": "17841", "username": "shop"}]
    assert asyncio.run(oauth_unified.fetch_client_business_id("t")) == "9000009"


def test_subscribe_posts_to_account(unified, monkeypatch):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"success": True})

    _route(monkeypatch, handler)
    asyncio.run(oauth_unified.subscribe_account("t", "17841"))
    assert seen[0].method == "POST" and seen[0].url.path.endswith("/17841/subscribed_apps")
    assert "messages" in seen[0].url.params["subscribed_fields"]


def test_subscribe_refused_raises(unified, monkeypatch):
    _route(monkeypatch, lambda r: httpx.Response(200, json={"success": False}))
    with pytest.raises(MetaAPIError):
        asyncio.run(oauth_unified.subscribe_account("t", "1"))


def test_media_path_depends_on_mode(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, base_url):
            calls.append(base_url)

        async def get(self, path, access_token, params):
            calls.append(path)
            return {"data": []}

        async def close(self):
            pass

    monkeypatch.setattr(accounts, "MetaGraphClient", FakeClient)
    monkeypatch.setattr(settings, "INSTAGRAM_UNIFIED_LOGIN", False)
    asyncio.run(accounts.fetch_instagram_media("t", ig_user_id="17841"))
    assert "graph.instagram.com" in calls[0] and calls[1] == "/me/media"
    calls.clear()
    monkeypatch.setattr(settings, "INSTAGRAM_UNIFIED_LOGIN", True)
    asyncio.run(accounts.fetch_instagram_media("t", ig_user_id="17841"))
    assert "graph.facebook.com" in calls[0] and calls[1] == "/17841/media"


def test_unified_grant_identity(monkeypatch):
    monkeypatch.setattr(settings, "META_APP_ID", "111")
    ident = _unified_instagram_identity("9000009", "17841")
    assert ident.platform == "instagram" and ident.subject_namespace == "business_system_user"
    assert ident.grant_ids == ("17841",)


# ---- callback database path (needs the throwaway test database) ----------
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from starlette.requests import Request

from app.api import routes_meta as ig
from app.models.instagram_account import InstagramAccount
from app.models.meta_authorization import MetaAuthorization
from app.models.meta_token import MetaToken
from app.utils.crypto import decrypt_text
from tests.test_contact_erasure import world  # noqa: F401  (fixture)


def _callback(db_session, monkeypatch, world, shared, *, state_extra=None, subscribe=None):
    monkeypatch.setattr(settings, "INSTAGRAM_UNIFIED_LOGIN", True)
    monkeypatch.setattr(settings, "META_APP_ID", "111")
    state = json.dumps({"workspace_id": str(world.workspace.id), **(state_extra or {})})
    monkeypatch.setattr(ig, "_redis", lambda: SimpleNamespace(get=lambda _: state, delete=lambda _: None))
    monkeypatch.setattr(oauth_unified, "exchange_unified_code", AsyncMock(return_value={"access_token": "bisu-token"}))
    monkeypatch.setattr(oauth_unified, "fetch_client_business_id", AsyncMock(return_value="9000009"))
    monkeypatch.setattr(oauth_unified, "fetch_assigned_accounts", AsyncMock(return_value=shared))
    sub = subscribe or AsyncMock()
    monkeypatch.setattr(oauth_unified, "subscribe_account", sub)
    request = Request({"type": "http", "query_string": b"code=code&state=state", "headers": []})
    return asyncio.run(ig.meta_connect_callback(request, db_session)), sub


def test_callback_connects_all_shared_accounts(db_session, monkeypatch, world):  # noqa: F811
    shared = [{"ig_user_id": "17841001", "username": "one"}, {"ig_user_id": "17841002", "username": "two"}]
    response, sub = _callback(db_session, monkeypatch, world, shared)
    assert response.headers["location"].endswith("/accounts?connected=true")
    assert sub.await_count == 2
    for item in shared:
        acct = db_session.query(InstagramAccount).filter_by(ig_user_id=item["ig_user_id"]).one()
        assert acct.workspace_id == world.workspace.id and acct.status == "connected"
        tok = db_session.query(MetaToken).filter_by(instagram_account_id=acct.id).one()
        assert decrypt_text(tok.access_token) == "bisu-token" and tok.expires_at is None
        mapping = db_session.query(MetaAuthorization).filter_by(channel_id=acct.id).one()
        assert mapping.subject_namespace == "business_system_user"
        assert decrypt_text(mapping.subject_encrypted) == "9000009"


def test_callback_subscribe_failure_still_connects(db_session, monkeypatch, world):  # noqa: F811
    boom = AsyncMock(side_effect=MetaAPIError("nope"))
    response, _ = _callback(db_session, monkeypatch, world,
                            [{"ig_user_id": "17841003", "username": "x"}], subscribe=boom)
    assert response.headers["location"].endswith("connected=true")
    assert db_session.query(InstagramAccount).filter_by(ig_user_id="17841003").count() == 1


def test_callback_account_in_other_workspace_is_409(db_session, monkeypatch, world):  # noqa: F811
    from fastapi import HTTPException
    other = world.channels[("b", "instagram")]
    with pytest.raises(HTTPException) as err:
        _callback(db_session, monkeypatch, world, [{"ig_user_id": other.ig_user_id, "username": "x"}])
    assert err.value.status_code == 409
    db_session.rollback()


def test_callback_reconnect_only_touches_requested_account(db_session, monkeypatch, world):  # noqa: F811
    mine = world.channels[("a", "instagram")]
    mine.ig_user_id = "17841500"  # provider IDs are numeric; fixture default is not
    db_session.commit()
    mine_id = mine.id
    mine_ig = mine.ig_user_id
    shared = [{"ig_user_id": mine_ig, "username": "mine"}, {"ig_user_id": "17841009", "username": "new"}]
    response, sub = _callback(db_session, monkeypatch, world, shared,
                              state_extra={"account_id": str(mine_id)})
    assert response.headers["location"].endswith("reconnected=true")
    assert db_session.query(InstagramAccount).filter_by(ig_user_id="17841009").count() == 0
    assert db_session.query(MetaToken).filter_by(instagram_account_id=mine_id).count() == 1


def test_callback_erasure_pending_is_409(db_session, monkeypatch, world):  # noqa: F811
    from fastapi import HTTPException
    mine = world.channels[("a", "instagram")]
    mine.status = "erasure_pending"
    db_session.commit()
    with pytest.raises(HTTPException) as err:
        _callback(db_session, monkeypatch, world, [{"ig_user_id": mine.ig_user_id, "username": "m"}])
    assert err.value.status_code == 409
    db_session.rollback()
