"""Phase B5: provider-neutral billing webhook receiver skeleton (flag off 404, idempotent)."""

import hashlib
import hmac
import json
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import BillingEvent
from tests.conftest import build_test_settings

URL = "/api/billing/webhook/{provider}"
SECRET = "billing-test-secret"


def _post(
    client: TestClient, url: str, body: Any, *, sign: bool = True, raw: bytes | None = None
) -> Any:
    content = raw if raw is not None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if sign:
        digest = hmac.new(SECRET.encode(), content, hashlib.sha256).hexdigest()
        headers["X-Billing-Signature"] = f"sha256={digest}"
    return client.post(url, content=content, headers=headers)


def _settings(app: FastAPI, **overrides: Any) -> None:
    overrides.setdefault("billing_webhook_secret", SecretStr(SECRET))
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def _count(db: Session) -> int:
    db.expire_all()
    return int(db.scalar(select(func.count()).select_from(BillingEvent)) or 0)


def test_flag_off_answers_404_and_stores_nothing(app: FastAPI, db: Session) -> None:
    client = TestClient(app)
    try:
        # Default settings: receiver off, whatever the provider list says.
        response = _post(client, URL.format(provider="testpay"), {"id": "evt_1"})
        assert response.status_code == 404 and response.json() == {"detail": "Not Found"}
        _settings(app, billing_webhook_enabled=False, billing_webhook_providers="testpay")
        assert _post(client, URL.format(provider="testpay"), {"id": "e"}).status_code == 404
        # On, but the provider is not listed (empty list accepts none).
        _settings(app, billing_webhook_enabled=True)
        assert _post(client, URL.format(provider="testpay"), {"id": "e"}).status_code == 404
        _settings(app, billing_webhook_enabled=True, billing_webhook_providers="testpay")
        assert _post(client, URL.format(provider="other"), {"id": "e"}).status_code == 404
        assert _count(db) == 0
    finally:
        client.close()


def test_events_are_stored_once_per_provider(app: FastAPI, db: Session) -> None:
    _settings(app, billing_webhook_enabled=True, billing_webhook_providers="testpay, altpay")
    client = TestClient(app)
    try:
        event = {"id": "evt_123", "type": "subscription.updated", "data": {"x": 1}}
        first = _post(client, URL.format(provider="testpay"), event)
        assert first.status_code == 200 and first.json() == {"status": "received"}
        again = _post(client, URL.format(provider="testpay"), event)
        assert again.status_code == 200 and again.json() == {"status": "duplicate"}
        # Provider name is case-insensitive; still the same event.
        upper = _post(client, URL.format(provider="TestPay"), event)
        assert upper.json() == {"status": "duplicate"}
        # Same event id from another provider is a different event.
        other = _post(client, URL.format(provider="altpay"), event)
        assert other.json() == {"status": "received"}
        assert _count(db) == 2
        row = db.scalar(select(BillingEvent).where(BillingEvent.provider == "testpay"))
        assert row is not None
        assert row.external_event_id == "evt_123"
        assert row.event_type == "subscription.updated"
        assert row.status == "received" and row.tenant_id is None and row.processed_at is None
        assert row.payload == event
    finally:
        client.close()


def test_invalid_bodies_are_refused_without_storing(app: FastAPI, db: Session) -> None:
    _settings(app, billing_webhook_enabled=True, billing_webhook_providers="testpay")
    client = TestClient(app)
    url = URL.format(provider="testpay")
    try:
        assert _post(client, url, None, raw=b"not json").status_code == 400
        assert _post(client, url, [1, 2]).status_code == 422
        assert _post(client, url, {"type": "x"}).status_code == 422
        assert _post(client, url, {"id": ""}).status_code == 422
        assert _post(client, url, {"id": "e", "type": 5}).status_code == 422
        big = json.dumps({"id": "big", "pad": "x" * 70_000}).encode()
        assert _post(client, url, None, raw=big).status_code == 413
        assert _count(db) == 0
    finally:
        client.close()


def test_unsigned_or_wrongly_signed_events_are_refused(app: FastAPI, db: Session) -> None:
    _settings(app, billing_webhook_enabled=True, billing_webhook_providers="testpay")
    client = TestClient(app)
    url = URL.format(provider="testpay")
    try:
        event = {"id": "evt_squat", "type": "invoice.paid"}
        assert _post(client, url, event, sign=False).status_code == 403
        body = json.dumps(event).encode()
        bad = {"Content-Type": "application/json", "X-Billing-Signature": "sha256=" + "0" * 64}
        assert client.post(url, content=body, headers=bad).status_code == 403
        # No secret configured: every event is refused, signed or not.
        _settings(
            app,
            billing_webhook_enabled=True,
            billing_webhook_providers="testpay",
            billing_webhook_secret=None,
        )
        assert _post(client, url, event).status_code == 403
        assert _count(db) == 0
        # The genuine event is still accepted later (nothing was squatted).
        _settings(app, billing_webhook_enabled=True, billing_webhook_providers="testpay")
        assert _post(client, url, event).json() == {"status": "received"}
    finally:
        client.close()
