"""Phase D4c: Meta deauthorize and data-deletion callbacks.

Ported from Many `backend/tests/test_meta_compliance.py` (signed_request checks, verified-grant
revocation only, no identity oracle, durable idempotent receipts without personal data, replay
never revokes a newer grant) plus Business Mind cases: flag off answers 404, tenant isolation,
per-tenant deletion jobs, secret rotation and the status receipt.
"""

import base64
import hashlib
import hmac
import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import AuditEvent, ChannelConnection, ChannelCredential, Job, MetaChannelAccount
from app.meta import jobs as meta_jobs
from app.meta.compliance import service
from app.meta.compliance.models import MetaComplianceRequest, MetaGrant
from app.meta.compliance.signed_request import InvalidSignedRequest, verify_signed_request
from app.meta.credentials import decrypt_token, store_credential
from tests.conftest import build_test_settings
from tests.helpers import make_bot, seeded_tenant

SECRETS = ("old-app-secret", "new-app-secret")
KEY = Fernet.generate_key().decode("ascii")
SUBJECT = "12345678901"


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "meta_native_enabled": True,
        "meta_app_id": "424242",
        "meta_app_secrets": SecretStr(",".join(SECRETS)),
        "meta_token_encryption_keys": SecretStr(KEY),
        "meta_public_base_url": "https://api.example.test",
    }
    values.update(overrides)
    return build_test_settings(**values)


ON = _settings()


@pytest.fixture
def on_client(app: FastAPI) -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = lambda: ON
    with TestClient(app) as test_client:
        yield test_client


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _signed(
    subject: str = SUBJECT,
    *,
    payload: Any = None,
    secret: str = SECRETS[0],
    raw: bytes | None = None,
) -> str:
    if raw is None:
        body = (
            payload
            if payload is not None
            else {
                "algorithm": "HMAC-SHA256",
                "user_id": subject,
                "issued_at": 1_700_000_000,
            }
        )
        raw = json.dumps(body, separators=(",", ":")).encode()
    encoded = _b64(raw)
    signature = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest()
    return _b64(signature) + "." + encoded


def _tenant(app: FastAPI, db: Session) -> tuple[UUID, UUID]:
    users = seeded_tenant(app, db, prefix=f"mc-{uuid4().hex[:8]}")
    bot = make_bot(users)
    users.cleanup()
    return users.tenant_id, UUID(bot["id"])


def _channel(
    db: Session, tenant: tuple[UUID, UUID], external_id: str, platform: str = "facebook"
) -> MetaChannelAccount:
    tenant_id, bot_id = tenant
    connection = ChannelConnection(
        tenant_id=tenant_id,
        bot_id=bot_id,
        channel={"facebook": "messenger"}.get(platform, platform),
        display_name="Native",
        mode="native",
        status="active",
        ai_enabled=True,
        secret_key_version=1,
        health_status="unknown",
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=tenant_id,
        connection_id=connection.id,
        platform=platform,
        external_id=external_id,
        display_name="Page",
        status="connected",
    )
    db.add(account)
    store_credential(
        db,
        tenant_id=tenant_id,
        connection_id=connection.id,
        kind="page_token",
        token="synthetic-test-token",
        key_value=ON.meta_token_encryption_keys,
    )
    db.commit()
    return account


def _grant(db: Session, account: MetaChannelAccount, subject: str = SUBJECT, **kw: Any) -> None:
    service.save_grant(
        db,
        tenant_id=account.tenant_id,
        connection_id=account.connection_id,
        platform=account.platform,
        subject=subject,
        settings=ON,
        **kw,
    )
    db.commit()


