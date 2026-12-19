"""Sign-in for assistants (docs/PLAN-MCP-WRITE-OAUTH.md, step 2)."""

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import ApiToken, OAuthCode
from app.identity.mailer import console_outbox
from app.mcp_access import oauth
from tests.conftest import build_test_settings
from tests.helpers import audit_actions, csrf_headers
from tests.identity_helpers import Person, join, make_person, make_tenant

API = "http://api.example.test"
CLAUDE = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode()[:43]
CONSENT = "/api/v1/account/oauth"


@pytest.fixture
def oauth_app(app: FastAPI) -> FastAPI:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        identity_v2_enabled=True,
        mcp_enabled=True,
        mcp_oauth_enabled=True,
        mcp_public_base_url=API,
    )
    return app


def _member(app: FastAPI, db: Session, role: str = "admin") -> tuple[Person, UUID]:
    person = make_person(app, f"oauth-{role}", db=db)
    tenant_id = make_tenant(db)
    join(db, tenant_id, person.user_id, role)
    return person, tenant_id


def _register(app: FastAPI, redirect: str = CLAUDE, name: str = "Claude") -> Any:
    return TestClient(app).post(
        "/oauth/register", json={"client_name": name, "redirect_uris": [redirect]}
    )


def _request(client: str, /, **extra: str) -> dict[str, str]:
    return {
        "client_id": client,
        "redirect_uri": CLAUDE,
        "response_type": "code",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "resource": API + "/mcp",
        "state": "s1",
        **extra,
    }


def _consent(person: Person, action: str, body: dict[str, Any]) -> Any:
    return person.client.post(f"{CONSENT}/{action}", json=body, headers=csrf_headers(person.client))


def _approve(person: Person, client_id: str, tenant_ids: list[UUID], **extra: Any) -> Any:
    body = {
        **_request(client_id),
        "access_level": "read",
        "tenant_ids": [str(t) for t in tenant_ids],
        **extra,
    }
    return _consent(person, "approve", body)


def _code(person: Person, client_id: str, tenant_ids: list[UUID]) -> str:
    response = _approve(person, client_id, tenant_ids)
    assert response.status_code == 200, response.text
    query = parse_qs(urlsplit(response.json()["redirect_to"]).query)
    assert query["iss"] == [API] and query["state"] == ["s1"]
    return query["code"][0]


def _token(app: FastAPI, **form: str) -> Any:
    return TestClient(app).post("/oauth/token", data=form)


def _exchange(app: FastAPI, client: str, code: str, /, **extra: str) -> Any:
    form = {
        "grant_type": "authorization_code",
        "client_id": client,
        "code": code,
        "code_verifier": VERIFIER,
        "redirect_uri": CLAUDE,
        **extra,
    }
    return _token(app, **form)


def _refresh(app: FastAPI, client_id: str, token: str) -> Any:
    return _token(app, grant_type="refresh_token", client_id=client_id, refresh_token=token)


def _mcp(app: FastAPI, raw: str, **headers: str) -> Any:
    return TestClient(app).post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={
            "Authorization": f"Bearer {raw}",
            "Accept": "application/json, text/event-stream",
            **headers,
        },
    )


def _connect(app: FastAPI, db: Session) -> tuple[Person, str, dict[str, Any]]:
    person, tenant_id = _member(app, db)
    client_id = _register(app).json()["client_id"]
    response = _exchange(app, client_id, _code(person, client_id, [tenant_id]))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return person, client_id, response.json()


@pytest.mark.parametrize("flags", [{}, {"mcp_enabled": True}, {"mcp_oauth_enabled": True}])
def test_both_flags_are_needed(app: FastAPI, flags: dict[str, bool]) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**flags)
    client = TestClient(app)
    for response in (
        client.get("/.well-known/oauth-protected-resource"),
        client.get("/.well-known/oauth-authorization-server"),
        client.post("/oauth/register", json={}),
        client.get("/oauth/authorize"),
        client.post("/oauth/token", data={}),
    ):
        assert response.status_code == 404 and response.json() == {"detail": "Not Found"}


