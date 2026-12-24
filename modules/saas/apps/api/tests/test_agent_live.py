"""v2 agent, phases 3-4: live replies, handover, proposals, customer confirmation codes,
exactly-once execution, unknown outcomes, supervised approvals and business limits.
Fake store and scripted model only."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent import hook, ledger, signing
from app.agent import store as store_module
from app.agent.connectors.fake import FakeStore
from app.agent.context import L1, L2
from app.agent.loop import run_agent
from app.chat.conversations import append_message
from app.core.config import get_settings
from app.db.models import AgentAction, AgentTurn, AgentVerification, Message
from tests.agent_helpers import (
    KEY,
    Script,
    agent_settings,
    context,
    enable_agent,
    knowledge_reply,
    make_conversation,
    make_tenant_bot,
)
from tests.helpers import csrf_headers
from tests.identity_helpers import build_org

WRITE_TOOLS = [
    "search_products",
    "get_product",
    "find_my_orders",
    "get_order",
    "place_order",
    "cancel_order",
    "change_address",
]


@pytest.fixture
def fake_store(monkeypatch: pytest.MonkeyPatch) -> FakeStore:
    store = FakeStore()
    monkeypatch.setattr(store_module, "connector_factory", lambda *_a: store)
    return store


def _setup(db: Session, *, autonomy: str = "autonomous", limits: dict[str, Any] | None = None):  # type: ignore[no-untyped-def]
    tenant_id, bot = make_tenant_bot(db)
    conversation = make_conversation(db, tenant_id, bot)
    enable_agent(db, tenant_id, autonomy=autonomy, tools=WRITE_TOOLS, limits=limits or {})
    return tenant_id, bot, conversation


def _say(db: Session, tenant_id: Any, bot: Any, conversation: Any, text: str, *steps: Any):  # type: ignore[no-untyped-def]
    message = append_message(db, conversation, sender_type="visitor", text=text)
    model = Script(list(steps))
    reply = hook.live_reply(
        db,
        settings=agent_settings(),
        tenant_id=tenant_id,
        bot=bot,
        conversation=conversation,
        visitor_message=message,
        question=text,
        history=[],
        language="en",
        model=model,
        knowledge=lambda q: knowledge_reply(),
    )
    db.commit()
    return reply, model


def _verify(db: Session, tenant_id: Any, conversation: Any, level: int = L1) -> None:
    now = datetime.now(UTC)
    db.add(
        AgentVerification(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            contact_id=conversation.contact_id,
            store_customer_id="c1",
            level=level,
            method="test",
            verified_at=now,
            expires_at=now + timedelta(days=1),
            l2_until=now + timedelta(minutes=30) if level == L2 else None,
        )
    )
    db.commit()


def _code(action: AgentAction) -> str:
    return signing.confirm_code(KEY, action.id)


def _order_steps() -> list[Any]:
    return [
        {"tool": "search_products", "args": {"query": "burger"}},
        {"tool": "place_order", "args": {"lines": [{"product": "P1", "quantity": 2}]}},
        {"reply": "I've prepared your order."},
    ]


# --- live replies and handover -------------------------------------------------------------


def test_live_reply_and_turn_log(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    reply, _ = _say(
        db,
        tenant_id,
        bot,
        conversation,
        "hours?",
        {"tool": "search_knowledge", "args": {"query": "hours"}},
        {"reply": "10am to 11pm."},
    )
    assert reply.answer == "10am to 11pm." and reply.can_answer and reply.kind == "answer"
    turn = db.scalar(select(AgentTurn))
    assert (
        turn is not None
        and turn.mode == "autonomous"
        and reply.trace["agent_turn_id"] == str(turn.id)
    )


def test_live_handover_reply_kind(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    reply, _ = _say(
        db, tenant_id, bot, conversation, "human please", {"handover": "customer_asked"}
    )
    assert reply.kind == "agent_handover" and reply.needs_human and not reply.can_answer


def test_handoff_rule_always_hands_over_agent_handover(db: Session) -> None:
    from app.inbox.handoff import decide_handoff

    tenant_id, bot, conversation = _setup(db)
    bot.config = {"handoff_enabled": False}
    decision = decide_handoff(
        db,
        bot=bot,
        conversation=conversation,
        question="x",
        language="en",
        reply_kind="agent_handover",
        can_answer=False,
    )
    assert decision is not None and decision.reason == "agent_handover"


# --- place_order: propose, confirm, exactly once -------------------------------------------


def test_order_proposal_then_confirm_runs_once(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    reply, _ = _say(db, tenant_id, bot, conversation, "2 burger boxes please", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None and action.status == "proposed"
    assert "2 x Classic Burger Box" in action.summary and "360.00 EGP" in action.summary
    code = _code(action)
    # One open request: a plain yes is asked for, the code still works.
    assert "Reply YES to confirm" in reply.answer and action.summary in reply.answer
    assert code not in reply.answer
    assert "create_draft_order" not in fake_store.calls  # nothing happens before confirming

    done, model = _say(db, tenant_id, bot, conversation, f"yes {code}")
    assert model.seen == []  # confirmation never goes through the model
    db.refresh(action)
    assert action.status == "done" and action.confirmed_via == "customer_code"
    assert "https://shop.example.test/checkout/" in done.answer
    assert fake_store.calls.count("create_draft_order") == 1

    again, model2 = _say(db, tenant_id, bot, conversation, f"YES {code}")
    assert fake_store.calls.count("create_draft_order") == 1  # no second order
    assert "already confirmed" in again.answer and model2.seen == []


def test_arabic_confirmation(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _say(db, tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    _say(db, tenant_id, bot, conversation, f"نعم {_code(action)}")
    db.refresh(action)
    assert action.status == "done"


@pytest.mark.parametrize("text", ["YES 0000x", "yes", "I said yes 1234 earlier", "YES 12345"])
def test_non_codes_are_not_confirmations(text: str) -> None:
    assert ledger.parse_confirmation(text) is None


def test_wrong_code_does_not_confirm(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _say(db, tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    wrong = "0000" if _code(action) != "0000" else "1111"
    _say(db, tenant_id, bot, conversation, f"YES {wrong}", {"reply": "Which order do you mean?"})
    db.refresh(action)
    assert action.status == "proposed"


def test_code_from_another_conversation_does_not_confirm(
    db: Session, fake_store: FakeStore
) -> None:
    tenant_id, bot, conversation = _setup(db)
    _say(db, tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    other = make_conversation(db, tenant_id, bot)
    _say(db, tenant_id, bot, other, f"YES {_code(action)}", {"reply": "ok"})
    db.refresh(action)
    assert action.status == "proposed"


def test_expired_proposal(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _say(db, tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    action.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    reply, _ = _say(db, tenant_id, bot, conversation, f"YES {_code(action)}")
    db.refresh(action)
    assert action.status == "expired" and "expired" in reply.answer


def test_model_cannot_confirm_or_claim_done(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _say(db, tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    # The model writes the code itself, and a fake "done": nothing runs.
    _say(
        db,
        tenant_id,
        bot,
        conversation,
        "is it done?",
        {"reply": f"YES {_code(action)} - your order is placed"},
    )
    db.refresh(action)
    assert action.status == "proposed" and "create_draft_order" not in fake_store.calls


def test_same_proposal_is_not_doubled(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _say(db, tenant_id, bot, conversation, "order", *_order_steps())
    _say(db, tenant_id, bot, conversation, "order again", *_order_steps())
    assert db.scalar(select(func.count()).select_from(AgentAction)) == 1


def test_variant_choice_and_stock(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _, model = _say(
        db,
        tenant_id,
        bot,
        conversation,
        "chicken",
        {"tool": "search_products", "args": {"query": "chicken"}},
        {"tool": "place_order", "args": {"lines": [{"product": "P1", "quantity": 1}]}},
        {"reply": "Small or large?"},
    )
    assert "choose_variant" in model.seen[2][-1]["content"]
    tenant2, bot2, conv2 = _setup(db)
    _, model2 = _say(
        db,
        tenant2,
        bot2,
        conv2,
        "large chicken",
        {"tool": "search_products", "args": {"query": "chicken"}},
        {
            "tool": "place_order",
            "args": {"lines": [{"product": "P1", "variant": "Large", "quantity": 1}]},
        },
        {"reply": "Sorry, out of stock."},
    )
    assert "out_of_stock" in model2.seen[2][-1]["content"]
    assert db.scalar(select(func.count()).select_from(AgentAction)) == 0


@pytest.mark.parametrize(
    "limits,code",
    [
        ({"max_order_value": 100}, "order_over_limit"),
        ({"max_items": 1}, "order_over_limit"),
        ({"orders_per_contact_day": 0}, "order_limit"),
    ],
)
def test_business_limits_hand_over(
    db: Session, fake_store: FakeStore, limits: dict[str, int], code: str
) -> None:
    tenant_id, bot, conversation = _setup(db, limits=limits)
    reply, _ = _say(db, tenant_id, bot, conversation, "order", *_order_steps())
    assert reply.kind == "agent_handover" and reply.trace["agent_handover_reason"] == code
    assert db.scalar(select(func.count()).select_from(AgentAction)) == 0


def test_shadow_proposes_nothing(db: Session) -> None:
    ctx = context(db, autonomy="shadow", tools=WRITE_TOOLS, store=FakeStore())
    result = run_agent(ctx, question="order", history=[], model=Script(_order_steps()))
    assert result.steps[1]["outcome"] == "shadow_skipped"
    assert db.scalar(select(func.count()).select_from(AgentAction)) == 0


# --- cancel / change address: level 2, ownership, window, unknown outcome --------------------


def test_cancel_needs_level_2(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _verify(db, tenant_id, conversation, L1)
    _, model = _say(
        db,
        tenant_id,
        bot,
        conversation,
        "cancel 1001",
        {"tool": "find_my_orders", "args": {}},
        {"tool": "cancel_order", "args": {"order": "O1"}},
        {"reply": "I need to verify you first."},
    )
    assert "needs_verification" in model.seen[2][-1]["content"]
    assert db.scalar(select(func.count()).select_from(AgentAction)) == 0


def _cancel_flow(db: Session, fake_store: FakeStore, **limits: Any):  # type: ignore[no-untyped-def]
    tenant_id, bot, conversation = _setup(db, limits=limits)
    _verify(db, tenant_id, conversation, L2)
    fake_store.orders["o1"] = replace(
        fake_store.orders["o1"], created_at=datetime.now(UTC).isoformat()
    )
    reply, model = _say(
        db,
        tenant_id,
        bot,
        conversation,
        "cancel 1001",
        {"tool": "find_my_orders", "args": {}},
        {"tool": "cancel_order", "args": {"order": "O1"}},
        {"reply": "Please confirm the cancellation."},
    )
    return tenant_id, bot, conversation, reply, model


def test_cancel_with_level_2_and_confirm(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation, reply, _ = _cancel_flow(db, fake_store)
    action = db.scalar(select(AgentAction))
    assert action is not None and action.summary.startswith("Cancel order #1001")
    done, _ = _say(db, tenant_id, bot, conversation, f"YES {_code(action)}")
    assert fake_store.orders["o1"].status == "cancelled" and done.answer.startswith("Done:")


def test_cancel_outside_window(db: Session, fake_store: FakeStore) -> None:
    *_, model = _cancel_flow(db, fake_store, cancel_window_hours=0)
    assert "outside_cancel_window" in model.seen[2][-1]["content"]


def test_cancel_other_customers_order_refused(db: Session, fake_store: FakeStore) -> None:
    from app.agent import refs

    tenant_id, bot, conversation = _setup(db)
    _verify(db, tenant_id, conversation, L2)
    refs.issue(db, tenant_id, conversation.id, "order", "o3")  # Omar's order
    _, model = _say(
        db,
        tenant_id,
        bot,
        conversation,
        "cancel",
        {"tool": "cancel_order", "args": {"order": "O1"}},
        {"reply": "no"},
    )
    assert "unknown_ref" in model.seen[1][-1]["content"]
    assert fake_store.orders["o3"].status == "open"


def test_unknown_outcome_rereads_the_store(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation, *_ = _cancel_flow(db, fake_store)
    action = db.scalar(select(AgentAction))
    assert action is not None
    fake_store.unknown_next = True  # applied, then the connection drops
    done, _ = _say(db, tenant_id, bot, conversation, f"YES {_code(action)}")
    db.refresh(action)
    assert action.status == "done" and action.result_code == "REREAD_APPLIED"
    assert fake_store.calls.count("cancel_order") == 1  # never retried blindly


def test_store_refusal_hands_over(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation, *_ = _cancel_flow(db, fake_store)
    action = db.scalar(select(AgentAction))
    assert action is not None
    fake_store.orders["o1"] = replace(fake_store.orders["o1"], cancellable=False)
    reply, _ = _say(db, tenant_id, bot, conversation, f"YES {_code(action)}")
    db.refresh(action)
    assert action.status == "failed" and action.result_code == "NOT_CANCELLABLE"
    assert reply.kind == "agent_handover"


def test_change_address(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _verify(db, tenant_id, conversation, L2)
    _say(
        db,
        tenant_id,
        bot,
        conversation,
        "new address",
        {"tool": "find_my_orders", "args": {}},
        {
            "tool": "change_address",
            "args": {
                "order": "O1",
                "name": "Mona A.",
                "line1": "5 Sea Rd",
                "city": "Alexandria",
                "country": "eg",
            },
        },
        {"reply": "Please confirm."},
    )
    action = db.scalar(select(AgentAction))
    assert action is not None and "5 Sea Rd" in action.summary
    _say(db, tenant_id, bot, conversation, f"YES {_code(action)}")
    address = fake_store.orders["o1"].shipping_address
    assert address is not None and address.line1 == "5 Sea Rd" and address.country == "EG"


# --- supervised: staff approve / reject ----------------------------------------------------


def test_supervised_waits_for_staff_then_approve(
    v2_app: FastAPI, db: Session, fake_store: FakeStore
) -> None:
    org = build_org(v2_app, db, "Sup")
    v2_app.dependency_overrides[get_settings] = lambda: agent_settings()
    _, bot = make_tenant_bot(db, tenant_id=org.tenant_id)
    conversation = make_conversation(db, org.tenant_id, bot)
    enable_agent(db, org.tenant_id, autonomy="supervised", tools=WRITE_TOOLS)
    _say(db, org.tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    waiting, _ = _say(db, org.tenant_id, bot, conversation, f"YES {_code(action)}")
    db.refresh(action)
    assert action.status == "confirmed" and "team" in waiting.answer
    assert "create_draft_order" not in fake_store.calls

    viewer = org.people["viewer"] if "viewer" in org.people else None
    url = f"/api/v1/agent/{org.tenant_id}/actions/{action.id}/approve"
    if viewer is not None:
        assert viewer.client.post(url, headers=csrf_headers(viewer.client)).status_code == 404
    agent = org.people["agent"]
    response = agent.client.post(url, headers=csrf_headers(agent.client))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "done"
    assert agent.client.post(url, headers=csrf_headers(agent.client)).status_code == 409  # once
    last = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.desc())
    ).first()
    assert last is not None and "checkout" in last.text


def test_supervised_reject(v2_app: FastAPI, db: Session, fake_store: FakeStore) -> None:
    org = build_org(v2_app, db, "Rej")
    v2_app.dependency_overrides[get_settings] = lambda: agent_settings()
    _, bot = make_tenant_bot(db, tenant_id=org.tenant_id)
    conversation = make_conversation(db, org.tenant_id, bot)
    enable_agent(db, org.tenant_id, autonomy="supervised", tools=WRITE_TOOLS)
    _say(db, org.tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    _say(db, org.tenant_id, bot, conversation, f"YES {_code(action)}")
    admin = org.people["admin"]
    response = admin.client.post(
        f"/api/v1/agent/{org.tenant_id}/actions/{action.id}/reject",
        headers=csrf_headers(admin.client),
    )
    assert response.status_code == 200 and response.json()["result_code"] == "REJECTED"
    assert "create_draft_order" not in fake_store.calls


# --- end to end through the real channel turn ----------------------------------------------


def test_live_channel_turn_end_to_end(
    client: Any, app: FastAPI, db: Session, monkeypatch: pytest.MonkeyPatch, fake_store: FakeStore
) -> None:
    from pydantic import SecretStr

    import app.chat.conversations as chat_conversations
    from app.db.models import Bot, Conversation
    from tests.conftest import build_test_settings
    from tests.test_channel_events import _connection, _post_received, _run_event

    connection_id, secret = _connection(app, db)
    bot = db.scalar(select(Bot))
    assert bot is not None
    enable_agent(db, bot.tenant_id, autonomy="autonomous", tools=WRITE_TOOLS)
    script = Script(
        [
            {"tool": "search_products", "args": {"query": "burger"}},
            {
                "reply": "Classic Burger Box, 180 EGP: https://shop.example.test/products/classic-burger-box"
            },
        ]
    )
    monkeypatch.setattr(chat_conversations, "default_model", lambda _bot: script)
    settings = build_test_settings(
        chat_stub_model=True, agent_enabled=True, agent_signing_key=SecretStr(KEY)
    )
    _post_received(
        client, connection_id, secret, event_id="evt-live", external_message_id="msg-live"
    )
    _run_event(db, "evt-live", settings=settings)
    reply = db.scalar(select(Message).where(Message.sender_type == "ai"))
    assert reply is not None and "180 EGP" in reply.text
    assert "https://shop.example.test/products/classic-burger-box" in reply.text  # link kept

    # A handover from the agent puts the conversation in the human queue.
    script.replies = [{"handover": "upset", "summary": "angry"}]
    _post_received(
        client, connection_id, secret, event_id="evt-live2", external_message_id="msg-live2"
    )
    _run_event(db, "evt-live2", settings=settings)
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    db.refresh(conversation)
    assert (
        conversation.status == "waiting_human" and conversation.handoff_reason == "agent_handover"
    )


# --- limits, retries and the durable ledger ------------------------------------------------


def _propose_order(db, tenant_id, bot, conversation, quantity: int = 1) -> AgentAction:  # type: ignore[no-untyped-def]
    before = set(db.scalars(select(AgentAction.id)).all())
    reply, _ = _say(
        db,
        tenant_id,
        bot,
        conversation,
        "order please",
        {"tool": "search_products", "args": {"query": "burger"}},
        {"tool": "place_order", "args": {"lines": [{"product": "P1", "quantity": quantity}]}},
        {"reply": "Please confirm."},
    )
    rows = db.scalars(select(AgentAction)).all()
    new = [a for a in rows if a.id not in before]
    return new[0] if new else max(rows, key=lambda a: a.updated_at)


def _confirm(db, tenant_id, bot, conversation, action: AgentAction) -> str:  # type: ignore[no-untyped-def]
    reply, _ = _say(db, tenant_id, bot, conversation, f"YES {_code(action)}")
    return reply.answer


def test_daily_limit_holds_with_several_waiting_proposals(
    db: Session, fake_store: FakeStore
) -> None:
    tenant_id, bot, conversation = _setup(db, limits={"orders_per_contact_day": 1})
    actions = [_propose_order(db, tenant_id, bot, conversation, q) for q in (1, 2, 3)]
    for action in actions:
        _confirm(db, tenant_id, bot, conversation, action)
    for action in actions:
        db.refresh(action)
    assert [a.status for a in actions] == ["done", "failed", "failed"]
    assert actions[1].result_code == "ORDER_LIMIT_REACHED"


def test_same_items_can_be_ordered_again(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    first = _propose_order(db, tenant_id, bot, conversation)
    _confirm(db, tenant_id, bot, conversation, first)
    second = _propose_order(db, tenant_id, bot, conversation)
    assert second.id != first.id and second.status == "proposed"
    _confirm(db, tenant_id, bot, conversation, second)
    db.refresh(second)
    assert second.status == "done" and second.idempotency_key != first.idempotency_key


def test_failed_action_can_be_confirmed_on_a_second_try(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    action = _propose_order(db, tenant_id, bot, conversation)
    action.status, action.result_code = "failed", "TIMEOUT"
    db.commit()
    again = _propose_order(db, tenant_id, bot, conversation)
    assert again.id == action.id and again.status == "proposed" and again.result_code is None
    _confirm(db, tenant_id, bot, conversation, again)
    db.refresh(again)
    assert again.status == "done"


def test_done_action_survives_a_later_rollback(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    action = _propose_order(db, tenant_id, bot, conversation)
    outcome, _ = ledger.confirm_by_code(
        db,
        key=KEY,
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        code=_code(action),
        autonomy="autonomous",
        connector=fake_store,
        now=datetime.now(UTC),
    )
    assert outcome.status == "done"
    db.rollback()  # the rest of the turn failed
    db.refresh(action)
    assert action.status == "done"
    assert "already confirmed" in _confirm(db, tenant_id, bot, conversation, action)


def test_stuck_running_action_is_listed_as_unknown(
    v2_app: FastAPI, db: Session, fake_store: FakeStore
) -> None:
    org = build_org(v2_app, db, "Stuck")
    v2_app.dependency_overrides[get_settings] = lambda: agent_settings()
    _, bot = make_tenant_bot(db, tenant_id=org.tenant_id)
    conversation = make_conversation(db, org.tenant_id, bot)
    now = datetime.now(UTC)
    db.add(
        AgentAction(
            tenant_id=org.tenant_id,
            conversation_id=conversation.id,
            tool="place_order",
            arguments={},
            summary="s",
            status="running",
            idempotency_key="stuck",
            expires_at=now,
            updated_at=now - timedelta(hours=1),
        )
    )
    db.commit()
    owner = org.people["owner"].client
    url = f"/api/v1/agent/{org.tenant_id}/actions"
    assert owner.get(url).json()["items"][0]["status"] == "unknown"
    assert len(owner.get(url, params={"status": "unknown"}).json()["items"]) == 1
    assert owner.get(url, params={"status": "running"}).json()["items"] == []


# --- plain yes, clear reasons and the handover summary -------------------------------------


def _chat(db, tenant_id, bot, conversation, text: str, *steps: Any):  # type: ignore[no-untyped-def]
    """``_say`` plus the message the customer gets, as the real turn stores it."""
    reply, model = _say(db, tenant_id, bot, conversation, text, *steps)
    sent = append_message(db, conversation, sender_type="ai", text=reply.answer)
    db.commit()
    return reply, model, sent


@pytest.mark.parametrize("word", ["yes", "Yes!", "ok", "نعم", "أيوه", "ايوة", "تمام", "اه."])
def test_plain_yes_confirms_the_only_request(db: Session, fake_store: FakeStore, word: str) -> None:
    tenant_id, bot, conversation = _setup(db)
    _chat(db, tenant_id, bot, conversation, "order", *_order_steps())
    reply, model, _ = _chat(db, tenant_id, bot, conversation, word)
    action = db.scalar(select(AgentAction))
    assert action is not None and action.status == "done"
    assert action.confirmed_via == "customer_yes" and model.seen == []
    assert "https://shop.example.test/checkout/" in reply.answer
    # Saying yes again orders nothing more: it goes to the agent as a normal message.
    _, model, _ = _chat(db, tenant_id, bot, conversation, word, {"reply": "Anything else?"})
    assert len(model.seen) == 1 and fake_store.calls.count("create_draft_order") == 1


@pytest.mark.parametrize(
    "text", ["yes but make it 3", "no", "لا", "yes?", "is it ok", "ok how much is delivery", ""]
)
def test_other_answers_are_not_a_plain_yes(text: str) -> None:
    assert not ledger.is_plain_yes(text)


@pytest.mark.parametrize("between", ["agent_reply", "staff", "failed_send", "expired", "too_early"])
def test_plain_yes_needs_the_summary_to_be_the_last_message(
    db: Session, fake_store: FakeStore, between: str
) -> None:
    tenant_id, bot, conversation = _setup(db)
    _, _, sent = _chat(db, tenant_id, bot, conversation, "order", *_order_steps())
    action = db.scalar(select(AgentAction))
    assert action is not None
    if between == "agent_reply":
        _chat(db, tenant_id, bot, conversation, "hours?", {"reply": "Do you want the address?"})
    elif between == "staff":
        append_message(db, conversation, sender_type="agent", text="Shall I call you?")
    elif between == "failed_send":
        sent.delivery_status = "failed"
    elif between == "expired":
        action.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    else:
        sent.created_at = datetime.now(UTC) + timedelta(minutes=1)
    db.commit()
    _, model = _say(db, tenant_id, bot, conversation, "yes", {"reply": "What would you like?"})
    db.refresh(action)
    assert action.status == "proposed" and len(model.seen) == 1
    assert "create_draft_order" not in fake_store.calls


def test_two_open_requests_need_the_code(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _chat(db, tenant_id, bot, conversation, "order", *_order_steps())
    changed = _order_steps()
    changed[1] = {"tool": "place_order", "args": {"lines": [{"product": "P1", "quantity": 3}]}}
    reply, _, _ = _chat(db, tenant_id, bot, conversation, "make it 3", *changed)
    newest = db.scalar(select(AgentAction).where(AgentAction.summary.contains("3 x")))
    assert newest is not None and f"YES {_code(newest)}" in reply.answer
    _chat(db, tenant_id, bot, conversation, "yes", {"reply": "Please send the code."})
    assert "create_draft_order" not in fake_store.calls
    _chat(db, tenant_id, bot, conversation, f"yes {_code(newest)}")
    db.refresh(newest)
    assert newest.status == "done" and fake_store.calls.count("create_draft_order") == 1


def test_plain_yes_from_another_conversation(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db)
    _chat(db, tenant_id, bot, conversation, "order", *_order_steps())
    other = make_conversation(db, tenant_id, bot)
    _say(db, tenant_id, bot, other, "yes", {"reply": "Hello"})
    assert "create_draft_order" not in fake_store.calls


def test_supervised_plain_yes_still_waits_for_staff(db: Session, fake_store: FakeStore) -> None:
    tenant_id, bot, conversation = _setup(db, autonomy="supervised")
    _chat(db, tenant_id, bot, conversation, "order", *_order_steps())
    reply, _, _ = _chat(db, tenant_id, bot, conversation, "yes")
    action = db.scalar(select(AgentAction))
    assert action is not None and action.status == "confirmed" and "team" in reply.answer
    assert "create_draft_order" not in fake_store.calls


def test_arabic_summary_and_answer(db: Session, fake_store: FakeStore) -> None:
    ctx = context(db, autonomy="autonomous", tools=WRITE_TOOLS, store=fake_store)
    ctx.language = "ar"
    result = run_agent(ctx, question="عايز اتنين", history=[], model=Script(_order_steps()))
    summary = result.proposals[0]["summary"]
    assert summary.startswith("طلب جديد: 2 x Classic Burger Box") and "360.00 EGP" in summary
    assert "Place an order" not in summary


def test_every_text_exists_in_both_languages() -> None:
    from app.agent import messages

    for table in (messages.TEXTS, messages.REFUSALS, messages.SUMMARIES):
        assert all(set(entry) == {"en", "ar"} for entry in table.values())


@pytest.mark.parametrize(
    ("code", "language", "expected"),
    [
        ("NOT_CANCELLABLE", "en", "can no longer be cancelled"),
        ("OUT_OF_STOCK", "ar", "لم يعد متوفراً"),
        ("USER_ERROR_X9", "en", "could not do this"),
        (None, "ar", "لم يتمكن المتجر"),
    ],
)
def test_refusals_are_plain_words(code: str | None, language: str, expected: str) -> None:
    from app.agent import messages

    said = messages.text("action_refused", language, reason=messages.refusal(code, language))
    assert expected in said and (code or "None").lower() not in said.lower()


def test_failed_request_tells_the_customer_and_the_staff(
    db: Session, fake_store: FakeStore
) -> None:
    tenant_id, bot, conversation, *_ = _cancel_flow(db, fake_store)
    action = db.scalar(select(AgentAction))
    assert action is not None
    fake_store.orders["o1"] = replace(fake_store.orders["o1"], cancellable=False)
    reply, _ = _say(db, tenant_id, bot, conversation, f"YES {_code(action)}")
    assert "can no longer be cancelled" in reply.answer
    assert "not_cancellable" not in reply.answer.lower()
    assert reply.trace["agent_keep_answer"] is True
    turn = db.scalars(select(AgentTurn).order_by(AgentTurn.created_at.desc())).first()
    assert turn is not None and turn.handover_summary is not None
    assert "#1001" in turn.handover_summary and "NOT_CANCELLABLE" in turn.handover_summary


def test_staff_see_the_handover_summary(
    v2_app: FastAPI, db: Session, fake_store: FakeStore
) -> None:
    org = build_org(v2_app, db, "Sum")
    v2_app.dependency_overrides[get_settings] = lambda: agent_settings()
    _, bot = make_tenant_bot(db, tenant_id=org.tenant_id)
    conversation = make_conversation(db, org.tenant_id, bot)
    enable_agent(db, org.tenant_id, autonomy="supervised", tools=WRITE_TOOLS)
    summary = "Wants order 1001 today. Checked: still being packed."
    reply, _ = _say(
        db,
        org.tenant_id,
        bot,
        conversation,
        "get me a person",
        {"handover": "customer_asked", "summary": summary},
    )
    assert summary not in reply.answer  # staff only
    response = org.people["agent"].client.get(
        f"/api/v1/agent/{org.tenant_id}/conversations/{conversation.id}/turns"
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["handover_summary"] == summary


@pytest.mark.parametrize("refused", [False, True])
def test_plain_yes_through_the_real_channel_turn(
    client: Any,
    app: FastAPI,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    fake_store: FakeStore,
    refused: bool,
) -> None:
    from pydantic import SecretStr

    import app.chat.conversations as chat_conversations
    from app.agent.connectors.base import StoreRefused
    from app.db.models import Bot, Conversation
    from tests.conftest import build_test_settings
    from tests.test_channel_events import _connection, _post_received, _run_event

    connection_id, secret = _connection(app, db)
    bot = db.scalar(select(Bot))
    assert bot is not None
    enable_agent(db, bot.tenant_id, autonomy="autonomous", tools=WRITE_TOOLS)
    script = Script(_order_steps())
    monkeypatch.setattr(chat_conversations, "default_model", lambda _bot: script)
    settings = build_test_settings(
        chat_stub_model=True, agent_enabled=True, agent_signing_key=SecretStr(KEY)
    )
    for number, text in enumerate(("2 burger boxes please", "yes")):
        if refused and text == "yes":

            def refuse(*_a: Any, **_k: Any) -> None:
                raise StoreRefused("OUT_OF_STOCK")

            monkeypatch.setattr(fake_store, "create_draft_order", refuse)
        name = f"evt-yes-{number}"
        _post_received(
            client, connection_id, secret, event_id=name, external_message_id=name, text=text
        )
        _run_event(db, name, settings=settings)
    said = db.scalars(
        select(Message.text).where(Message.sender_type == "ai").order_by(Message.created_at)
    ).all()
    # An account connected through Many has no buttons: numbered list, and "yes" still works.
    assert said[0].endswith("Reply with a number:\n1. Yes\n2. Change it\n3. No")
    conversation = db.scalar(select(Conversation))
    assert conversation is not None
    db.refresh(conversation)
    if refused:
        assert "out of stock now" in said[1]  # not the generic handoff text
        assert conversation.status == "waiting_human"
    else:
        assert "https://shop.example.test/checkout/" in said[1]
        assert conversation.status != "waiting_human"
