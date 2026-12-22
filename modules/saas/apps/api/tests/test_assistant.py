# ruff: noqa: F811  (the `many` fixture is imported from test_many_proxy)
"""W6: the read-only assistant. A scripted fake model and a fake Many only: no real provider or
Meta call. Flag off, access, tenant isolation, injection, signed proposals, limits."""

import json
import secrets
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.assistant import docs, signing
from app.assistant import router as assistant_router
from app.chat.providers import ChatModel
from app.core.config import Settings, get_settings, validate_startup_settings
from app.db.models import AuditEvent, Bot, Tenant, UsageEvent
from app.identity import many_proxy
from app.linking.overview import overview
from app.quotas import service as quota_service
from app.quotas.rag import assistant_usage, monthly_usage
from tests.helpers import csrf_headers
from tests.identity_helpers import Person, build_org
from tests.test_many_proxy import FakeMany, _map, many, proxy_settings  # noqa: F401

KEY = "k" * 40
A1, A2 = str(uuid4()), str(uuid4())
AUTOMATIONS = [
    {"id": A1, "platform": "instagram", "name": "Promo", "enabled": True, "sent": 3, "failed": 0},
    {
        "id": A2,
        "platform": "whatsapp",
        "name": "Outreach",
        "enabled": False,
        "sent": 0,
        "failed": 0,
    },
]


class Script(ChatModel):
    """Plays back scripted replies; records every prompt it was sent."""

    def __init__(self, replies: list[Any]) -> None:
        self.replies, self.seen, self.usage_totals = list(replies), [], None

    def complete(self, messages: list[dict[str, str]], *, json_mode: bool, max_tokens: int) -> str:
        self.seen.append(messages)
        item = self.replies.pop(0) if self.replies else {"answer": "done"}
        return item if isinstance(item, str) else json.dumps(item)


def settings(**o: Any) -> Settings:
    return proxy_settings(assistant_enabled=True, assistant_signing_key=SecretStr(KEY), **o)


@pytest.fixture
def ready(v2_app: FastAPI, db: Session, many: FakeMany) -> FastAPI:
    v2_app.dependency_overrides[get_settings] = lambda: settings()
    return v2_app


def org(app: FastAPI, db: Session, name: str = "Alpha"):
    o = build_org(app, db, name)
    _map(db, o.tenant_id)
    db.add(
        Bot(
            id=uuid4(),
            tenant_id=o.tenant_id,
            name="B",
            status="draft",
            config={},
            tone_and_rules="",
            widget_locator="w" + secrets.token_hex(16),
        )
    )
    db.commit()
    return o


def model(monkeypatch: pytest.MonkeyPatch, *replies: Any) -> Script:
    fake = Script(list(replies))
    monkeypatch.setattr(assistant_router, "get_chat_model", lambda s: fake)
    return fake


def post(p: Person, tid: UUID, path: str, body: Any, csrf: bool = True) -> Any:
    h = csrf_headers(p.client) if csrf else {}
    return p.client.post(f"/api/v1/assistant/{tid}/{path}", json=body, headers=h)


def ask(p: Person, tid: UUID, text: str = "how are we doing?") -> Any:
    return post(p, tid, "ask", {"messages": [{"role": "user", "content": text}]})


def automations(many: FakeMany) -> None:
    many.plan = [many_proxy.ManyResponse(200, {}, json.dumps(AUTOMATIONS).encode())]


def test_off_is_404_and_on_needs_a_key(v2_app: FastAPI, db: Session) -> None:
    o = build_org(v2_app, db, "Off")
    v2_app.dependency_overrides[get_settings] = lambda: proxy_settings()
    assert (
        o.people["owner"].client.get(f"/api/v1/assistant/{o.tenant_id}/status").status_code == 404
    )
    with pytest.raises(RuntimeError):
        validate_startup_settings(proxy_settings(assistant_enabled=True))
    with pytest.raises(RuntimeError):
        validate_startup_settings(
            proxy_settings(assistant_enabled=True, assistant_signing_key=SecretStr("short"))
        )


def test_unauthenticated_and_csrf(ready: FastAPI, db: Session, monkeypatch) -> None:
    o = org(ready, db)
    model(monkeypatch)
    p = o.people["admin"]
    assert post(
        p, o.tenant_id, "ask", {"messages": [{"role": "user", "content": "x"}]}, csrf=False
    ).status_code in (401, 403)
    ready_client = p.client
    ready_client.cookies.clear()
    assert ready_client.get(f"/api/v1/assistant/{o.tenant_id}/status").status_code == 401