def _count(db: Session, model: Any, *where: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def _creds(db: Session, account: MetaChannelAccount) -> int:
    return _count(db, ChannelCredential, ChannelCredential.connection_id == account.connection_id)


def _status(db: Session, account: MetaChannelAccount) -> str | None:
    return db.scalar(select(MetaChannelAccount.status).where(MetaChannelAccount.id == account.id))


def _post(client: TestClient, path: str, value: str) -> Any:
    return client.post(f"/api/meta/compliance/{path}", data={"signed_request": value})


def _run_jobs(db: Session) -> int:
    jobs = list(db.scalars(select(Job).where(Job.type == service.DELETE_JOB)))
    for job in jobs:
        assert meta_jobs.run_meta_job(db, job, ON) is None
        db.commit()
    return len(jobs)


# --- signed_request verification -------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "x", "..", "a.b", "a.b.c", "?.abc", "a" * 17000, 7])
def test_malformed_signed_request_rejected(value: Any) -> None:
    with pytest.raises(InvalidSignedRequest):
        verify_signed_request(value, SECRETS)


@pytest.mark.parametrize(
    "payload",
    [
        [],
        None,
        {"algorithm": "none", "user_id": "123"},
        {"user_id": "123"},
        {"algorithm": "HMAC-SHA256", "user_id": 123},
        {"algorithm": "HMAC-SHA256", "user_id": "page:123"},
        {"algorithm": "HMAC-SHA256", "user_id": "123", "issued_at": True},
        {"algorithm": "HMAC-SHA256", "user_id": "123", "issued_at": -1},
    ],
)
def test_authenticated_invalid_payload_rejected(payload: Any) -> None:
    value = _signed(raw=json.dumps(payload).encode())
    with pytest.raises(InvalidSignedRequest):
        verify_signed_request(value, SECRETS)


def test_duplicate_json_keys_rejected() -> None:
    value = _signed(raw=b'{"algorithm":"HMAC-SHA256","user_id":"123","user_id":"456"}')
    with pytest.raises(InvalidSignedRequest):
        verify_signed_request(value, SECRETS)


def test_every_configured_secret_verifies_and_others_do_not() -> None:
    assert verify_signed_request(_signed(secret=SECRETS[0]), SECRETS) == SUBJECT
    assert verify_signed_request(_signed(secret=SECRETS[1]), SECRETS) == SUBJECT
    with pytest.raises(InvalidSignedRequest):
        verify_signed_request(_signed(secret="forged"), SECRETS)
    with pytest.raises(InvalidSignedRequest):
        verify_signed_request(_signed(), ())


# --- flag ------------------------------------------------------------------------------------


def test_flag_off_answers_like_an_unknown_route(client: TestClient, db: Session) -> None:
    unknown = client.post("/api/meta/compliance/unknown-route", data={"signed_request": "x"})
    for path in ("deauthorize", "data-deletion"):
        response = _post(client, path, _signed())
        assert response.status_code == 404
        assert response.json() == unknown.json()
    status = client.get("/api/meta/compliance/status/" + "a" * 43)
    assert status.status_code == 404 and status.json() == unknown.json()
    assert _count(db, MetaComplianceRequest) == 0


# --- deauthorize -----------------------------------------------------------------------------


def test_deauthorize_revokes_only_the_verified_grant(
    app: FastAPI, db: Session, on_client: TestClient
) -> None:
    tenant_a, tenant_b = _tenant(app, db), _tenant(app, db)
    granted = _channel(db, tenant_a, "page-a")
    other_subject = _channel(db, tenant_b, "page-b")
    # An asset id equal to the callback subject never infers an authorization.
    look_alike = _channel(db, tenant_b, SUBJECT)
    _grant(db, granted)
    _grant(db, other_subject, subject="999")
    for _ in range(2):
        response = _post(on_client, "deauthorize", _signed())
        assert response.status_code == 200 and response.json() == {"status": "received"}
        assert response.headers["cache-control"] == "no-store"
    db.expire_all()
    assert _status(db, granted) == "disconnected" and _creds(db, granted) == 0
    for untouched in (other_subject, look_alike):
        assert _status(db, untouched) == "connected" and _creds(db, untouched) == 1
    row = db.scalars(select(MetaComplianceRequest)).one()
    assert row.kind == "deauthorize" and row.status == "completed"
    assert SUBJECT not in row.subject_digest
    actions = {
        (event.action, event.tenant_id)
        for event in db.scalars(
            select(AuditEvent).where(AuditEvent.action.like("meta.compliance%"))
        )
    }
    assert actions == {
        ("meta.compliance.received", None),
        ("meta.compliance.revoked", tenant_a[0]),
    }


def test_unresolved_namespace_grant_is_not_acted_on(
    app: FastAPI, db: Session, on_client: TestClient
) -> None:
    account = _channel(db, _tenant(app, db), "pnid-1", platform="whatsapp")
    _grant(db, account, subject_namespace="unresolved")
    assert _post(on_client, "deauthorize", _signed()).status_code == 200
    db.expire_all()
    assert _status(db, account) == "connected" and _creds(db, account) == 1


@pytest.mark.parametrize(
    ("content", "headers", "expected"),
    [
        (
            "signed_request=" + "x" * 18000,
            {"Content-Type": "application/x-www-form-urlencoded"},
            413,
        ),
        (
            "signed_request=a&signed_request=b",
            {"Content-Type": "application/x-www-form-urlencoded"},
            403,
        ),
        ("other=1", {"Content-Type": "application/x-www-form-urlencoded"}, 403),
        ("", {"Content-Type": "application/x-www-form-urlencoded"}, 403),
        (json.dumps({"signed_request": "a.b"}), {"Content-Type": "application/json"}, 403),
    ],
)
def test_malformed_callback_bodies_change_nothing(
    app: FastAPI,
    db: Session,
    on_client: TestClient,
    content: str,
    headers: dict[str, str],
    expected: int,
) -> None:
    account = _channel(db, _tenant(app, db), "page-a")
    _grant(db, account)
    for path in ("deauthorize", "data-deletion"):
        response = on_client.post(f"/api/meta/compliance/{path}", content=content, headers=headers)
        assert response.status_code == expected
    db.expire_all()
    assert _count(db, MetaComplianceRequest) == 0
    assert _status(db, account) == "connected" and _creds(db, account) == 1


def test_forged_signature_has_no_side_effects_or_identity_oracle(
    app: FastAPI, db: Session, on_client: TestClient
) -> None:
    account = _channel(db, _tenant(app, db), "page-a")
    _grant(db, account)
    forged = _post(on_client, "deauthorize", _signed(secret="wrong"))
    unknown_subject = _post(on_client, "data-deletion", _signed("777", secret="wrong"))
    bad_alg = _post(
        on_client, "deauthorize", _signed(payload={"algorithm": "none", "user_id": SUBJECT})
    )
    for response in (forged, unknown_subject, bad_alg):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "INVALID_CALLBACK"
    db.expire_all()
    assert _count(db, MetaComplianceRequest) == 0 and _count(db, Job) == 0
    assert _status(db, account) == "connected" and _creds(db, account) == 1


def test_grant_cannot_point_at_another_tenants_connection(app: FastAPI, db: Session) -> None:
    tenant_a, tenant_b = _tenant(app, db), _tenant(app, db)
    b_account = _channel(db, tenant_b, "page-b")
    with pytest.raises(ValueError):
        service.save_grant(
            db,
            tenant_id=tenant_a[0],
            connection_id=b_account.connection_id,
            platform="facebook",
            subject=SUBJECT,
            settings=ON,
        )
    db.rollback()
    db.add(
        MetaGrant(
            tenant_id=tenant_a[0],
            connection_id=b_account.connection_id,
            platform="facebook",
            app_id=ON.meta_app_id,
            subject_digest=service.subject_digest(ON.meta_app_id, SUBJECT),
            subject_namespace="app_user",
            subject_ciphertext="synthetic",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert _count(db, MetaGrant) == 0


def test_save_grant_validates_and_encrypts(app: FastAPI, db: Session) -> None:
    account = _channel(db, _tenant(app, db), "page-a")
    base = {
        "tenant_id": account.tenant_id,
        "connection_id": account.connection_id,
        "settings": ON,
    }
    for bad in (
        {"platform": "facebook", "subject": "not-numeric"},
        {"platform": "whatsapp", "subject": SUBJECT},  # channel is messenger
        {"platform": "facebook", "subject": SUBJECT, "provider_context": {"token": "1"}},
        {"platform": "facebook", "subject": SUBJECT, "provider_context": {"page_id": "x"}},
    ):
        with pytest.raises(ValueError):
            service.save_grant(db, **base, **bad)
    grant = service.save_grant(
        db, **base, platform="facebook", subject=SUBJECT, provider_context={"page_id": "55"}
    )
    db.commit()
    assert SUBJECT not in grant.subject_ciphertext and SUBJECT not in grant.subject_digest
    assert decrypt_token(grant.subject_ciphertext, ON.meta_token_encryption_keys) == SUBJECT
    assert grant.provider_context_ciphertext is not None
    context = decrypt_token(grant.provider_context_ciphertext, ON.meta_token_encryption_keys)
    assert json.loads(context) == {"page_id": "55"}
    # Re-verification replaces the single grant of the connection.
    _grant(db, account, subject="31337")
    assert _count(db, MetaGrant) == 1


# --- data deletion ---------------------------------------------------------------------------


def test_deletion_receipt_is_idempotent_and_job_removes_the_subjects_data(
    app: FastAPI, db: Session, on_client: TestClient
) -> None:
    tenant_a, tenant_b = _tenant(app, db), _tenant(app, db)
    a_account = _channel(db, tenant_a, "page-a")
    b_account = _channel(db, tenant_b, "page-b")
    unrelated = _channel(db, tenant_b, "page-c")
    _grant(db, a_account)
    _grant(db, b_account)  # the same person connected a page in two organizations
    _grant(db, unrelated, subject="999")
    value = _signed()
    first = _post(on_client, "data-deletion", value)
    second = _post(on_client, "data-deletion", value)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    code = first.json()["confirmation_code"]
    assert len(code) == 43
    assert first.json()["url"] == f"https://api.example.test/api/meta/compliance/status/{code}"
    assert SUBJECT not in first.text
    db.expire_all()
    # Revoked at once, one job per tenant, enqueued once.
    assert _status(db, a_account) == _status(db, b_account) == "disconnected"
    assert _count(db, Job, Job.type == service.DELETE_JOB) == 2
    page = on_client.get(f"/api/meta/compliance/status/{code}")
    assert page.status_code == 200 and "in progress" in page.text
    assert SUBJECT not in page.text and page.headers["referrer-policy"] == "no-referrer"

    assert _run_jobs(db) == 2
    db.expire_all()
    for gone in (a_account, b_account):
        assert _count(db, MetaChannelAccount, MetaChannelAccount.id == gone.id) == 0
        assert _creds(db, gone) == 0
        assert _count(db, MetaGrant, MetaGrant.connection_id == gone.connection_id) == 0
        # The organization's connection itself stays (it is tenant configuration).
        assert db.get(ChannelConnection, gone.connection_id) is not None
    assert _status(db, unrelated) == "connected" and _creds(db, unrelated) == 1
    row = db.scalars(select(MetaComplianceRequest)).one()
    assert row.status == "completed" and row.completed_at is not None
    page = on_client.get(f"/api/meta/compliance/status/{code}")
    assert "Deletion completed" in page.text and SUBJECT not in page.text
    # A re-run of the same jobs changes nothing and still succeeds.
    assert _run_jobs(db) == 2
    assert _count(db, MetaChannelAccount) == 1


def test_deletion_waits_for_every_tenant_and_spares_a_newer_grant(
    app: FastAPI, db: Session, on_client: TestClient
) -> None:
    tenant_a, tenant_b = _tenant(app, db), _tenant(app, db)
    a_account = _channel(db, tenant_a, "page-a")
    b_account = _channel(db, tenant_b, "page-b")
    _grant(db, a_account)
    _grant(db, b_account)
    assert _post(on_client, "data-deletion", _signed()).status_code == 200
    # Tenant A reconnects after the callback: a new consent, not covered by the old request.
    store_credential(
        db,
        tenant_id=a_account.tenant_id,
        connection_id=a_account.connection_id,
        kind="page_token",
        token="synthetic-new-token",
        key_value=ON.meta_token_encryption_keys,
    )
    _grant(db, a_account)
    jobs = {
        job.tenant_id: job for job in db.scalars(select(Job).where(Job.type == service.DELETE_JOB))
    }
    assert meta_jobs.run_meta_job(db, jobs[tenant_a[0]], ON) is None
    db.commit()
    db.expire_all()
    assert _count(db, MetaGrant, MetaGrant.connection_id == a_account.connection_id) == 1
    assert _creds(db, a_account) == 1
    assert db.scalars(select(MetaComplianceRequest)).one().status == "received"
    assert meta_jobs.run_meta_job(db, jobs[tenant_b[0]], ON) is None
    db.commit()
    db.expire_all()
    assert _count(db, MetaGrant, MetaGrant.connection_id == b_account.connection_id) == 0
    assert db.scalars(select(MetaComplianceRequest)).one().status == "completed"
    # Replaying the old callback never revokes the newer grant.
    assert _post(on_client, "deauthorize", _signed()).status_code == 200
    assert _post(on_client, "data-deletion", _signed()).status_code == 200
    db.expire_all()
    assert _creds(db, a_account) == 1


def test_deletion_without_any_grant_completes_at_once(db: Session, on_client: TestClient) -> None:
    response = _post(on_client, "data-deletion", _signed("555"))
    assert response.status_code == 200
    page = on_client.get(response.json()["url"].replace("https://api.example.test", ""))
    assert "Deletion completed" in page.text
    assert _count(db, Job) == 0


def test_status_page_refuses_unknown_and_deauthorize_codes(
    db: Session, on_client: TestClient
) -> None:
    assert on_client.get("/api/meta/compliance/status/invalid").status_code == 404
    assert on_client.get("/api/meta/compliance/status/" + "a" * 43).status_code == 404
    assert _post(on_client, "deauthorize", _signed()).status_code == 200
    code = db.scalars(select(MetaComplianceRequest.confirmation_code)).one()
    assert on_client.get(f"/api/meta/compliance/status/{code}").status_code == 404


def test_deletion_needs_a_valid_public_base_url(app: FastAPI, db: Session) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(meta_public_base_url="")
    with TestClient(app) as test_client:
        assert _post(test_client, "data-deletion", _signed()).status_code == 503
    assert _count(db, MetaComplianceRequest) == 0
