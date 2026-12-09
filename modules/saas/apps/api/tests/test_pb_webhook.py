"""Phase B5: provider-neutral billing webhook receiver skeleton (flag off 404, idempotent)."""

import json
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import BillingEvent
from tests.conftest import build_test_settings

URL = "/api/billing/webhook/{provider}"


def _settings(app: FastAPI, **overrides: Any) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(**overrides)


def _count(db: Session) -> int:
    db.expire_all()
    return int(db.scalar(select(func.count()).select_from(BillingEvent)) or 0)


def test_flag_off_answers_404_and_stores_nothing(app: FastAPI, db: Session) -> None:
    client = TestClient(app)
    try:
        # Default settings: receiver off, whatever the provider list says.
        response = client.post(URL.format(provider="testpay"), json={"id": "evt_1"})
        assert response.status_code == 404 and response.json() == {"detail": "Not Found"}
        _settings(app, billing_webhook_enabled=False, billing_webhook_providers="testpay")
        assert client.post(URL.format(provider="testpay"), json={"id": "e"}).status_code == 404
        # On, but the provider is not listed (empty list accepts none).
        _settings(app, billing_webhook_enabled=True)
        assert client.post(URL.format(provider="testpay"), json={"id": "e"}).status_code == 404
        _settings(app, billing_webhook_enabled=True, billing_webhook_providers="testpay")
        assert client.post(URL.format(provider="other"), json={"id": "e"}).status_code == 404
        assert _count(db) == 0
    finally:
        client.close()


def test_events_are_stored_once_per_provider(app: FastAPI, db: Session) -> None:
    _settings(app, billing_webhook_enabled=True, billing_webhook_providers="testpay, altpay")
    client = TestClient(app)
    try:
        event = {"id": "evt_123", "type": "subscription.updated", "data": {"x": 1}}
        first = client.post(URL.format(provider="testpay"), json=event)
        assert first.status_code == 200 and first.json() == {"status": "received"}
        again = client.post(URL.format(provider="testpay"), json=event)
        assert again.status_code == 200 and again.json() == {"status": "duplicate"}
        # Provider name is case-insensitive; still the same event.
        upper = client.post(URL.format(provider="TestPay"), json=event)
        assert upper.json() == {"status": "duplicate"}
        # Same event id from another provider is a different event.
        other = client.post(URL.format(provider="altpay"), json=event)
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
        headers = {"Content-Type": "application/json"}
        assert client.post(url, content=b"not json", headers=headers).status_code == 400
        assert client.post(url, json=[1, 2]).status_code == 422
        assert client.post(url, json={"type": "x"}).status_code == 422
        assert client.post(url, json={"id": ""}).status_code == 422
        assert client.post(url, json={"id": "e", "type": 5}).status_code == 422
        big = json.dumps({"id": "big", "pad": "x" * 70_000}).encode()
        assert client.post(url, content=big, headers=headers).status_code == 413
        assert _count(db) == 0
    finally:
        client.close()
