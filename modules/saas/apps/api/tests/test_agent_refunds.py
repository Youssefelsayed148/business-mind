"""v2 agent, phase 5 (built with phase 3): refund REQUESTS. The agent never moves money: it
records a request plus a ticket and hands over; staff decisions are recorded only.
Scripted model and FakeStore only; no real provider, store, Meta or OpenAI call."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent import refs
from app.agent.connectors.fake import FakeStore
from app.agent.context import AgentContext
from app.agent.loop import run_agent
from app.agent.tickets import service
from app.agent.tickets.router import router as tickets_router
from app.agent.tools import refunds as refund_tools
from app.agent.tools import tickets as ticket_tools
from app.agent.tools.base import BadArgs, ToolResult, check_args
from app.agent.tools.registry import REGISTRY
from app.core.config import get_settings
from app.db.models import AuditEvent, RefundRequest, Ticket, TicketNote, User
from tests.agent_helpers import Script, agent_settings, context, make_conversation, make_tenant_bot
from tests.helpers import csrf_headers
from tests.identity_helpers import build_org

READS = {"get_order", "list_orders", "find_customer", "find_order_by_number", "get_product"}
NOTE = "The box was crushed SECRET-CUSTOMER-NOTE"


@pytest.fixture(autouse=True)
def _register_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    for tool in [*ticket_tools.TOOLS, *refund_tools.TOOLS]:
        monkeypatch.setitem(REGISTRY, tool.name, tool)


def _ctx(
    db: Session, *, autonomy: str = "supervised", store: FakeStore | None = None
) -> AgentContext:
    ctx = context(
        db,
        autonomy=autonomy,
        tools=["request_refund", "get_ticket"],
        store=store or FakeStore(),
        level=1,
        customer_id="c1",
    )
    refs.issue(db, ctx.tenant_id, ctx.conversation.id, "order", "o1")  # O1: Mona's paid order
    return ctx


def _refund(ctx: AgentContext, **extra: Any) -> ToolResult:
    tool = refund_tools.REQUEST_REFUND
    raw = {"order": "O1", "reason": "damaged", "note": NOTE, **extra}
    return tool.run(ctx, check_args(tool, raw))


def _count(db: Session, model: type[Any]) -> int:
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def _store(ctx: AgentContext) -> FakeStore:
    assert isinstance(ctx.connector, FakeStore)
    return ctx.connector


# --- tool --------------------------------------------------------------------------------


def test_refund_request_creates_request_ticket_and_hands_over(db: Session) -> None:
    ctx = _ctx(db)
    result = _refund(ctx, items=[{"title": "classic burger box", "quantity": 1}])
    assert result.outcome == "ok", result
    assert result.handover == "refund_requested"
    assert result.data["ticket"] == "T1" and result.data["refund_status"] == "requested"
    assert "person" in result.data["message"] and "Do not promise" in result.data["message"]
    request = db.scalar(select(RefundRequest))
    ticket = db.scalar(select(Ticket))
    assert request is not None and ticket is not None
    assert request.ticket_id == ticket.id and ticket.category == "refund"
    assert ticket.priority == "normal" and ticket.order_ref_external == "o1"
    assert request.order_external_id == "o1" and request.order_number == "1001"
    assert request.order_total == Decimal("360.00") and request.currency == "EGP"
    assert request.requested_lines == [
        {"title": "Classic Burger Box", "quantity": 1, "unit_price": "180.00"}
    ]
    assert request.customer_note == NOTE and request.status == "requested"
    assert request.contact_id == ctx.contact_id
    payload = json.dumps(result.data)
    assert str(ticket.id) not in payload and str(request.id) not in payload
    assert "SECRET-CUSTOMER-NOTE" not in result.summary
    # only reads were made on the store: no refund, cancel or any other write
    assert set(_store(ctx).calls) <= READS and _store(ctx).writes == {}


def test_all_items_when_none_given(db: Session) -> None:
    ctx = _ctx(db)
    assert _refund(ctx).outcome == "ok"
    request = db.scalar(select(RefundRequest))
    assert request is not None and request.requested_lines[0]["quantity"] == 2


def test_refund_on_another_customers_order_is_refused(db: Session) -> None:
    ctx = _ctx(db)
    # A planted ref pointing at Omar's order o3: the store re-read with Mona's id says None.
    refs.issue(db, ctx.tenant_id, ctx.conversation.id, "order", "o3")
    result = _refund(ctx, order="O2")
    assert result.outcome == "refused" and result.data["error"] == "order_not_found"
    assert _count(db, RefundRequest) == 0 and _count(db, Ticket) == 0
    # unknown or foreign-conversation refs never resolve
    assert _refund(ctx, order="O7").outcome == "not_found"
    other = make_conversation(db, ctx.tenant_id, ctx.bot)
    refs.issue(db, ctx.tenant_id, other.id, "order", "o3")
    ctx.verification.customer_id = "c2"  # even verified as Omar, O-refs of this chat are Mona's
    assert _refund(ctx, order="O1").outcome == "refused"
    assert _count(db, RefundRequest) == 0


def test_refund_on_unpaid_order_is_refused(db: Session) -> None:
    store = FakeStore()
    store.orders["o1"] = replace(store.orders["o1"], financial_status="pending")
    ctx = _ctx(db, store=store)
    result = _refund(ctx)
    assert result.outcome == "refused" and result.data["error"] == "order_not_paid"
    assert _count(db, RefundRequest) == 0
    store.orders["o1"] = replace(store.orders["o1"], financial_status="refunded")
    assert _refund(ctx).outcome == "refused"
    store.orders["o1"] = replace(store.orders["o1"], financial_status="partially_refunded")
    assert _refund(ctx).outcome == "ok"


def test_items_must_be_in_the_order(db: Session) -> None:
    ctx = _ctx(db)
    bad = _refund(ctx, items=[{"title": "Free iPhone", "quantity": 1}])
    assert bad.outcome == "refused" and bad.data["error"] == "item_not_in_order"
    too_many = _refund(ctx, items=[{"title": "Classic Burger Box", "quantity": 3}])
    assert too_many.outcome == "refused"
    tool = refund_tools.REQUEST_REFUND
    for raw_items in (
        [{"title": "x", "quantity": 0}],
        [{"title": "x", "quantity": 21}],
        [{"title": "x", "quantity": 1, "price": 0}],
        [{"title": "x", "quantity": True}],
        [{"title": "x", "quantity": 1}] * 11,
        [],
        "all",
    ):
        with pytest.raises(BadArgs):
            check_args(tool, {"order": "O1", "reason": "damaged", "items": raw_items})
    with pytest.raises(BadArgs):
        check_args(tool, {"order": "O1", "reason": "free_money"})
    assert _count(db, RefundRequest) == 0


def test_second_request_for_same_order_is_already_requested(db: Session) -> None:
    ctx = _ctx(db)
    assert _refund(ctx).outcome == "ok"
    again = _refund(ctx, reason="late")
    assert again.outcome == "already_requested" and again.handover is None
    assert again.data["ticket"] == "T1" and "already" in again.data["message"]
    assert _count(db, RefundRequest) == 1 and _count(db, Ticket) == 1
    # the service enforces it too (and the partial unique index backs it)
    outcome = service.create_refund_request(
        db,
        tenant_id=ctx.tenant_id,
        order_external_id="o1",
        order_number="1001",
        currency="EGP",
        order_total=Decimal("360.00"),
        lines=[],
        reason="other",
    )
    assert outcome.created is False and _count(db, RefundRequest) == 1
    # once decided, a new request for the order is possible again
    request = db.scalar(select(RefundRequest))
    assert request is not None
    service.decide_refund_request(db, request, decision="reject", user_id=_user(db))
    assert _refund(ctx).outcome == "ok" and _count(db, RefundRequest) == 2


def _user(db: Session) -> Any:
    user = User(id=uuid4(), email=f"u-{uuid4().hex[:8]}@example.com", password_hash="x")
    db.add(user)
    db.flush()
    return user.id


def test_shadow_does_not_write(db: Session) -> None:
    ctx = _ctx(db, autonomy="shadow")
    result = _refund(ctx)
    assert result.outcome == "shadow_skipped" and result.handover is None
    assert _count(db, RefundRequest) == 0 and _count(db, Ticket) == 0
    assert set(_store(ctx).calls) <= READS


def test_refund_needs_verification_and_store_in_the_loop(db: Session) -> None:
    ctx = _ctx(db)
    ctx.verification.level = 0
    model = Script(
        [
            {"tool": "request_refund", "args": {"order": "O1", "reason": "damaged"}},
            {"reply": "Please verify first."},
        ]
    )
    result = run_agent(ctx, question="refund please", history=[], model=model)
    assert result.steps[0]["outcome"] == "needs_verification" and _count(db, RefundRequest) == 0
    ctx2 = _ctx(db)
    ctx2.connector = None
    model2 = Script(
        [
            {"tool": "request_refund", "args": {"order": "O1", "reason": "damaged"}},
            {"reply": "Sorry."},
        ]
    )
    result2 = run_agent(ctx2, question="refund please", history=[], model=model2)
    assert result2.steps[0]["outcome"] == "store_not_connected"


def test_refund_in_the_loop_hands_over(db: Session) -> None:
    ctx = _ctx(db)
    model = Script(
        [
            {
                "tool": "request_refund",
                "args": {
                    "order": "O1",
                    "reason": "damaged",
                    "items": [{"title": "Classic Burger Box", "quantity": 2}],
                    "note": NOTE,
                },
            },
            {"reply": "Your refund is approved!"},  # never reached: the tool hands over
        ]
    )
    result = run_agent(ctx, question="my box was crushed, refund", history=[], model=model)
    assert result.outcome == "handover" and result.handover_reason == "refund_requested"
    assert "approved" not in result.reply
    assert result.steps[-1]["outcome"] == "ok" and result.model_calls == 1
    assert "SECRET-CUSTOMER-NOTE" not in json.dumps(result.steps)
    assert _count(db, RefundRequest) == 1
    assert set(_store(ctx).calls) <= READS and _store(ctx).writes == {}


# --- staff API -----------------------------------------------------------------------------


@pytest.fixture
def api(v2_app: FastAPI) -> Iterator[FastAPI]:
    v2_app.include_router(tickets_router)
    v2_app.dependency_overrides[get_settings] = lambda: agent_settings()
    yield v2_app


def _seed_request(db: Session, tenant_id: Any) -> RefundRequest:
    _, bot = make_tenant_bot(db, tenant_id=tenant_id)
    conversation = make_conversation(db, tenant_id, bot)
    outcome = service.create_refund_request(
        db,
        tenant_id=tenant_id,
        order_external_id="o1",
        order_number="1001",
        currency="EGP",
        order_total=Decimal("360.00"),
        lines=[service.RefundLine("Classic Burger Box", 2, Decimal("180.00"))],
        reason="damaged",
        customer_note=NOTE,
        contact_id=conversation.contact_id,
        conversation_id=conversation.id,
    )
    db.commit()
    return outcome.request


def test_api_refund_requests_roles_decision_isolation_audit(api: FastAPI, db: Session) -> None:
    org = build_org(api, db, "Alpha")
    other = build_org(api, db, "Beta")
    request = _seed_request(db, org.tenant_id)
    base = f"/api/v1/agent/{org.tenant_id}/refund-requests"
    viewer, agent, admin = org.people["viewer"], org.people["agent"], org.people["admin"]

    listed = viewer.client.get(base)
    assert listed.status_code == 200, listed.text
    item = listed.json()["items"][0]
    assert item["order_total"] == "360.00" and item["ticket_number"] == 1
    assert item["customer_note"] == NOTE and item["status"] == "requested"
    assert viewer.client.get(base, params={"status": "approved"}).json()["items"] == []
    assert viewer.client.get(base, params={"status": "paid_out"}).status_code == 422
    ticket_detail = viewer.client.get(
        f"/api/v1/agent/{org.tenant_id}/tickets/{request.ticket_id}"
    ).json()
    assert ticket_detail["refund_request"]["id"] == str(request.id)

    url = f"{base}/{request.id}/decision"
    body = {"decision": "approve", "note": "Refund in Shopify admin"}
    # inbox people cannot decide (org.settings for now: owner decision); no CSRF refused
    assert agent.client.post(url, json=body, headers=csrf_headers(agent.client)).status_code == 404
    assert admin.client.post(url, json=body).status_code in (401, 403)
    # other tenant: invisible
    stranger = other.people["owner"]
    assert (
        stranger.client.post(url, json=body, headers=csrf_headers(stranger.client)).status_code
        == 404
    )
    wrong = f"/api/v1/agent/{other.tenant_id}/refund-requests/{request.id}/decision"
    assert (
        stranger.client.post(wrong, json=body, headers=csrf_headers(stranger.client)).status_code
        == 404
    )
    assert (
        stranger.client.get(f"/api/v1/agent/{other.tenant_id}/refund-requests").json()["items"]
        == []
    )
    assert (
        admin.client.post(
            url, json={"decision": "refund_now"}, headers=csrf_headers(admin.client)
        ).status_code
        == 422
    )

    decided = admin.client.post(url, json=body, headers=csrf_headers(admin.client))
    assert decided.status_code == 200, decided.text
    out = decided.json()
    assert out["status"] == "approved" and out["decided_by"] == str(admin.user_id)
    assert out["decision_note"] == "Refund in Shopify admin" and out["decided_at"]
    again = admin.client.post(url, json=body, headers=csrf_headers(admin.client))
    assert again.status_code == 409

    db.expire_all()
    stored = db.get(RefundRequest, request.id)
    assert stored is not None and stored.status == "approved"
    system_notes = db.scalars(select(TicketNote).where(TicketNote.author_type == "system")).all()
    assert len(system_notes) == 1 and "No money was moved" in system_notes[0].text
    events = db.scalars(
        select(AuditEvent).where(AuditEvent.action == "agent.refund_request_decided")
    ).all()
    assert len(events) == 1
    meta = events[0].metadata_json
    assert meta["money_moved"] is False and meta["decision"] == "approve"
    dumped = json.dumps(meta)
    assert "SECRET-CUSTOMER-NOTE" not in dumped and "Shopify admin" not in dumped


def test_api_off_is_404(api: FastAPI, db: Session) -> None:
    org = build_org(api, db, "Off")
    api.dependency_overrides[get_settings] = lambda: agent_settings(agent_enabled=False)
    owner = org.people["owner"]
    assert owner.client.get(f"/api/v1/agent/{org.tenant_id}/refund-requests").status_code == 404
