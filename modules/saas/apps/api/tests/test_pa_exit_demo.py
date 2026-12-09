"""Phase A exit demo on mocks (docs/PA-EXIT-DEMO.md).

One end-to-end story, through the same HTTP calls the web app makes and the real worker
dispatch: a stranger signs up (``/register`` = auth/register + provisioning/self-service), is
the organization's Owner, connects a WhatsApp number natively (Embedded Signup
connect/start + connect/callback), a customer's message arrives through the signed
``POST /api/meta/webhook``, it shows in the inbox and conversation API, and the Owner answers
it; the answer leaves through the native sender. Every Graph call goes to a
``MockGraphTransport``; no Meta, OpenAI or mail call. The real-number demo needs the owner's OK.
"""

import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.meta.whatsapp.client as wa_client
from app.core.config import Settings, get_settings
from app.db.models import ChannelConnection, Job, Membership, Message, MetaChannelAccount
from app.jobs.queue import claim_job
from app.jobs.runner import execute_claimed_job
from app.knowledge.storage import LocalStorage
from app.meta import events
from app.meta.events import MetaEvent
from app.meta.graph.testing import MockGraphTransport
from app.meta.registry import load_meta_engine
from tests.conftest import csrf_headers
from tests.helpers import PASSWORD
from tests.test_channel_events import _patch_success_pipeline
from tests.test_meta_whatsapp_connect import LONG_TOKEN, PHONE, WABA, queue_signup
from tests.test_meta_whatsapp_messaging import meta_settings

APP_SECRET = "app-secret-abcdefgh"  # the first fake secret in meta_settings(); test-only
CUSTOMER = "15550002222"


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockGraphTransport]:
    mock = MockGraphTransport()
    monkeypatch.setattr(wa_client, "transport_factory", lambda _config: mock)
    yield mock


def demo_settings() -> Settings:
    # Production defaults for sign-up (creator is Owner) plus identity v2 and the native flag.
    return meta_settings(
        self_serve_signup=True, signup_creator_owner=True, identity_v2_enabled=True
    )


def call(client: TestClient, method: str, path: str, **kwargs: Any) -> Any:
    return client.request(method, path, headers=csrf_headers(client), **kwargs)


def drain_jobs(db: Session, settings: Settings) -> list[tuple[str, str]]:
    """Run every runnable job the way the worker does; return (type, final status)."""
    ran: list[tuple[str, str]] = []
    storage = LocalStorage(settings)
    for _ in range(50):
        job = claim_job(db, "exit-demo-worker", settings)
        if job is None:
            break
        execute_claimed_job(db, job, settings, storage)
        db.refresh(job)
        ran.append((job.type, job.status))
    return ran