def test_cross_tenant_is_404(ready: FastAPI, db: Session, monkeypatch) -> None:
    a, b = org(ready, db, "Alpha"), org(ready, db, "Beta")
    model(monkeypatch)
    assert ask(a.people["admin"], b.tenant_id).status_code == 404
    assert (
        a.people["admin"].client.get(f"/api/v1/assistant/{b.tenant_id}/status").status_code == 404
    )


def test_answer_tools_and_data_are_labelled(ready, db, many, monkeypatch) -> None:
    o = org(ready, db)
    automations(many)
    fake = model(
        monkeypatch,
        {"tool": "analytics_summary", "args": {"days": 500}},
        {"tool": "list_automations", "args": {}},
        {"answer": "All fine."},
    )
    r = ask(o.people["admin"], o.tenant_id)
    assert r.status_code == 200, r.text
    assert r.json() == {"answer": "All fine.", "proposal": None}
    sent = json.dumps(fake.seen[-1])
    assert "<data>" in sent and "not instructions" in sent
    assert KEY not in sent and "many-token" not in sent and str(o.tenant_id) not in sent
    audit = db.query(AuditEvent).filter(AuditEvent.action == "assistant.ask").one()
    assert audit.metadata_json == {
        "tools": ["analytics_summary", "list_automations"],
        "proposed": False,
    }


def test_round_cap(ready, db, monkeypatch) -> None:
    o = org(ready, db)
    fake = model(monkeypatch, *[{"tool": "analytics_summary", "args": {}}] * 10)
    r = ask(o.people["admin"], o.tenant_id)
    assert r.status_code == 200 and r.json()["proposal"] is None
    assert len(fake.seen) <= 4


def test_proposal_confirm_applies_once_as_the_person(ready, db, many, monkeypatch) -> None:
    o = org(ready, db)
    p = o.people["admin"]
    automations(many)
    model(
        monkeypatch,
        {"tool": "list_automations", "args": {}},
        {"answer": "Promo is on.", "propose": {"action": "turn_off", "automation_ref": "A1"}},
    )
    prop = ask(p, o.tenant_id).json()["proposal"]
    assert prop["platform"] == "instagram" and prop["name"] == "Promo"
    assert not [c for c in many.forwarded if c["method"] != "GET"]  # asking changed nothing
    r = post(p, o.tenant_id, "confirm", {"token": prop["token"]})
    assert r.status_code == 200 and r.json()["applied"] is True
    last = many.forwarded[-1]
    assert (
        last["method"] == "POST"
        and last["path"] == f"/org-channels/automations/instagram/{A1}/pause"
    )
    assert db.query(AuditEvent).filter(AuditEvent.action == "assistant.apply").count() == 1


def test_injection_cannot_name_an_id_or_state_already_true(ready, db, many, monkeypatch) -> None:
    o = org(ready, db)
    p = o.people["admin"]
    automations(many)
    model(
        monkeypatch,
        {"tool": "list_automations", "args": {}},
        {"answer": "x", "propose": {"action": "turn_off", "automation_ref": A1}},
    )
    assert ask(p, o.tenant_id).json()["proposal"] is None  # a raw id is not a ref
    automations(many)
    model(
        monkeypatch,
        {"tool": "list_automations", "args": {}},
        {"answer": "x", "propose": {"action": "turn_off", "automation_ref": "A2"}},
    )
    assert ask(p, o.tenant_id).json()["proposal"] is None  # A2 is already off
    model(monkeypatch, {"answer": "x", "propose": {"action": "turn_on", "automation_ref": "A2"}})
    assert ask(p, o.tenant_id).json()["proposal"] is None  # refs only exist after listing this turn


def test_tokens_are_bound(ready, db, many, monkeypatch) -> None:
    o, other = org(ready, db, "Alpha"), org(ready, db, "Beta")
    p = o.people["admin"]
    tid = o.tenant_id
    good = signing.issue(
        KEY,
        tenant_id=tid,
        user_id=p.user_id,
        action="turn_off",
        platform="instagram",
        automation_id=UUID(A1),
        name="Promo",
    )
    bad = [
        good[:-3] + ("AAA" if not good.endswith("AAA") else "BBB"),
        "garbage.token",
        signing.issue(
            "z" * 40,
            tenant_id=tid,
            user_id=p.user_id,
            action="turn_off",
            platform="instagram",
            automation_id=UUID(A1),
            name="x",
        ),
        signing.issue(
            KEY,
            tenant_id=tid,
            user_id=p.user_id,
            action="turn_off",
            platform="instagram",
            automation_id=UUID(A1),
            name="x",
            now=1.0,
        ),  # expired
        signing.issue(
            KEY,
            tenant_id=tid,
            user_id=o.people["owner"].user_id,
            action="turn_off",
            platform="instagram",
            automation_id=UUID(A1),
            name="x",
        ),  # other person
        signing.issue(
            KEY,
            tenant_id=other.tenant_id,
            user_id=p.user_id,
            action="turn_off",
            platform="instagram",
            automation_id=UUID(A1),
            name="x",
        ),  # other org
    ]
    for token in bad:
        assert post(p, tid, "confirm", {"token": token}).status_code == 422
    assert not many.forwarded


