"""One-step "connect to SaaS" for channel connections. A fake Many answers; no network is used.

Covers: flag off (404), staff only, CSRF, Facebook/WhatsApp only, the call Many receives, the
secret stored encrypted and never returned or logged, and rollback when Many refuses or is down.
Synthetic data only.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.channels.secrets import decrypt_secret
from app.core.config import get_settings
from app.db.models import AuditEvent, ChannelConnection, Tenant
from app.identity import many_proxy
from tests.conftest import csrf_headers
from tests.helpers import make_bot, seeded_tenant
from tests.test_sso_issue import sso_settings

PUBLIC_URL = "https://api.example.test"
MANY_URL = "http://many.test"


def proxy_settings(**overrides: Any) -> Any:
    values: dict[str, Any] = {
        "identity_v2_enabled": True,
        "many_proxy_enabled": True,
        "many_api_base_url": MANY_URL,
    }
    values.update(overrides)
    return sso_settings(**values)


@dataclass
class FakeMany:
    calls: list[dict[str, Any]] = field(default_factory=list)
    exchanges: int = 0
    plan: list[Any] = field(default_factory=list)

    def __call__(
        self,
        settings: Any,
        method: str,
        path_and_query: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> many_proxy.ManyResponse:
        self.calls.append(
            {"method": method, "path": path_and_query, "headers": headers, "body": body}
        )
        if path_and_query == "/auth/sso/exchange":
            self.exchanges += 1
            payload = {"access_token": f"many-token-{self.exchanges}", "expires_in": 600}
            return many_proxy.ManyResponse(
                200, {"content-type": "application/json"}, json.dumps(payload).encode()
            )
        if self.plan:
            item = self.plan.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return many_proxy.ManyResponse(200, {"content-type": "application/json"}, b'{"ok":true}')

    @property
    def forwarded(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["path"] != "/auth/sso/exchange"]


@pytest.fixture
def many(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMany]:
    fake = FakeMany()
    monkeypatch.setattr(many_proxy, "send_to_many", fake)
    many_proxy.clear_token_cache()
    yield fake
    many_proxy.clear_token_cache()


def _configure(app: FastAPI, **overrides: Any) -> str:
    key = Fernet.generate_key().decode("ascii")
    values: dict[str, Any] = {
        "identity_v2_enabled": True,
        "channel_secret_encryption_keys": SecretStr(key),
        "environment": "test",
        "channel_auto_delegate_enabled": True,
        "channel_saas_public_url": PUBLIC_URL,
    }
    values.update(overrides)
    app.dependency_overrides[get_settings] = lambda: proxy_settings(**values)
    return key


def _setup(app: FastAPI, db: Session, *, channel: str = "whatsapp", ref: str | None = "wa-001"):
    users = seeded_tenant(app, db, prefix=f"deleg-{uuid4().hex[:6]}", plan_label="business")
    bot = make_bot(users)
    workspace = uuid4()
    db.execute(
        update(Tenant).where(Tenant.id == users.tenant_id).values(many_workspace_id=workspace)
    )
    db.commit()
    key = _configure(app)
    staff = users.as_user("staff")
    payload: dict[str, Any] = {
        "tenant_id": str(users.tenant_id),
        "bot_id": bot["id"],
        "channel": channel,
        "display_name": "Support",
        "many_base_url": "https://many.example.test",
    }
    if ref is not None:
        payload["many_channel_ref"] = ref
    created = staff.post(
        "/api/v1/platform/channel-connections", json=payload, headers=csrf_headers(staff)
    )
    assert created.status_code == 201, created.text
    return users, UUID(created.json()["id"]), created.json()["secret"], key, workspace


def _connect(client: Any, connection_id: UUID, *, csrf: bool = True) -> Any:
    headers = csrf_headers(client) if csrf else {}
    return client.post(
        f"/api/v1/platform/channel-connections/{connection_id}/connect-delegation",
        headers=headers,
    )


def _row(db: Session, connection_id: UUID) -> ChannelConnection:
    db.expire_all()
    row = db.get(ChannelConnection, connection_id)
    assert row is not None
    return row


def test_flag_off_answers_like_an_unknown_route(app: FastAPI, db: Session, many: FakeMany) -> None:
    users, connection_id, _secret, _key, _ws = _setup(app, db)
    _configure(app, channel_auto_delegate_enabled=False)
    response = _connect(users.as_user("staff"), connection_id)
    assert response.status_code == 404 and response.json() == {"detail": "Not Found"}
    assert many.calls == []


def test_success_sends_secret_to_many_and_stores_it_encrypted(
    app: FastAPI, db: Session, many: FakeMany, caplog: pytest.LogCaptureFixture
) -> None:
    users, connection_id, first_secret, key, workspace = _setup(app, db)
    caplog.set_level(logging.DEBUG)
    response = _connect(users.as_user("staff"), connection_id)
    assert response.status_code == 200, response.text
    assert response.json()["delegation"] == "enabled"

    assert len(many.forwarded) == 1
    call = many.forwarded[0]
    assert call["method"] == "PATCH"
    assert call["path"] == "/whatsapp/accounts/wa-001/saas-delegation"
    assert call["headers"]["x-workspace-id"] == str(workspace)
    sent = json.loads(call["body"])
    assert sent["saas_connection_id"] == str(connection_id)
    assert sent["saas_base_url"] == PUBLIC_URL
    assert sent["saas_delegation_enabled"] is True
    new_secret = sent["secret"]
    assert len(new_secret) >= 32 and new_secret != first_secret

    row = _row(db, connection_id)
    assert row.secret_key_version == 2
    assert decrypt_secret(row.secret_ciphertext, SecretStr(key)) == new_secret
    assert row.prev_secret_ciphertext is not None  # the old secret stays valid for the grace window

    assert new_secret not in response.text
    assert new_secret not in caplog.text
    events = db.scalars(
        select(AuditEvent).where(AuditEvent.action == "channel_connection.delegation_connected")
    ).all()
    assert len(events) == 1


@pytest.mark.parametrize(
    "plan",
    [
        [many_proxy.ManyUnavailable("down")],
        [many_proxy.ManyResponse(502, {}, b"")],
        [many_proxy.ManyResponse(422, {"content-type": "application/json"}, b'{"detail":"x"}')],
    ],
)
def test_many_refusal_or_outage_leaves_the_secret_untouched(
    app: FastAPI, db: Session, many: FakeMany, plan: list[Any]
) -> None:
    users, connection_id, _secret, _key, _ws = _setup(app, db)
    before = _row(db, connection_id)
    ciphertext, version = before.secret_ciphertext, before.secret_key_version
    many.plan = list(plan)
    response = _connect(users.as_user("staff"), connection_id)
    assert response.status_code in (422, 502), response.text
    after = _row(db, connection_id)
    assert after.secret_ciphertext == ciphertext
    assert after.secret_key_version == version
    assert after.prev_secret_ciphertext is None


def test_staff_only_and_csrf_required(app: FastAPI, db: Session, many: FakeMany) -> None:
    users, connection_id, _secret, _key, _ws = _setup(app, db)
    assert _connect(users.as_user("admin"), connection_id).status_code == 403
    assert _connect(users.as_user("staff"), connection_id, csrf=False).status_code == 403
    assert many.forwarded == []


def test_instagram_unmapped_tenant_and_missing_ref_are_refused(
    app: FastAPI, db: Session, many: FakeMany
) -> None:
    users, connection_id, _secret, _key, _ws = _setup(app, db, channel="instagram")
    refused = _connect(users.as_user("staff"), connection_id)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "CHANNEL_NOT_SUPPORTED"

    users, connection_id, _secret, _key, _ws = _setup(app, db, ref=None)
    missing = _connect(users.as_user("staff"), connection_id)
    assert missing.json()["error"]["code"] == "CHANNEL_REF_REQUIRED"

    users, connection_id, _secret, _key, _ws = _setup(app, db)
    db.execute(update(Tenant).where(Tenant.id == users.tenant_id).values(many_workspace_id=None))
    db.commit()
    unmapped = _connect(users.as_user("staff"), connection_id)
    assert unmapped.status_code == 409
    assert unmapped.json()["error"]["code"] == "TENANT_NOT_MAPPED"
    assert many.forwarded == []


def test_facebook_uses_the_facebook_path(app: FastAPI, db: Session, many: FakeMany) -> None:
    users, connection_id, _secret, _key, _ws = _setup(app, db, channel="messenger", ref="page-1")
    assert _connect(users.as_user("staff"), connection_id).status_code == 200
    assert many.forwarded[0]["path"] == "/facebook/accounts/page-1/saas-delegation"