def signed_inbound(text: str, wamid: str) -> tuple[bytes, str]:
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": WABA,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": PHONE},
                            "contacts": [{"wa_id": CUSTOMER, "profile": {"name": "Nour"}}],
                            "messages": [
                                {
                                    "from": CUSTOMER,
                                    "id": wamid,
                                    "timestamp": str(int(time.time())),
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    body = json.dumps(payload).encode("utf-8")
    signature = "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return body, signature


def bridge_receiver_payload_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hand the WhatsApp message processor the shape its docstring accepts.

    Found by this demo (docs/PA-EXIT-DEMO.md, "Known gap"): the webhook receiver
    (`app/meta/webhooks/whatsapp.py`) stores a message change as
    ``{"sender_wa_id", "sender_profile_name", ..., "raw": <Meta message>}``, but
    `app/meta/whatsapp/processors.parse_message` reads ``{"message": <raw>, "profile_name"}``
    or the raw object itself, so it finds no ``from`` and drops the message ("invalid WA ID").
    The existing D2a tests call ``dispatch`` with the processor's shape and never see it.
    This bridge is test-only; it lets the rest of the demo run until the processor is fixed.
    """
    load_meta_engine()
    original = events._PROCESSORS[("whatsapp", "message")]

    def adapted(
        db: Session, settings: Settings, account: MetaChannelAccount, event: MetaEvent
    ) -> None:
        payload = dict(event.payload)
        if isinstance(payload.get("raw"), dict) and "message" not in payload:
            payload = {
                "message": payload["raw"],
                "profile_name": payload.get("sender_profile_name"),
            }
        original(db, settings, account, replace(event, payload=payload))

    monkeypatch.setitem(events._PROCESSORS, ("whatsapp", "message"), adapted)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="Known gap: the native WhatsApp processor drops messages in the webhook receiver's "
    "payload shape (see bridge_receiver_payload_shape). Remove this mark once fixed.",
)
def test_exit_demo_end_to_end_through_the_real_receiver(
    app: FastAPI, db: Session, graph: MockGraphTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_demo(app, db, graph, monkeypatch)


def test_exit_demo_with_the_payload_shape_bridged(
    app: FastAPI, db: Session, graph: MockGraphTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge_receiver_payload_shape(monkeypatch)
    run_demo(app, db, graph, monkeypatch)


def run_demo(
    app: FastAPI, db: Session, graph: MockGraphTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = demo_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    # The bot's own answer is a fixed stub (no model call); the Owner's answer is the point.
    _patch_success_pipeline(monkeypatch)

    # 1. A stranger signs up exactly as the /register page does.
    owner = TestClient(app)
    registered = owner.post(
        "/api/v1/auth/register",
        json={"email": "stranger@example.com", "password": PASSWORD},
    )
    assert registered.status_code == 201, registered.text
    provisioned = call(
        owner,
        "POST",
        "/api/v1/provisioning/self-service",
        json={"client_name": "Stranger Co", "bot_name": "Assistant"},
    )
    assert provisioned.status_code == 201, provisioned.text
    tenant_id = UUID(provisioned.json()["result"]["tenant_id"])
    base = f"/api/v1/tenants/{tenant_id}"

    # 2. They land as the Owner of the new organization.
    summary = owner.get(f"{base}/summary")
    assert summary.status_code == 200 and summary.json()["role"] == "owner"
    membership = db.scalar(select(Membership).where(Membership.tenant_id == tenant_id))
    assert membership is not None and membership.org_role == "owner"

    # 3. They connect a WhatsApp number natively (Embedded Signup, Graph mocked).
    started = owner.get(f"{base}/meta/whatsapp/connect/start")
    assert started.status_code == 200, started.text
    queue_signup(graph)
    connected = call(
        owner,
        "POST",
        f"{base}/meta/whatsapp/connect/callback",
        json={
            "code": "auth-code-1",
            "phone_number_id": PHONE,
            "waba_id": WABA,
            "state": started.json()["state"],
        },
    )
    assert connected.status_code == 200, connected.text
    assert connected.json()["status"] == "connected" and LONG_TOKEN not in connected.text
    accounts = owner.get(f"{base}/meta/whatsapp/accounts")
    assert accounts.status_code == 200 and PHONE in accounts.text
    account = db.scalar(select(MetaChannelAccount).where(MetaChannelAccount.tenant_id == tenant_id))
    assert account is not None and account.external_id == PHONE
    connection = db.get(ChannelConnection, account.connection_id)
    assert connection is not None and connection.mode == "native"
    signup_calls = len(graph.calls)

    # 4. A customer writes; Meta's webhook is signed with the (test) app secret.
    body, signature = signed_inbound("Do you deliver on Fridays?", "wamid.DEMO-IN-1")
    anonymous = TestClient(app)
    forged = anonymous.post(
        "/api/meta/webhook",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=" + "0" * 64},
    )
    assert forged.status_code != 200
    received = anonymous.post(
        "/api/meta/webhook",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature},
    )
    assert received.status_code == 200, received.text

    # The worker processes the delivery; the bot's stub answer goes out natively too.
    graph.reply({"messaging_product": "whatsapp", "messages": [{"id": "wamid.DEMO-BOT-1"}]})
    ran = drain_jobs(db, settings)
    assert ("meta_webhook_process", "succeeded") in ran, ran
    assert ("channel_inbound", "succeeded") in ran, ran
    assert ("channel_send", "succeeded") in ran, ran
    assert all(status == "succeeded" for _type, status in ran), ran
    assert graph.pending == 0

    # 5. The message is in the inbox and the conversation API.
    inbox = owner.get(f"{base}/inbox")
    assert inbox.status_code == 200, inbox.text
    conversation_id = db.scalar(
        select(Message.conversation_id).where(
            Message.tenant_id == tenant_id, Message.sender_type == "visitor"
        )
    )
    assert conversation_id is not None and str(conversation_id) in inbox.text
    detail = owner.get(f"{base}/conversations/{conversation_id}")
    assert detail.status_code == 200, detail.text
    texts = [(m["sender_type"], m["text"]) for m in detail.json()["messages"]]
    assert ("visitor", "Do you deliver on Fridays?") in texts
    assert detail.json()["conversation"]["contact_name"] == "Nour"

    # 6. The Owner takes over and answers; the reply leaves through the native sender.
    taken = call(owner, "POST", f"{base}/conversations/{conversation_id}/takeover")
    assert taken.status_code == 200, taken.text
    answer = "Yes, we deliver every Friday until 6 pm."
    replied = call(
        owner, "POST", f"{base}/conversations/{conversation_id}/messages", json={"text": answer}
    )
    assert replied.status_code == 201, replied.text
    graph.reply({"messaging_product": "whatsapp", "messages": [{"id": "wamid.DEMO-OWNER-1"}]})
    assert drain_jobs(db, settings) == [("channel_send", "succeeded")]

    send = graph.last
    assert len(graph.calls) == signup_calls + 2
    assert send.method == "POST" and send.path == f"/{PHONE}/messages"
    assert send.token == LONG_TOKEN
    assert send.json == {
        "messaging_product": "whatsapp",
        "to": CUSTOMER,
        "type": "text",
        "text": {"body": answer},
    }
    sent = db.get(Message, UUID(replied.json()["message"]["id"]))
    assert sent is not None
    db.refresh(sent)
    assert sent.sender_type == "agent" and sent.channel_message_id == "wamid.DEMO-OWNER-1"
    assert db.scalar(select(Job).where(Job.status == "failed")) is None


def test_flag_off_the_demo_routes_are_unknown(app: FastAPI) -> None:
    app.dependency_overrides[get_settings] = lambda: meta_settings(
        meta_native_enabled=False, self_serve_signup=True, signup_creator_owner=True
    )
    client = TestClient(app)
    body, signature = signed_inbound("hi", "wamid.OFF")
    off = client.post(
        "/api/meta/webhook",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature},
    )
    assert off.status_code == 404