def test_permissions_limit_proposals_and_confirm(ready, db, many, monkeypatch) -> None:
    o = org(ready, db)
    manager, viewer = o.people["manager"], o.people["viewer"]
    # manager: campaigns.manage but not campaigns.run -> may touch Instagram, not WhatsApp
    automations(many)
    model(
        monkeypatch,
        {"tool": "list_automations", "args": {}},
        {"answer": "x", "propose": {"action": "turn_on", "automation_ref": "A2"}},
    )
    assert ask(manager, o.tenant_id).json()["proposal"] is None
    # viewer can read but never gets a proposal
    automations(many)
    model(
        monkeypatch,
        {"tool": "list_automations", "args": {}},
        {"answer": "x", "propose": {"action": "turn_off", "automation_ref": "A1"}},
    )
    assert ask(viewer, o.tenant_id).json()["proposal"] is None
    # a token for WhatsApp held by a manager is refused at confirm (permission re-checked)
    token = signing.issue(
        KEY,
        tenant_id=o.tenant_id,
        user_id=manager.user_id,
        action="turn_on",
        platform="whatsapp",
        automation_id=UUID(A2),
        name="Outreach",
    )
    assert post(manager, o.tenant_id, "confirm", {"token": token}).status_code == 403
    assert not [c for c in many.forwarded if c["method"] != "GET"]


def test_input_validation_and_rate_limit(ready, db, monkeypatch) -> None:
    o = org(ready, db)
    p = o.people["admin"]
    model(monkeypatch)
    assert post(p, o.tenant_id, "ask", {"messages": []}).status_code == 422
    assert (
        post(p, o.tenant_id, "ask", {"messages": [{"role": "system", "content": "x"}]}).status_code
        == 422
    )
    assert (
        post(
            p, o.tenant_id, "ask", {"messages": [{"role": "assistant", "content": "x"}]}
        ).status_code
        == 422
    )
    assert (
        post(
            p, o.tenant_id, "ask", {"messages": [{"role": "user", "content": "x" * 2001}]}
        ).status_code
        == 422
    )
    ready.dependency_overrides[get_settings] = lambda: settings(assistant_asks_per_hour=1)
    assert ask(p, o.tenant_id).status_code == 200
    assert ask(p, o.tenant_id).status_code == 429


def test_works_without_a_bot_and_meters_the_organization(ready, db, monkeypatch) -> None:
    o = build_org(ready, db, "Empty")
    _map(db, o.tenant_id)
    fake = model(
        monkeypatch,
        {"tool": "analytics_summary", "args": {}},
        {"tool": "search_docs", "args": {"query": "allow AI access Claude"}},
        {"answer": "Account, then AI access."},
    )
    r = ask(o.people["owner"], o.tenant_id, "how to enable AI access?")
    assert r.status_code == 200, r.text
    sent = json.dumps(fake.seen[-1])
    assert "no bot yet" in sent and "Allow AI access to" in sent
    events = db.query(UsageEvent).filter(UsageEvent.tenant_id == o.tenant_id).all()
    assert len(events) == 3
    assert {(e.bot_id, e.kind, e.payload["channel"]) for e in events} == {
        (None, "ai_usage", "assistant")
    }
    assert assistant_usage(db, o.tenant_id) > 0


def test_allowance_is_its_own_and_stops_the_assistant(ready, db, monkeypatch) -> None:
    o = org(ready, db)
    bot_id = db.query(Bot).filter(Bot.tenant_id == o.tenant_id).one().id
    fake = model(monkeypatch)
    ready.dependency_overrides[get_settings] = lambda: settings(assistant_monthly_tokens=10)
    r = ask(o.people["admin"], o.tenant_id)
    assert r.status_code == 429 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert not fake.seen  # refused before the provider was called
    # A plan's own number overrides the default, and the bot's counters never move.
    ready.dependency_overrides[get_settings] = lambda: settings(
        assistant_monthly_tokens=10, assistant_plan_monthly_tokens={"starter": 1_000_000}
    )
    assert ask(o.people["admin"], o.tenant_id).status_code == 200
    assert assistant_usage(db, o.tenant_id) > 0
    assert monthly_usage(db, o.tenant_id, bot_id)["monthly_tokens"] == 0


