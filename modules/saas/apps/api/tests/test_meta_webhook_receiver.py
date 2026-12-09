"""GET/POST /api/meta/webhook (ported from Many `test_meta_webhooks.py`,
`test_meta_webhook_signatures.py`, `test_webhook_persistence.py` and the receive part of
`test_webhook_processing.py`; plus flag-off and routing checks)."""

import logging
import secrets
from collections.abc import Iterator
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import get_settings
from app.db.models import Job
from app.meta.webhooks import router as webhook_router
from app.meta.webhooks.models import MetaWebhookDelivery
from tests.conftest import build_test_settings
from tests.meta_webhook_helpers import (
    SECRET_A,
    SECRET_B,
    VERIFY_TOKEN,
    dumps,
    make_account,
    meta_settings,
    sign,
    wa_message,
)

URL = "/api/meta/webhook"


@pytest.fixture
def meta_client(app: FastAPI) -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = lambda: meta_settings()
    with TestClient(app) as client:
        yield client


def _post(client: TestClient, body: bytes, signature: str | None) -> Response:
    headers = {"Content-Type": "application/json"}
    if signature is not None:
        headers["X-Hub-Signature-256"] = signature
    response: Response = client.post(URL, content=body, headers=headers)
    return response


def _rows(db: OrmSession) -> list[MetaWebhookDelivery]:
    db.expire_all()
    return list(db.scalars(select(MetaWebhookDelivery).order_by(MetaWebhookDelivery.received_at)))


def _jobs(db: OrmSession) -> list[Job]:
    return list(db.scalars(select(Job).where(Job.type == "meta_webhook_process")))


# --- flag off ---


def test_flag_off_both_methods_answer_like_an_unknown_route(app: FastAPI, db: OrmSession) -> None:
    app.dependency_overrides[get_settings] = lambda: build_test_settings(
        meta_app_secrets=meta_settings().meta_app_secrets,
        meta_webhook_verify_token=meta_settings().meta_webhook_verify_token,
    )
    body = dumps(wa_message())
    with TestClient(app) as client:
        unknown = client.post("/api/meta/no-such-route", content=body)
        get = client.get(
            URL,
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": VERIFY_TOKEN,
                "hub.challenge": "c",
            },
        )
        post = _post(client, body, sign(body))
    assert unknown.status_code == 404
    for response in (get, post):
        assert response.status_code == 404
        assert response.json() == unknown.json()
    assert _rows(db) == []


# --- GET handshake ---


def test_get_returns_challenge_with_correct_token(meta_client: TestClient) -> None:
    response = meta_client.get(
        URL,
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": VERIFY_TOKEN,
            "hub.challenge": "c-123",
        },
    )
    assert response.status_code == 200
    assert response.text == "c-123"


@pytest.mark.parametrize(
    "params",
    [
        {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "c"},
        {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY_TOKEN, "hub.challenge": "c"},
        {"hub.mode": "subscribe", "hub.verify_token": "ünïcödé-tökén", "hub.challenge": "c"},
        {"hub.mode": "subscribe", "hub.challenge": "c"},
        {},
    ],
)
def test_get_refuses_wrong_or_missing_token(
    meta_client: TestClient, params: dict[str, str]
) -> None:
    response = meta_client.get(URL, params=params)
    assert response.status_code == 403
    assert response.text != "c"


def test_get_uses_constant_time_byte_comparison(
    meta_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[type, type]] = []
    original = secrets.compare_digest

    def compare(left: bytes, right: bytes) -> bool:
        calls.append((type(left), type(right)))
        return bool(original(left, right))

    monkeypatch.setattr("app.meta.webhooks.router.secrets.compare_digest", compare)
    response = meta_client.get(
        URL, params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "t"}
    )
    assert response.status_code == 403
    assert calls == [(bytes, bytes)]


# --- POST signature gate ---


@pytest.mark.parametrize("secret", [SECRET_A, SECRET_B])
def test_signed_with_any_configured_secret_is_stored(
    meta_client: TestClient, db: OrmSession, secret: str
) -> None:
    body = dumps(wa_message())
    response = _post(meta_client, body, sign(body, secret))
    assert response.status_code == 200
    assert response.json() == {"status": "received"}
    assert len(_rows(db)) == 1


@pytest.mark.parametrize("signature", [None, "sha256=invalid", "garbage", "SIGN-WRONG"])
def test_unsigned_or_wrong_signature_is_refused_and_not_stored(
    meta_client: TestClient, db: OrmSession, signature: str | None
) -> None:
    body = dumps(wa_message())
    if signature == "SIGN-WRONG":
        signature = sign(body, "not-either-secret")
    response = _post(meta_client, body, signature)
    assert response.status_code == 403
    assert _rows(db) == []
    assert _jobs(db) == []


def test_no_configured_secret_refuses_everything(app: FastAPI, db: OrmSession) -> None:
    app.dependency_overrides[get_settings] = lambda: meta_settings(meta_app_secrets=None)
    body = dumps(wa_message())
    with TestClient(app) as client:
        assert _post(client, body, sign(body)).status_code == 403
    assert _rows(db) == []


