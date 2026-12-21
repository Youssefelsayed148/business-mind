"""Store connection API and the default connector factory (phase 2).

No real store is contacted: connectors built by ``app.agent.store`` use the module's
``http_transport`` seam, set to an ``httpx.MockTransport`` here.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import store
from app.agent.connectors.custom import CustomStoreConnector
from app.agent.connectors.shopify import ShopifyConnector
from app.agent.store_router import router as store_router
from app.core.config import get_settings
from app.db.models import AgentStoreConnection, AuditEvent
from tests.agent_helpers import agent_settings
from tests.helpers import csrf_headers
from tests.identity_helpers import build_org

STORE_KEYS = SecretStr(Fernet.generate_key().decode())
TOKEN = "shpat_super_secret_token_123"
CUSTOM_KEY = "s" * 40


@pytest.fixture
def store_app(v2_app: FastAPI) -> Iterator[FastAPI]:
    if not any(getattr(r, "path", "").endswith("/store/test") for r in v2_app.routes):
        v2_app.include_router(store_router)
    yield v2_app


@pytest.fixture(autouse=True)
def mock_store(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("X-Shopify-Access-Token") == "bad-token-value":
            return httpx.Response(401)
        data = {"shop": {"currencyCode": "EGP"}, "products": {"nodes": []}}
        if "X-BM-Signature" in request.headers:
            return httpx.Response(200, json={"items": []})
        return httpx.Response(200, json={"data": data})

    monkeypatch.setattr(store, "http_transport", httpx.MockTransport(handler))

    def getaddrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> list[Any]:
        ip = {"store.example.test": "93.184.216.34", "inside.example.test": "10.0.0.1"}[host]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return seen


def _ready(app: FastAPI, **o: Any) -> None:
    values: dict[str, Any] = {"agent_store_encryption_keys": STORE_KEYS}
    values.update(o)
    app.dependency_overrides[get_settings] = lambda: agent_settings(**values)


def _url(tenant_id: Any, suffix: str = "") -> str:
    return f"/api/v1/agent/{tenant_id}/store{suffix}"


SHOPIFY = {"kind": "shopify", "endpoint": "Demo-Shop.myshopify.com", "credential": TOKEN}


def test_flag_off_is_404(store_app: FastAPI, db: Session) -> None:
    org = build_org(store_app, db, "Off")
    _ready(store_app, agent_enabled=False)
    owner = org.people["owner"].client
    assert owner.get(_url(org.tenant_id)).status_code == 404
    response = owner.put(_url(org.tenant_id), json=SHOPIFY, headers=csrf_headers(owner))
    assert response.status_code == 404


def test_keys_missing_is_409(store_app: FastAPI, db: Session) -> None:
    org = build_org(store_app, db, "NoKeys")
    _ready(store_app, agent_store_encryption_keys=None)
    owner = org.people["owner"].client
    response = owner.put(_url(org.tenant_id), json=SHOPIFY, headers=csrf_headers(owner))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "STORE_KEYS_MISSING"
    assert TOKEN not in response.text
    assert db.get(AgentStoreConnection, org.tenant_id) is None


def test_connect_shopify_never_returns_or_audits_the_credential(
    store_app: FastAPI, db: Session, mock_store: list[httpx.Request]
) -> None:
    org = build_org(store_app, db, "Shop")
    _ready(store_app)
    admin = org.people["admin"].client
    response = admin.put(_url(org.tenant_id), json=SHOPIFY, headers=csrf_headers(admin))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "shopify" and body["endpoint"] == "demo-shop.myshopify.com"
    assert body["status"] == "active" and TOKEN not in response.text
    assert "credential" not in json.dumps(body)
    got = org.people["viewer"].client.get(_url(org.tenant_id))
    assert got.status_code == 200 and TOKEN not in got.text and got.json()["connected"] is True
    db.expire_all()
    row = db.get(AgentStoreConnection, org.tenant_id)
    assert row is not None and TOKEN not in row.credential_encrypted
    audits = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == org.tenant_id)).all()
    connected = [a for a in audits if a.action == "agent.store_connected"]
    assert len(connected) == 1
    assert connected[0].metadata_json["kind"] == "shopify"
    assert all(TOKEN not in json.dumps(a.metadata_json) for a in audits)
    # the default factory builds a Shopify connector with the decrypted token
    connector = store.connector_for(
        db, agent_settings(agent_store_encryption_keys=STORE_KEYS), org.tenant_id
    )
    assert isinstance(connector, ShopifyConnector)
    connector.search_products("")
    assert mock_store[-1].headers["X-Shopify-Access-Token"] == TOKEN
    # the test button: ok, then AUTH when the token is wrong
    test = admin.post(_url(org.tenant_id, "/test"), headers=csrf_headers(admin))
    assert test.status_code == 200 and test.json() == {"ok": True, "code": None}
    bad = {**SHOPIFY, "credential": "bad-token-value"}
    assert admin.put(_url(org.tenant_id), json=bad, headers=csrf_headers(admin)).status_code == 200
    test = admin.post(_url(org.tenant_id, "/test"), headers=csrf_headers(admin))
    assert test.json() == {"ok": False, "code": "AUTH"}
    assert "bad-token-value" not in test.text
    db.expire_all()
    row = db.get(AgentStoreConnection, org.tenant_id)
    assert row is not None and row.status == "error" and row.last_error_code == "AUTH"
    # an errored connection is not used by the agent
    assert (
        store.connector_for(
            db, agent_settings(agent_store_encryption_keys=STORE_KEYS), org.tenant_id
        )
        is None
    )  # noqa: E501


def test_audit_metadata_has_no_secret(store_app: FastAPI, db: Session) -> None:
    org = build_org(store_app, db, "Audit")
    _ready(store_app)
    owner = org.people["owner"].client
    custom_body = {
        "kind": "custom",
        "endpoint": "https://store.example.test/api/",
        "credential": CUSTOM_KEY,
    }
    response = owner.put(_url(org.tenant_id), json=custom_body, headers=csrf_headers(owner))
    assert response.status_code == 200, response.text
    assert response.json()["endpoint"] == "https://store.example.test/api"
    assert owner.delete(_url(org.tenant_id), headers=csrf_headers(owner)).status_code == 200
    db.expire_all()
    rows = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == org.tenant_id)).all()
    actions = {a.action for a in rows}
    assert {"agent.store_connected", "agent.store_disconnected"} <= actions
    for row in rows:
        assert CUSTOM_KEY not in json.dumps(row.metadata_json)
    assert db.get(AgentStoreConnection, org.tenant_id) is None
    assert owner.get(_url(org.tenant_id)).json() == {"connected": False}


def test_custom_connection_builds_signed_connector(
    store_app: FastAPI, db: Session, mock_store: list[httpx.Request]
) -> None:
    org = build_org(store_app, db, "Custom")
    _ready(store_app)
    owner = org.people["owner"].client
    body = {"kind": "custom", "endpoint": "https://store.example.test", "credential": CUSTOM_KEY}
    assert owner.put(_url(org.tenant_id), json=body, headers=csrf_headers(owner)).status_code == 200
    test = owner.post(_url(org.tenant_id, "/test"), headers=csrf_headers(owner))
    assert test.json() == {"ok": True, "code": None}
    assert mock_store[-1].headers["X-BM-Signature"].startswith("sha256=")
    connector = store.connector_for(
        db, agent_settings(agent_store_encryption_keys=STORE_KEYS), org.tenant_id
    )
    assert isinstance(connector, CustomStoreConnector)


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({**SHOPIFY, "endpoint": "evil.example.com"}, "VALIDATION_ERROR"),
        ({**SHOPIFY, "api_version": "latest"}, "VALIDATION_ERROR"),
        (
            {"kind": "custom", "endpoint": "http://store.example.test", "credential": CUSTOM_KEY},
            "STORE_URL_REFUSED",
        ),  # noqa: E501
        (
            {"kind": "custom", "endpoint": "https://inside.example.test", "credential": CUSTOM_KEY},
            "STORE_URL_REFUSED",
        ),  # noqa: E501
        (
            {"kind": "custom", "endpoint": "https://169.254.169.254", "credential": CUSTOM_KEY},
            "STORE_URL_REFUSED",
        ),  # noqa: E501
        (
            {"kind": "custom", "endpoint": "https://store.example.test", "credential": "short-key"},
            "VALIDATION_ERROR",
        ),  # noqa: E501
        ({**SHOPIFY, "kind": "magento"}, "VALIDATION_ERROR"),
        ({**SHOPIFY, "extra": 1}, "VALIDATION_ERROR"),
    ],
)
def test_validation(store_app: FastAPI, db: Session, body: dict[str, Any], code: str) -> None:
    org = build_org(store_app, db, "Valid")
    _ready(store_app)
    owner = org.people["owner"].client
    response = owner.put(_url(org.tenant_id), json=body, headers=csrf_headers(owner))
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code
    assert body["credential"] not in response.text
    assert db.get(AgentStoreConnection, org.tenant_id) is None


def test_roles_csrf_and_tenant_isolation(store_app: FastAPI, db: Session) -> None:
    org = build_org(store_app, db, "Alpha")
    other = build_org(store_app, db, "Beta")
    _ready(store_app)
    url = _url(org.tenant_id)
    for role in ("manager", "agent", "viewer"):
        client = org.people[role].client
        assert client.put(url, json=SHOPIFY, headers=csrf_headers(client)).status_code == 404
        assert client.delete(url, headers=csrf_headers(client)).status_code == 404
        assert (
            client.post(_url(org.tenant_id, "/test"), headers=csrf_headers(client)).status_code
            == 404
        )  # noqa: E501
    owner = org.people["owner"].client
    assert owner.put(url, json=SHOPIFY).status_code in (401, 403)  # no CSRF
    assert owner.put(url, json=SHOPIFY, headers=csrf_headers(owner)).status_code == 200
    stranger = other.people["owner"].client
    assert stranger.get(url).status_code == 404
    assert stranger.put(url, json=SHOPIFY, headers=csrf_headers(stranger)).status_code == 404
    assert stranger.delete(url, headers=csrf_headers(stranger)).status_code == 404
    assert (
        stranger.post(_url(org.tenant_id, "/test"), headers=csrf_headers(stranger)).status_code
        == 404
    )  # noqa: E501
    # the other tenant has no store and cannot reach this one through the factory
    settings = agent_settings(agent_store_encryption_keys=STORE_KEYS)
    assert store.connector_for(db, settings, other.tenant_id) is None
    assert store.connector_for(db, settings, org.tenant_id) is not None


def test_factory_without_keys_returns_none(store_app: FastAPI, db: Session) -> None:
    org = build_org(store_app, db, "Lost")
    _ready(store_app)
    owner = org.people["owner"].client
    assert (
        owner.put(_url(org.tenant_id), json=SHOPIFY, headers=csrf_headers(owner)).status_code == 200
    )  # noqa: E501
    assert store.connector_for(db, agent_settings(), org.tenant_id) is None
    other_keys = SecretStr(Fernet.generate_key().decode())
    assert (
        store.connector_for(
            db, agent_settings(agent_store_encryption_keys=other_keys), org.tenant_id
        )
        is None
    )  # noqa: E501
    # rotation: a new key first, the old key still decrypts
    rotated = SecretStr(f"{other_keys.get_secret_value()},{STORE_KEYS.get_secret_value()}")
    assert (
        store.connector_for(db, agent_settings(agent_store_encryption_keys=rotated), org.tenant_id)
        is not None
    )  # noqa: E501
