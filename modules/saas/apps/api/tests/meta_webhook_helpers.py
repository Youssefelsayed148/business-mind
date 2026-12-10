"""Shared fixtures for the D1b Meta webhook tests (no network, fake secrets only)."""

import hashlib
import hmac
import json
from typing import Any
from uuid import uuid4

from pydantic import SecretStr
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import Bot, ChannelConnection, MetaChannelAccount, Tenant
from tests.conftest import build_test_settings

SECRET_A = "fake-fb-app-secret-for-tests"
SECRET_B = "fake-ig-app-secret-for-tests"
VERIFY_TOKEN = "fake-verify-token-for-tests"


def meta_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "meta_native_enabled": True,
        "meta_app_secrets": SecretStr(f"{SECRET_A}, {SECRET_B}"),
        "meta_webhook_verify_token": SecretStr(VERIFY_TOKEN),
    }
    values.update(overrides)
    return build_test_settings(**values)


def sign(body: bytes, secret: str = SECRET_A) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def dumps(payload: object) -> bytes:
    return json.dumps(payload).encode("utf-8")


def make_account(
    db: OrmSession,
    *,
    platform: str = "whatsapp",
    external_id: str = "phone-1",
    mode: str = "native",
    status: str = "connected",
) -> MetaChannelAccount:
    tenant_id = uuid4()
    db.add(Tenant(id=tenant_id, name="D1b tenant", slug=f"d1b-{tenant_id.hex[:12]}"))
    db.flush()
    bot = Bot(id=uuid4(), tenant_id=tenant_id, name="Bot", status="active", config={})
    db.add(bot)
    db.flush()
    connection = ChannelConnection(
        tenant_id=tenant_id,
        bot_id=bot.id,
        channel={"facebook": "messenger"}.get(platform, platform),
        display_name="Native",
        mode=mode,
        many_base_url=None if mode == "native" else "https://many.example.test",
        secret_ciphertext=None if mode == "native" else "x",
        status="active",
        health_status="unknown",
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=tenant_id,
        connection_id=connection.id,
        platform=platform,
        external_id=external_id,
        display_name="Account",
        status=status,
    )
    db.add(account)
    db.commit()
    return account


def wa_message(phone_number_id: str = "phone-1", wamid: str = "wamid.1") -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": phone_number_id},
                            "contacts": [{"wa_id": "15550001111", "profile": {"name": "Ada"}}],
                            "messages": [
                                {
                                    "from": "15550001111",
                                    "id": wamid,
                                    "timestamp": "1700000000",
                                    "type": "text",
                                    "text": {"body": "PRIVATE-BODY"},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