def test_body_over_the_cap_is_refused(meta_client: TestClient, db: OrmSession) -> None:
    body = b'{"object": "page", "pad": "' + b"x" * (webhook_router.MAX_BODY_BYTES + 1) + b'"}'
    assert _post(meta_client, body, sign(body)).status_code == 413
    assert _rows(db) == []


def test_signed_non_object_body_is_rejected_without_storing(
    meta_client: TestClient, db: OrmSession
) -> None:
    for body in (b"[]", b"not json"):
        assert _post(meta_client, body, sign(body)).status_code == 400
    assert _rows(db) == []


def test_ip_rate_limit(meta_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhook_router, "IP_LIMIT", 2)
    body = dumps({"object": "page", "entry": []})
    statuses = [_post(meta_client, body, None).status_code for _ in range(3)]
    assert statuses == [403, 403, 429]


# --- store, dedupe, route ---


def test_duplicate_delivery_is_stored_once(meta_client: TestClient, db: OrmSession) -> None:
    account = make_account(db)
    body = dumps(wa_message())
    first = _post(meta_client, body, sign(body))
    second = _post(meta_client, body, sign(body))
    assert first.json() == {"status": "received"}
    assert second.json() == {"status": "duplicate"}
    rows = _rows(db)
    assert len(rows) == 1
    assert len(_jobs(db)) == 1
    assert rows[0].tenant_id == account.tenant_id and rows[0].status == "received"
    # The stored key is opaque: no wamid, no text.
    assert rows[0].event_key.startswith("sha256:v1:") and "wamid" not in rows[0].event_key


def test_same_change_in_a_different_delivery_is_deduplicated(
    meta_client: TestClient, db: OrmSession
) -> None:
    make_account(db)
    one = dumps(wa_message(wamid="wamid.same"))
    payload = wa_message(wamid="wamid.same")
    payload["entry"][0]["time"] = 99  # a different body carrying the same message
    two = dumps(payload)
    assert _post(meta_client, one, sign(one)).json() == {"status": "received"}
    assert _post(meta_client, two, sign(two)).json() == {"status": "duplicate"}
    assert len(_rows(db)) == 1


def test_routed_change_is_enqueued_for_its_tenant(meta_client: TestClient, db: OrmSession) -> None:
    account = make_account(db)
    body = dumps(wa_message())
    _post(meta_client, body, sign(body))
    (job,) = _jobs(db)
    (row,) = _rows(db)
    assert job.tenant_id == account.tenant_id and job.bot_id is None
    assert job.payload == {"delivery_ids": [str(row.id)]}
    assert row.account_id == account.id and row.platform == "whatsapp" and row.kind == "message"


@pytest.mark.parametrize("variant", ["unknown", "delegated", "disconnected"])
def test_unknown_or_non_native_account_is_stored_unrouted_and_not_enqueued(
    meta_client: TestClient, db: OrmSession, variant: str
) -> None:
    if variant == "delegated":
        make_account(db, mode="delegated")
    elif variant == "disconnected":
        make_account(db, status="disconnected")
    body = dumps(wa_message())
    assert _post(meta_client, body, sign(body)).json() == {"status": "received"}
    (row,) = _rows(db)
    assert row.status == "unrouted" and row.tenant_id is None
    assert _jobs(db) == []


def test_delivery_without_supported_changes_is_recorded_once(
    meta_client: TestClient, db: OrmSession
) -> None:
    body = dumps({"object": "something_else", "entry": [{"id": "1"}]})
    assert _post(meta_client, body, sign(body)).json() == {"status": "received"}
    assert _post(meta_client, body, sign(body)).json() == {"status": "duplicate"}
    (row,) = _rows(db)
    assert (row.kind, row.status, row.platform, row.payload) == ("delivery", "ignored", None, None)
    assert row.object == "something_else"
    assert _jobs(db) == []


def test_mixed_delivery_routes_each_change_to_its_own_tenant(
    meta_client: TestClient, db: OrmSession
) -> None:
    tenant_a = make_account(db, external_id="phone-a")
    tenant_b = make_account(db, external_id="phone-b")
    payload = wa_message(phone_number_id="phone-a", wamid="wamid.a")
    payload["entry"].append(wa_message(phone_number_id="phone-b", wamid="wamid.b")["entry"][0])
    body = dumps(payload)
    _post(meta_client, body, sign(body))
    jobs = {job.tenant_id: job for job in _jobs(db)}
    assert set(jobs) == {tenant_a.tenant_id, tenant_b.tenant_id}
    rows = {row.id: row for row in _rows(db)}
    for tenant_id, job in jobs.items():
        ids = job.payload["delivery_ids"]
        assert isinstance(ids, list) and len(ids) == 1
        row_id = str(ids[0])
        assert rows[UUID(row_id)].tenant_id == tenant_id


def test_receiver_logs_no_body_phone_or_secret(
    meta_client: TestClient, db: OrmSession, caplog: pytest.LogCaptureFixture
) -> None:
    make_account(db)
    body = dumps(wa_message())
    with caplog.at_level(logging.DEBUG):
        _post(meta_client, body, sign(body))
        _post(meta_client, body, sign(body, "wrong"))
    for secret_or_private in ("PRIVATE-BODY", "15550001111", SECRET_A, SECRET_B, VERIFY_TOKEN):
        assert secret_or_private not in caplog.text
    assert db.scalar(select(func.count()).select_from(MetaWebhookDelivery)) == 1