def test_discovery(oauth_app: FastAPI) -> None:
    client = TestClient(oauth_app)
    resource = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == API + "/mcp"
    assert resource["authorization_servers"] == [API]
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == API and server["code_challenge_methods_supported"] == ["S256"]
    refused = client.post("/mcp", json={})
    assert refused.status_code == 401
    assert "/.well-known/oauth-protected-resource/mcp" in refused.headers["www-authenticate"]


@pytest.mark.parametrize(
    "redirect",
    [
        "https://evil.example/callback",
        "https://claude.ai.evil.example/api/mcp/auth_callback",
        "https://chatgpt.com/connector/oauth/a/../b",
        "http://localhost.evil.example/callback",
        "http://user@127.0.0.1/callback",
        "javascript:alert(1)",
    ],
)
def test_registration_refuses_other_redirects(oauth_app: FastAPI, redirect: str) -> None:
    response = _register(oauth_app, redirect)
    assert response.status_code == 400 and response.json()["error"] == "invalid_redirect_uri"


@pytest.mark.parametrize(
    "change",
    [
        {"redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect"},
        {"code_challenge_method": "plain"},
        {"code_challenge": ""},
        {"resource": "https://other.example/mcp"},
        {"response_type": "token"},
        {"client_id": "bmc_unknown"},
        {"client_id": "https://evil.example/client.json"},
    ],
)
def test_authorize_refuses_and_never_redirects(oauth_app: FastAPI, change: dict[str, str]) -> None:
    client_id = _register(oauth_app).json()["client_id"]
    response = TestClient(oauth_app).get(
        "/oauth/authorize", params=_request(client_id, **change), follow_redirects=False
    )
    assert response.status_code == 400 and "location" not in response.headers


def test_authorize_hands_over_to_the_consent_page(oauth_app: FastAPI) -> None:
    client_id = _register(oauth_app).json()["client_id"]
    response = TestClient(oauth_app).get(
        "/oauth/authorize", params=_request(client_id), follow_redirects=False
    )
    assert response.status_code == 302
    assert urlsplit(response.headers["location"]).path == "/connect/assistant"


