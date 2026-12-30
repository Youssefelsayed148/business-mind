# ruff: noqa: F811 (pytest fixtures imported from the Instagram comment tests)
"""Automation messages in the inbox and the follow-card fixes (migration 0062).

A comment automation's comment, card, tap and message are stored in the person's conversation as
`automation` rows, never change a send, and stay out of Insights, unread counts and the bot's
"already answered" check.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.service import summary
from app.channels.inbound import _unanswered
from app.db.models import Conversation, Message
from app.meta.automations import recorder
from tests.test_channel_events import _run_event
from tests.test_meta_instagram_comments import (  # noqa: F401
    DM,
    FOLLOW_CHECK_JOB,
    IG_ACCOUNT,
    IGSID,
    PROMPT_JOB,
    REPLY_JOB,
    IgGraph,
    _engine,
    actions,
    campaign,
    comment_row,
    comment_webhook,
    deliver,
    graph,
    ig_webhook,
    jobs,
    meta_settings,
    native_instagram,
    run,
    tap,
)

CARD = "Follow us first\nTap the button once you follow"


def rows(db: Session) -> list[tuple[str, str, str | None]]:
    db.expire_all()
    return [
        (m.sender_type, m.text, (m.automation or {}).get("kind"))
        for m in db.scalars(select(Message).order_by(Message.created_at))
    ]


def one_conversation(db: Session) -> Conversation:
    db.expire_all()
    return db.scalars(select(Conversation)).one()


def test_follow_gate_is_recorded_labelled_and_left_out_of_insights(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    users, connection, account = native_instagram(app, db, prefix="aib-gate", settings=settings)
    row = campaign(db, account, mode="follow_prompt")
    deliver(db, settings, comment_webhook("c_1"))
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_card"})
    run(db, settings, jobs(db, PROMPT_JOB)[0])
    deliver(db, settings, tap(comment_row(db, "c_1")))
    graph.mock.reply({"is_user_follow_business": True})
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_final"})
    run(db, settings, jobs(db, FOLLOW_CHECK_JOB)[0])

    assert rows(db) == [
        ("automation", "What is the price?", "comment"),
        ("automation", CARD, "follow_card"),
        ("automation", "I'm following!", "tap"),
        ("automation", DM, "message"),
    ]
    conversation = one_conversation(db)
    assert conversation.automation_only is True and conversation.channel == "instagram"

    listed = users.call("admin", "GET", f"/api/v1/tenants/{users.tenant_id}/inbox").json()
    [item] = listed["conversations"]
    label = {"campaign_id": str(row.id), "name": row.name, "platform": "instagram"}
    assert item["automation"] == {**label, "kind": "message"}
    assert item["last_message"] == DM and item["unread_count"] == 0
    thread = users.call(
        "admin", "GET", f"/api/v1/tenants/{users.tenant_id}/conversations/{conversation.id}"
    ).json()
    assert [m["automation"]["kind"] for m in thread["messages"]] == [
        "comment",
        "follow_card",
        "tap",
        "message",
    ]

    def counts() -> tuple[int, int]:
        now = datetime.now(UTC)
        data = summary(
            db,
            tenant_id=users.tenant_id,
            bot_id=connection.bot_id,
            start=now - timedelta(days=1),
            end=now + timedelta(minutes=1),
        )
        return data["conversations"], data["messages"]

    assert counts() == (0, 0)
    # The person writes: same conversation, which now counts.
    deliver(db, settings, ig_webhook(IG_ACCOUNT, {"mid": "m_dm", "text": "Thanks"}))
    _run_event(db, "instagram:m_dm", settings=settings)
    assert one_conversation(db).automation_only is False
    assert counts() == (1, 1)


def test_someone_who_already_follows_gets_the_message_without_a_card(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    users, _connection, account = native_instagram(app, db, prefix="aib-known", settings=settings)
    campaign(db, account, mode="follow_prompt")
    deliver(db, settings, ig_webhook(IG_ACCOUNT, {"mid": "m_0", "text": "Hello"}))
    _run_event(db, "instagram:m_0", settings=settings)
    before = len(graph.mock.calls)
    deliver(db, settings, comment_webhook("c_k"))
    graph.mock.reply({"is_user_follow_business": True})
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_direct"})
    run(db, settings, jobs(db, PROMPT_JOB)[0])
    check, send = graph.mock.calls[before:]
    assert check.params == {"fields": "is_user_follow_business"}
    assert send.json == {"recipient": {"comment_id": "c_k"}, "message": {"text": DM}}
    assert comment_row(db, "c_k").status == "sent"
    assert "already_following_delivered" in actions(db, users.tenant_id)
    assert ("automation", DM, "message") in rows(db)


def test_known_person_not_confirmed_still_gets_the_card(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    _users, _connection, account = native_instagram(app, db, prefix="aib-nof", settings=settings)
    campaign(db, account, mode="follow_prompt")
    deliver(db, settings, ig_webhook(IG_ACCOUNT, {"mid": "m_0", "text": "Hello"}))
    _run_event(db, "instagram:m_0", settings=settings)
    deliver(db, settings, comment_webhook("c_n"))
    graph.mock.reply({"is_user_follow_business": False})
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_card"})
    run(db, settings, jobs(db, PROMPT_JOB)[0])
    assert "attachment" in graph.mock.last.json["message"]
    assert comment_row(db, "c_n").status == "prompt_sent"


def test_no_answer_from_meta_is_logged_apart_and_texts_fit_metas_limits(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    users, _connection, account = native_instagram(app, db, prefix="aib-none", settings=settings)
    row = campaign(db, account, mode="follow_prompt")
    row.follow_prompt_title = "T" * 200
    row.follow_prompt_button_label = "تابعتكم"
    row.follow_prompt_profile_label = "زيارة الحساب"
    db.commit()
    deliver(db, settings, comment_webhook("c_x"))
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_card"})
    run(db, settings, jobs(db, PROMPT_JOB)[0])
    element = graph.mock.last.json["message"]["attachment"]["payload"]["elements"][0]
    assert len(element["title"]) == 80
    assert [b["title"] for b in element["buttons"]] == ["زيارة الحساب", "تابعتكم"]
    deliver(db, settings, tap(comment_row(db, "c_x")))
    graph.mock.reply({})  # no follow status in the answer
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_card2"})
    run(db, settings, jobs(db, FOLLOW_CHECK_JOB)[0])
    log = actions(db, users.tenant_id)
    assert "follow_check_no_answer_reprompted" in log
    assert "follow_not_confirmed_reprompted" not in log
    assert comment_row(db, "c_x").status == "prompt_sent"


def test_recording_failure_never_changes_the_send(
    app: Any, db: Session, graph: IgGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = meta_settings()
    _users, _connection, account = native_instagram(app, db, prefix="aib-fail", settings=settings)
    row = campaign(db, account)
    deliver(db, settings, comment_webhook("c_f"))

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("inbox down")

    monkeypatch.setattr(recorder, "add_inbox_event", boom)
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_1"})
    run(db, settings, jobs(db, REPLY_JOB)[0])
    db.refresh(row)
    assert comment_row(db, "c_f").status == "sent" and row.successful_sends == 1
    assert rows(db) == []


def test_automation_message_is_not_an_answer_to_the_customer(
    app: Any, db: Session, graph: IgGraph
) -> None:
    """A crashed bot turn must still be retried when an automation wrote in between."""
    settings = meta_settings()
    _users, connection, account = native_instagram(app, db, prefix="aib-retry", settings=settings)
    campaign(db, account)
    deliver(db, settings, comment_webhook("c_r"))
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_1"})
    run(db, settings, jobs(db, REPLY_JOB)[0])
    conversation = one_conversation(db)
    question = Message(
        tenant_id=connection.tenant_id,
        bot_id=conversation.bot_id,
        conversation_id=conversation.id,
        sender_type="visitor",
        text="Open now?",
        created_at=datetime.now(UTC) - timedelta(hours=1),
    )
    db.add(question)
    db.commit()
    assert _unanswered(db, question) is True


def test_card_limits_are_enforced_by_the_api(app: Any, db: Session) -> None:
    settings = meta_settings()
    users, _connection, account = native_instagram(app, db, prefix="aib-api", settings=settings)
    row = campaign(db, account)
    url = f"/api/v1/tenants/{users.tenant_id}/meta/automations/{row.id}"
    for bad in (
        {"follow_prompt_title": "x" * 81},
        {"follow_prompt_description": "x" * 81},
        {"follow_prompt_button_label": "x" * 21},
        {"follow_prompt_profile_url": "instagram.com/acme"},
    ):
        assert users.call("admin", "PATCH", url, json=bad).status_code == 422, bad
    ok = users.call("admin", "PATCH", url, json={"follow_prompt_button_label": "تابعتكم"})
    assert ok.status_code == 200 and ok.json()["follow_prompt_button_label"] == "تابعتكم"
