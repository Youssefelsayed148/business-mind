"""v2 agent buttons and choices: what is stored, what a tap may do, and how each channel
sends them. Fake store, scripted model and a mock Graph transport only."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.chat.conversations as chat
from app.agent import options
from app.agent import store as store_module
from app.agent.connectors.fake import FakeStore
from app.agent.loop import run_agent
from app.channels.outbound import enqueue_message
from app.chat import streaming
from app.chat.conversations import append_message, option_buttons
from app.db.models import AgentAction, AgentTurn, Conversation, Message
from app.meta.graph.testing import MockGraphTransport
from tests import test_meta_facebook_messaging as fb
from tests import test_meta_whatsapp_messaging as wa
from tests.agent_helpers import (
    KEY,
    Script,
    agent_settings,
    context,
    enable_agent,
    make_conversation,
    make_tenant_bot,
)
from tests.test_channel_events import _run_event

TOOLS = ["search_products", "get_product", "place_order"]


@pytest.fixture
def fake_store(monkeypatch: pytest.MonkeyPatch) -> FakeStore:
    store = FakeStore()
    monkeypatch.setattr(store_module, "connector_factory", lambda *_a: store)
    return store


def _order(quantity: int = 2) -> list[Any]:
    return [
        {"tool": "search_products", "args": {"query": "burger"}},
        {"tool": "place_order", "args": {"lines": [{"product": "P1", "quantity": quantity}]}},
        {"reply": "Here is your order."},
    ]


class Site:
    """A website conversation driven through the real visitor turn."""

    def __init__(self, db: Session, autonomy: str = "autonomous") -> None:
        self.db = db
        self.tenant_id, self.bot = make_tenant_bot(db)
        self.conversation = make_conversation(db, self.tenant_id, self.bot)
        enable_agent(db, self.tenant_id, autonomy=autonomy, tools=TOOLS)

    def say(
        self,
        text: str,
        *steps: Any,
        option: str | None = None,
        conversation: Conversation | None = None,
    ) -> dict[str, Any]:
        self.model = Script(list(steps))
        turn = chat.visitor_chat_turn(
            self.db,
            tenant_id=self.tenant_id,
            bot=self.bot,
            conversation=conversation or self.conversation,
            question=text,
            model=self.model,
            settings=agent_settings(),
            option_id=option,
        )
        ai = turn["ai_message"]
        assert isinstance(ai, dict)
        return ai

    def action(self) -> AgentAction:
        row = self.db.scalars(select(AgentAction).order_by(AgentAction.updated_at.desc())).first()
        assert row is not None
        self.db.refresh(row)
        return row


def _tap(site: Site, shown: dict[str, Any], index: int, *steps: Any) -> dict[str, Any]:
    button = shown["options"][index]
    return site.say(button["label"], *steps, option=button["id"])


# --- confirm buttons ---------------------------------------------------------------------


def test_yes_button_confirms_once(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    shown = site.say("2 burger boxes", *_order())
    assert [o["label"] for o in shown["options"]] == ["Yes", "Change it", "No"]
    assert set(shown["options"][0]) == {"id", "label"}
    done = _tap(site, shown, 0)
    assert "https://shop.example.test/checkout/" in done["text"] and site.model.seen == []
    assert site.action().status == "done" and site.action().confirmed_via == "customer_button"
    assert done["options"] == []
    again = _tap(site, shown, 0)
    assert "already confirmed" in again["text"] and site.model.seen == []
    assert fake_store.calls.count("create_draft_order") == 1


def test_no_closes_the_request(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    shown = site.say("2 burger boxes", *_order())
    assert "won't go ahead" in _tap(site, shown, 2)["text"]
    assert (site.action().status, site.action().result_code) == ("expired", "DECLINED")
    assert "closed" in _tap(site, shown, 0)["text"]
    assert "create_draft_order" not in fake_store.calls


def test_change_then_the_new_request_is_the_only_one(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    first = site.say("2 burger boxes", *_order())
    assert "change" in _tap(site, first, 1)["text"]
    second = site.say("make it 3", *_order(3))
    assert "3 x" in second["text"] and "Reply YES to confirm" in second["text"]
    assert "closed" in _tap(site, first, 0)["text"]  # the old Yes does nothing
    assert "create_draft_order" not in fake_store.calls
    _tap(site, second, 0)
    assert fake_store.calls.count("create_draft_order") == 1


def test_each_yes_belongs_to_its_own_request(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    first = site.say("2 burger boxes", *_order())
    second = site.say("and another 3", *_order(3))
    assert "Tap Yes to confirm, or reply: YES " in second["text"]
    _tap(site, first, 0)
    done = db.scalars(select(AgentAction).where(AgentAction.status == "done")).all()
    assert len(done) == 1 and "2 x" in done[0].summary


def test_old_button_after_the_same_request_is_shown_again(
    db: Session, fake_store: FakeStore
) -> None:
    site = Site(db)
    shown = site.say("2 burger boxes", *_order())
    action = site.action()
    action.created_at += timedelta(seconds=90)  # proposed again later, maybe at a new price
    db.commit()
    assert "older message" in _tap(site, shown, 0)["text"]
    assert site.action().status == "proposed" and "create_draft_order" not in fake_store.calls


def test_expired_button(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    shown = site.say("2 burger boxes", *_order())
    site.action().expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert "expired" in _tap(site, shown, 0)["text"]
    assert site.action().status == "expired"


def test_button_from_another_chat_confirms_nothing(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    shown = site.say("2 burger boxes", *_order())
    other = make_conversation(db, site.tenant_id, site.bot)
    yes = shown["options"][0]["id"]
    site.say("Yes", {"reply": "Hello"}, option=yes, conversation=other)
    assert len(site.model.seen) == 1 and site.action().status == "proposed"
    assert "create_draft_order" not in fake_store.calls


@pytest.mark.parametrize("bad", ["agent:yes:x:1", "agent:yes", "nonsense", "agent:pick:zz:0", ""])
def test_unknown_button_ids_never_confirm(db: Session, fake_store: FakeStore, bad: str) -> None:
    site = Site(db)
    site.say("2 burger boxes", *_order())
    site.say("Yes", {"reply": "Sorry?"}, option=bad)  # even though a typed yes would
    assert site.action().status == "proposed" and len(site.model.seen) == 1


def test_supervised_yes_waits_and_no_is_too_late(db: Session, fake_store: FakeStore) -> None:
    site = Site(db, autonomy="supervised")
    shown = site.say("2 burger boxes", *_order())
    assert "team" in _tap(site, shown, 0)["text"]
    assert site.action().status == "confirmed"
    assert "already confirmed" in _tap(site, shown, 2)["text"]
    assert site.action().status == "confirmed" and "create_draft_order" not in fake_store.calls


def test_typed_no_closes_and_typed_yes_confirms(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    site.say("2 burger boxes", *_order())
    assert "won't go ahead" in site.say("no.")["text"] and site.model.seen == []
    site.say("2 burger boxes", *_order())
    assert "checkout" in site.say("yes")["text"]


# --- choices offered by the model ----------------------------------------------------------


def test_choice_reaches_the_agent_as_its_label(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    shown = site.say("burger", {"reply": "Which size?", "options": ["Small", "Large"]})
    assert [o["label"] for o in shown["options"]] == ["Small", "Large"]
    _tap(site, shown, 1, {"reply": "Large it is."})
    assert site.model.seen[0][-1]["content"] == "Large"
    assert option_buttons(db.scalars(select(Message)).first()) == []  # type: ignore[arg-type]


def test_a_yes_written_by_the_model_never_confirms(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    site.say("2 burger boxes", *_order())
    shown = site.say("hm", {"reply": "Do you want fries?", "options": ["Yes", "No"]})
    _tap(site, shown, 0, {"reply": "Which fries?"})
    site.say("yes", {"reply": "Which fries?"})
    assert site.action().status == "proposed" and "create_draft_order" not in fake_store.calls


def test_proposal_ignores_the_models_own_options(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    steps = _order()
    steps[-1] = {"reply": "Here is your order.", "options": ["Pay now", "Cheaper"]}
    labels = [o["label"] for o in site.say("2 burger boxes", *steps)["options"]]
    assert labels == ["Yes", "Change it", "No"]


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (["S", "M", "s", " M "], ["S", "M"]),
        (["Only one"], []),
        ([str(n) for n in range(11)], []),
        ("S or M", []),
        ([1, {"a": 2}, None], []),
        (["Small", "https://evil.example.test/x"], []),
        (["Small", "call 01234567890"], []),
        (["Two\nlines", "B"], ["Two lines", "B"]),
    ],
)
def test_choices_are_checked_and_bad_ones_never_lose_the_reply(
    db: Session, given: Any, kept: list[str]
) -> None:
    ctx = context(db, autonomy="autonomous")
    result = run_agent(
        ctx, question="hi", history=[], model=Script([{"reply": "Which?", "options": given}])
    )
    assert result.outcome == "reply" and result.reply == "Which?" and result.choices == kept


def test_handover_has_no_buttons(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    assert site.say("a person please", {"handover": "customer_asked"})["options"] == []


def test_website_stream_never_shows_the_agents_steps(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    script = Script(_order())
    script.name, script.model = "stub", "stub"  # type: ignore[attr-defined]
    events: list[str] = []
    turn = streaming.StreamTurn(
        tenant_id=site.tenant_id,
        bot_id=site.bot.id,
        visitor_session_id=None,
        conversation_id=site.conversation.id,
        text="2 burger boxes",
        language_hint=None,
        settings=agent_settings(),
        model=script,
    )
    result = streaming.run_turn(turn, lambda kind, _data: events.append(kind), lambda: False)
    assert events == []
    assert [o["label"] for o in result["ai_message"]["options"]] == ["Yes", "Change it", "No"]


# --- numbered lists (channels without buttons) -------------------------------------------


@pytest.fixture
def numbers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(options, "has_buttons", lambda *_a: False)


@pytest.mark.parametrize("typed", ["1", " 1. ", "١", "1)"])
def test_number_confirms_the_listed_request(
    db: Session, fake_store: FakeStore, numbers: None, typed: str
) -> None:
    site = Site(db)
    shown = site.say("2 burger boxes", *_order())
    assert shown["text"].endswith("Reply with a number:\n1. Yes\n2. Change it\n3. No")
    assert shown["options"] == []  # nothing to tap: the text has the list
    assert "checkout" in site.say(typed)["text"]


def test_number_picks_a_choice_only_for_the_last_message(
    db: Session, fake_store: FakeStore, numbers: None
) -> None:
    site = Site(db)
    site.say("burger", {"reply": "Which size?", "options": ["Small", "Large"]})
    site.say("2", {"reply": "How many?"})
    assert site.model.seen[0][-1]["content"] == "Large"
    site.say("2", {"reply": "Two large."})  # now a quantity
    assert site.model.seen[0][-1]["content"] == "2"


def test_number_out_of_range_is_plain_text(
    db: Session, fake_store: FakeStore, numbers: None
) -> None:
    site = Site(db)
    site.say("2 burger boxes", *_order())
    site.say("7", {"reply": "Seven?"})
    assert site.model.seen[0][-1]["content"] == "7" and site.action().status == "proposed"


def test_a_number_on_a_channel_with_buttons_is_not_a_choice(
    db: Session, fake_store: FakeStore
) -> None:
    site = Site(db)
    site.say("burger", {"reply": "Which size?", "options": ["Small", "Large"]})
    site.say("2", {"reply": "Two?"})
    assert site.model.seen[0][-1]["content"] == "2"


@pytest.mark.parametrize(
    ("source", "channel", "native", "expected"),
    [
        ("website", "website", False, True),
        ("channel", "instagram", True, False),
        ("channel", "whatsapp", False, False),
    ],
)
def test_which_channels_have_buttons(
    db: Session, source: str, channel: str, native: bool, expected: bool
) -> None:
    settings = agent_settings(meta_native_enabled=native)
    row = Conversation(id=uuid4(), tenant_id=uuid4(), bot_id=uuid4(), source=source)
    row.channel = channel
    assert options.has_buttons(db, settings, row) is expected


# --- WhatsApp and Messenger, native -------------------------------------------------------


def _native(settings_overrides: dict[str, Any] | None = None) -> Any:
    return wa.meta_settings(
        agent_enabled=True, agent_signing_key=SecretStr(KEY), **(settings_overrides or {})
    )


def _ai(db: Session) -> list[Message]:
    return list(
        db.scalars(
            select(Message).where(Message.sender_type == "ai").order_by(Message.created_at)
        ).all()
    )


def test_whatsapp_buttons_there_and_back(
    app: FastAPI,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    fake_store: FakeStore,
) -> None:
    import app.meta.whatsapp.client as wa_client

    graph = MockGraphTransport()
    monkeypatch.setattr(wa_client, "transport_factory", lambda _config: graph)
    settings = _native()
    users, connection, account = wa.native_whatsapp(app, db, prefix="wa-btn", settings=settings)
    enable_agent(db, users.tenant_id, autonomy="autonomous", tools=TOOLS)
    script = Script(_order())
    monkeypatch.setattr(chat, "default_model", lambda _bot: script)

    wa.deliver(db, settings, account.external_id, wa.wa_message("wamid.IN1"))
    _run_event(db, wa.events(db, connection)[-1].event_id, settings=settings)
    [reply] = _ai(db)
    graph.reply({"messages": [{"id": "wamid.OUT1"}]})
    assert wa.run_send(db, settings, reply) is None
    sent = graph.last.json
    assert sent is not None and sent["type"] == "interactive"
    assert sent["interactive"]["type"] == "button"
    assert sent["interactive"]["body"]["text"] == reply.text
    buttons = [b["reply"] for b in sent["interactive"]["action"]["buttons"]]
    assert [b["title"] for b in buttons] == ["Yes", "Change it", "No"]
    assert all(len(b["id"]) <= 100 for b in buttons)

    tap = {
        "from": wa.WA,
        "id": "wamid.TAP",
        "timestamp": str(int(time.time())),
        "type": "interactive",
        "interactive": {"type": "button_reply", "button_reply": buttons[0]},
    }
    wa.deliver(db, settings, account.external_id, {"raw": tap})
    event = next(
        e for e in wa.events(db, connection) if e.payload is not None and e.payload.get("option_id")
    )
    _run_event(db, event.event_id, settings=settings)
    assert "https://shop.example.test/checkout/" in _ai(db)[-1].text
    action = db.scalar(select(AgentAction))
    assert action is not None
    db.refresh(action)
    assert action.confirmed_via == "customer_button"


def test_messenger_quick_replies_there_and_back(
    app: FastAPI,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    fake_store: FakeStore,
) -> None:
    import app.meta.facebook.client as fb_client

    graph = MockGraphTransport()
    monkeypatch.setattr(fb_client, "transport_factory", lambda _config: graph)
    settings = _native()
    users, connection, account = fb.native_page(app, db, prefix="fb-btn", settings=settings)
    enable_agent(db, users.tenant_id, autonomy="autonomous", tools=TOOLS)
    long_label = "Classic Burger Box with extra cheese"
    script = Script([{"reply": "Which one?", "options": [long_label, "Fries"]}])
    monkeypatch.setattr(chat, "default_model", lambda _bot: script)

    fb.deliver(db, settings, fb.PAGE, fb.fb_message("m_1", text="menu"))
    _run_event(db, fb.events(db, connection)[-1].event_id, settings=settings)
    [reply] = _ai(db)
    graph.reply({"message_id": "m_OUT"})
    assert fb.run_send(db, settings, reply) is None
    sent = graph.last.json
    assert sent is not None
    first, second = sent["message"]["quick_replies"]
    assert first["title"] == "Classic Burger Box…" and len(first["title"]) <= 20
    assert second["title"] == "Fries" and second["content_type"] == "text"

    script.replies = [{"reply": "Good choice."}]
    now = int(time.time() * 1000)
    message = {
        "mid": "m_TAP",
        "text": first["title"],
        "quick_reply": {"payload": first["payload"]},
    }
    body = {
        "object": "page",
        "entry": [
            {
                "id": fb.PAGE,
                "messaging": [{"sender": {"id": fb.PSID}, "timestamp": now, "message": message}],
            }
        ],
    }
    assert fb.deliver_webhook(db, settings, body) == ["processed"]
    _run_event(db, "messenger:m_TAP", settings=settings)
    assert script.seen[-1][-1]["content"] == long_label  # the full label, not the short title
    stored = db.scalar(select(Message).where(Message.channel_message_id == "m_TAP"))
    assert stored is not None and stored.text == long_label
    assert _ai(db)[-1].text == "Good choice."


def test_long_reply_keeps_buttons_under_the_last_part(app: FastAPI, db: Session) -> None:
    settings = _native()
    users, connection, _ = wa.native_whatsapp(app, db, prefix="wa-long", settings=settings)
    conversation = Conversation(
        tenant_id=users.tenant_id,
        bot_id=connection.bot_id,
        source="channel",
        channel="whatsapp",
        connection_id=connection.id,
        external_conversation_id=wa.WA,
        external_contact_id=wa.WA,
    )
    db.add(conversation)
    db.flush()
    message = append_message(
        db,
        conversation,
        sender_type="ai",
        text="word " * 300,
        options=options.choices(["A", "B"], "en"),
    )
    enqueue_message(db, conversation, message, settings)
    db.commit()
    parts = _ai(db)
    assert len(parts) == 2
    assert options.tappable(parts[0]) == [] and len(options.tappable(parts[1])) == 2


def test_choices_are_listed_for_staff(db: Session, fake_store: FakeStore) -> None:
    site = Site(db)
    site.say("burger", {"reply": "Which size?", "options": ["Small", "Large"]})
    turn = db.scalar(select(AgentTurn))
    assert turn is not None
    assert {"step": "options", "summary": "Small | Large"} in turn.steps