def test_client_metadata_document(oauth_app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    url = "https://claude.ai/oauth/client.json"
    fetched: list[str] = []

    def fake(address: str) -> dict[str, Any]:
        fetched.append(address)
        return {"client_id": url, "client_name": "Claude", "redirect_uris": [CLAUDE]}

    monkeypatch.setattr(oauth, "fetch_metadata", fake)
    client = TestClient(oauth_app)
    ok = client.get("/oauth/authorize", params=_request(url), follow_redirects=False)
    assert ok.status_code == 302 and fetched == [url]
    for other in (
        "https://evil.example/oauth/client.json",
        "https://claude.ai@evil.example/client.json",
        "https://claude.ai:8443/client.json",
    ):
        assert client.get("/oauth/authorize", params=_request(other)).status_code == 400
    assert fetched == [url]


def test_loopback_port_is_free(oauth_app: FastAPI) -> None:
    client_id = _register(oauth_app, "http://localhost/callback").json()["client_id"]
    params = _request(client_id, redirect_uri="http://localhost:53123/callback")
    response = TestClient(oauth_app).get("/oauth/authorize", params=params, follow_redirects=False)
    assert response.status_code == 302


def test_consent_needs_sign_in_csrf_and_own_organizations(
    oauth_app: FastAPI, db: Session
) -> None:
    person, mine = _member(oauth_app, db)
    other = make_tenant(db, "Other")
    client_id = _register(oauth_app).json()["client_id"]
    body = {**_request(client_id), "access_level": "read", "tenant_ids": [str(mine)]}
    assert TestClient(oauth_app).post(f"{CONSENT}/approve", json=body).status_code in (401, 403)
    assert person.client.post(f"{CONSENT}/approve", json=body).status_code == 403
    assert _approve(person, client_id, [mine], access_level="all").status_code == 422
    assert _approve(person, client_id, [mine], areas=["billing"]).status_code == 422
    assert _approve(person, client_id, [mine, other]).status_code == 404
    checked = _consent(person, "check", _request(client_id)).json()
    assert checked == {"client_name": "Claude", "redirect_host": "claude.ai"}
    denied = _consent(person, "deny", _request(client_id)).json()["redirect_to"]
    assert parse_qs(urlsplit(denied).query)["error"] == ["access_denied"]
    assert db.scalar(select(ApiToken)) is None


def test_full_sign_in(oauth_app: FastAPI, db: Session) -> None:
    console_outbox().clear()
    person, _client_id, body = _connect(oauth_app, db)
    assert body["token_type"] == "Bearer" and 0 < body["expires_in"] <= 3600
    assert _mcp(oauth_app, body["access_token"]).status_code == 200
    # A browser page is refused, whatever it holds.
    assert _mcp(oauth_app, body["access_token"], Origin="https://evil.example").status_code == 403
    listed = person.client.get("/api/v1/account/tokens").json()
    assert [(t["name"], t["access_level"]) for t in listed] == [("Claude", "read")]
    assert len(audit_actions(db, "mcp.token_created")) == 1
    assert [m.kind for m in console_outbox()][-1] == "assistant_connected"
    assert body["access_token"] not in console_outbox()[-1].body


@pytest.mark.parametrize(
    "change",
    [
        {"code_verifier": "w" * 64},
        {"code_verifier": ""},
        {"redirect_uri": "http://localhost/callback"},
        {"client_id": "bmc_other"},
    ],
)
def test_code_exchange_refuses(oauth_app: FastAPI, db: Session, change: dict[str, str]) -> None:
    person, tenant_id = _member(oauth_app, db)
    client_id = _register(oauth_app).json()["client_id"]
    code = _code(person, client_id, [tenant_id])
    response = _exchange(oauth_app, client_id, code, **change)
    assert response.status_code == 400 and response.json()["error"] == "invalid_grant"


def test_expired_code(oauth_app: FastAPI, db: Session) -> None:
    person, tenant_id = _member(oauth_app, db)
    client_id = _register(oauth_app).json()["client_id"]
    code = _code(person, client_id, [tenant_id])
    db.execute(update(OAuthCode).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert _exchange(oauth_app, client_id, code).json()["error"] == "invalid_grant"


def test_reusing_a_code_ends_the_connection(oauth_app: FastAPI, db: Session) -> None:
    person, tenant_id = _member(oauth_app, db)
    client_id = _register(oauth_app).json()["client_id"]
    code = _code(person, client_id, [tenant_id])
    first = _exchange(oauth_app, client_id, code).json()
    assert _exchange(oauth_app, client_id, code).status_code == 400
    assert _mcp(oauth_app, first["access_token"]).status_code == 401


def test_refresh_rotates_and_reuse_ends_the_connection(oauth_app: FastAPI, db: Session) -> None:
    _person, client_id, first = _connect(oauth_app, db)
    second = _refresh(oauth_app, client_id, first["refresh_token"]).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert _mcp(oauth_app, first["access_token"]).status_code == 401
    assert _mcp(oauth_app, second["access_token"]).status_code == 200
    assert _refresh(oauth_app, client_id, first["refresh_token"]).status_code == 400
    assert _mcp(oauth_app, second["access_token"]).status_code == 401
    assert _refresh(oauth_app, client_id, second["refresh_token"]).status_code == 400


def test_access_token_expires(oauth_app: FastAPI, db: Session) -> None:
    _person, client_id, body = _connect(oauth_app, db)
    db.execute(update(ApiToken).values(access_expires_at=datetime.now(UTC)))
    db.commit()
    assert _mcp(oauth_app, body["access_token"]).status_code == 401
    assert _refresh(oauth_app, client_id, body["refresh_token"]).status_code == 200


def test_revoking_ends_refresh_too(oauth_app: FastAPI, db: Session) -> None:
    person, client_id, body = _connect(oauth_app, db)
    token_id = person.client.get("/api/v1/account/tokens").json()[0]["id"]
    removed = person.client.delete(
        f"/api/v1/account/tokens/{token_id}", headers=csrf_headers(person.client)
    )
    assert removed.status_code == 204
    assert _mcp(oauth_app, body["access_token"]).status_code == 401
    assert _refresh(oauth_app, client_id, body["refresh_token"]).status_code == 400