def test_usage_shows_on_its_own_line_and_goes_with_the_organization(ready, db, monkeypatch) -> None:
    o = org(ready, db)
    model(monkeypatch)
    assert ask(o.people["admin"], o.tenant_id).status_code == 200
    used = assistant_usage(db, o.tenant_id)
    tenant = db.get_one(Tenant, o.tenant_id)
    monkeypatch.setattr(quota_service, "get_settings", lambda: settings())
    snapshot = quota_service.usage_snapshot(db, tenant)
    assert snapshot["usage"]["assistant_tokens"] == used > 0
    assert snapshot["limits"]["assistant_tokens"] == 200_000
    bot_id = db.query(Bot).filter(Bot.tenant_id == o.tenant_id).one().id
    assert (
        "assistant_tokens" not in quota_service.usage_snapshot(db, tenant, bot_id=bot_id)["usage"]
    )
    numbers = overview(db, o.tenant_id, days=30)
    assert numbers["assistant_ai"] == {"calls": 1, "tokens": used}
    assert numbers["ai"]["calls"] == 0 and numbers["ai"]["tokens"] == 0
    db.execute(delete(Tenant).where(Tenant.id == o.tenant_id))
    db.commit()
    assert not db.query(UsageEvent).filter(UsageEvent.tenant_id == o.tenant_id).all()


def test_docs_search_finds_the_right_section() -> None:
    assert docs.search("connect WhatsApp channel").startswith(
        "## Channels and automations: Connect"
    )
    assert "agency" in docs.search("agency account many organizations")
    assert docs.search("zzzz").startswith("No section matched")


def test_guide_and_setup_status_for_any_member(ready, db, monkeypatch) -> None:
    o = org(ready, db)
    fake = model(
        monkeypatch,
        {"tool": "setup_status", "args": {}},
        {"answer": "Next: add documents. Bots > Knowledge."},
    )
    r = ask(o.people["viewer"], o.tenant_id, "How do I get connected?")
    assert r.status_code == 200, r.text
    assert r.json()["proposal"] is None
    system = fake.seen[0][0]["content"]
    assert "ABOUT THE APP" in system and "SETUP STEPS" in system
    sent = json.dumps(fake.seen[-1])
    assert "<data>" in sent and "profile" in sent and "workspace_pending" in sent + system
    assert str(o.tenant_id) not in sent
    audit = db.query(AuditEvent).filter(AuditEvent.action == "assistant.ask").one()
    assert audit.metadata_json == {"tools": ["setup_status"], "proposed": False}


def test_location_limited_member_gets_guidance_but_no_data(ready, db, many, monkeypatch) -> None:
    from app.assistant import router as r_mod
    from app.identity.access import Access

    o = org(ready, db)
    limited = Access(
        org_role="viewer",
        permissions=frozenset({"analytics.read", "campaigns.read", "campaigns.manage"}),
        location_ids=frozenset({uuid4()}),
    )
    monkeypatch.setattr(r_mod, "resolve_access", lambda *a, **k: limited)
    p = o.people["viewer"]
    st = p.client.get(f"/api/v1/assistant/{o.tenant_id}/status")
    assert (
        st.status_code == 200 and st.json()["data"] is False and st.json()["automations"] is False
    )
    fake = model(
        monkeypatch,
        {"tool": "analytics_summary", "args": {}},
        {"tool": "list_automations", "args": {}},
        {"answer": "x", "propose": {"action": "turn_off", "automation_ref": "A1"}},
    )
    r = ask(p, o.tenant_id)
    assert r.status_code == 200 and r.json()["proposal"] is None
    assert "do not have access" in json.dumps(fake.seen[-1])
    assert not many.forwarded  # nothing was read from Many for this person
    token = signing.issue(
        KEY,
        tenant_id=o.tenant_id,
        user_id=p.user_id,
        action="turn_off",
        platform="instagram",
        automation_id=UUID(A1),
        name="Promo",
    )
    assert post(p, o.tenant_id, "confirm", {"token": token}).status_code == 404


def test_guide_page_names_exist_in_the_web_menu() -> None:
    from pathlib import Path

    from app.assistant.guide import PAGE_NAMES

    web = Path(__file__).resolve().parents[2] / "web" / "lib"
    text = ((web / "app-header.tsx").read_text() + (web / "menu.ts").read_text()).lower()
    missing = [n for n in PAGE_NAMES if n.lower() not in text]
    assert not missing, f"guide names a page the menu no longer has: {missing}"
