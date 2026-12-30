"""D4a Facebook comment-to-DM pipeline: webhook comment -> match -> lead -> private reply job.

Ported/adapted from Many `test_facebook_comment_dispatch.py` (processing order, no match,
cooldown, duplicates, unknown Page, send outcomes and retries). All Graph calls go to a
MockGraphTransport; no network.
"""

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.meta.facebook.client as fb_client
from app.channels.outbound import SendRetry
from app.core.config import Settings
from app.db.models import (
    Contact,
    ContactIdentity,
    Conversation,
    Job,
    Message,
    MetaChannelAccount,
)
from app.meta.automations.facebook import JOB_TYPE
from app.meta.automations.models import (
    AutomationLog,
    CampaignCooldown,
    ChannelComment,
    CommentCampaign,
    CommentCampaignKeyword,
)
from app.meta.events import MetaEvent, dispatch
from app.meta.graph import GraphTimeoutError
from app.meta.graph.testing import MockGraphTransport
from app.meta.jobs import run_meta_job
from app.meta.registry import load_meta_engine
from app.meta.webhooks.facebook import parse_facebook
from tests.test_meta_facebook_messaging import PAGE, PSID, native_page
from tests.test_meta_whatsapp_messaging import meta_settings

COMMENTER = "1029384756"


@pytest.fixture(autouse=True)
def _engine() -> None:
    load_meta_engine()


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockGraphTransport]:
    mock = MockGraphTransport()
    monkeypatch.setattr(fb_client, "transport_factory", lambda _config: mock)
    yield mock


def campaign(
    db: Session,
    account: MetaChannelAccount,
    *,
    name: str = "Price DM",
    keywords: tuple[str, ...] = ("price",),
    status: str = "active",
    template: str = "Hi {{username}}, here is the {{keyword}} list: {{link}}",
    scope: str = "any_post",
    post_id: str | None = None,
    cooldown_hours: int = 168,
    created_at: datetime | None = None,
    comment_reply: str | None = None,
) -> CommentCampaign:
    now = created_at or datetime.now(UTC)
    row = CommentCampaign(
        tenant_id=account.tenant_id,
        account_id=account.id,
        platform="facebook",
        name=name,
        status=status,
        target_scope=scope,
        target_post_id=post_id,
        match_type="contains",
        message_template=template,
        link_url="https://example.test/prices",
        cooldown_hours=cooldown_hours,
        delivery_mode="instant",
        comment_reply_enabled=comment_reply is not None,
        comment_reply_text=comment_reply,
        total_triggers=0,
        successful_sends=0,
        failed_sends=0,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    for keyword in keywords:
        db.add(
            CommentCampaignKeyword(
                tenant_id=account.tenant_id, campaign_id=row.id, normalized_keyword=keyword
            )
        )
    db.commit()
    return row


def webhook(
    comment_id: str,
    *,
    text: str = "What is the price?",
    page_id: str = PAGE,
    post_id: str = "556677889900_111",
    author: str | None = COMMENTER,
    name: str | None = "Mona",
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "item": "comment",
        "verb": "add",
        "comment_id": comment_id,
        "post_id": post_id,
        "message": text,
        "created_time": 1765000000,
    }
    if author is not None:
        value["from"] = {"id": author, "name": name}
    return {
        "object": "page",
        "entry": [{"id": page_id, "changes": [{"field": "feed", "value": value}]}],
    }


def deliver(db: Session, settings: Settings, body: dict[str, Any]) -> list[str]:
    outcomes = [
        dispatch(
            db,
            settings,
            MetaEvent(
                platform=change.platform,
                kind=change.kind,
                external_account_id=change.external_account_id,
                event_key=change.event_key,
                occurred_at=change.occurred_at,
                payload=change.payload,
            ),
        )
        for change in parse_facebook(body)
    ]
    db.commit()
    return outcomes


def comment_row(db: Session, comment_id: str) -> ChannelComment:
    row = db.scalar(select(ChannelComment).where(ChannelComment.comment_id == comment_id))
    assert row is not None
    db.refresh(row)
    return row


def reply_jobs(db: Session) -> list[Job]:
    return list(db.scalars(select(Job).where(Job.type == JOB_TYPE).order_by(Job.created_at)))


def run(db: Session, settings: Settings, job: Job) -> str | None:
    job.attempts += 1  # the runner increments attempts when it claims a job
    job.status = "running"
    result = run_meta_job(db, job, settings)
    db.commit()
    return result


def actions(db: Session, tenant_id: UUID) -> list[str]:
    return list(
        db.scalars(
            select(AutomationLog.action)
            .where(AutomationLog.tenant_id == tenant_id)
            .order_by(AutomationLog.created_at, AutomationLog.id)
        )
    )


def test_match_creates_lead_queues_and_sends_private_reply(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    users, connection, account = native_page(app, db, prefix="d4a-pipe", settings=settings)
    row = campaign(db, account)
    assert deliver(db, settings, webhook("c_1")) == ["processed"]

    comment = comment_row(db, "c_1")
    assert comment.status == "queued"
    assert comment.campaign_id == row.id
    assert comment.matched_keyword == "price"
    assert comment.reply_text == "Hi Mona, here is the price list: https://example.test/prices"
    contact = db.get(Contact, comment.contact_id)
    assert contact is not None and contact.tenant_id == users.tenant_id
    assert contact.display_name == "Mona"
    assert contact.custom_fields["lead_source"] == "comment_to_dm"
    assert db.scalar(select(CampaignCooldown).where(CampaignCooldown.author_id == COMMENTER))
    [job] = reply_jobs(db)
    assert job.tenant_id == users.tenant_id

    graph.reply({"recipient_id": PSID, "message_id": "m_reply_1"})
    assert run(db, settings, job) is None
    assert graph.last.json == {
        "recipient": {"comment_id": "c_1"},
        "message": {"text": "Hi Mona, here is the price list: https://example.test/prices"},
    }
    comment = comment_row(db, "c_1")
    assert comment.status == "sent"
    assert comment.provider_message_id == "m_reply_1"
    db.refresh(row)
    assert (row.total_triggers, row.successful_sends, row.failed_sends) == (1, 1, 0)
    # The PSID from the private reply becomes the lead's Messenger identity (D3a inbox).
    identity = db.scalar(
        select(ContactIdentity).where(
            ContactIdentity.connection_id == connection.id, ContactIdentity.external_id == PSID
        )
    )
    assert identity is not None and identity.contact_id == contact.id
    assert identity.channel == "messenger"
    assert actions(db, users.tenant_id) == ["campaign_matched", "message_queued", "message_sent"]
    # The inbox shows the comment and the message, labelled as this automation's.
    stored = db.scalars(select(Message).order_by(Message.created_at)).all()
    label = {"campaign_id": str(row.id), "name": row.name, "platform": "facebook"}
    assert [(m.sender_type, m.text, m.automation) for m in stored] == [
        ("automation", comment.text, {**label, "kind": "comment"}),
        ("automation", comment.reply_text, {**label, "kind": "message"}),
    ]
    conversation = db.scalars(select(Conversation)).one()
    assert (conversation.channel, conversation.contact_id) == ("messenger", contact.id)

    # Running the job again never sends twice.
    assert run(db, settings, job) is None
    assert len(graph.calls) == 1


def test_no_match_duplicate_and_unrouted(app: Any, db: Session, graph: MockGraphTransport) -> None:
    settings = meta_settings()
    users, _connection, account = native_page(app, db, prefix="d4a-nomatch", settings=settings)
    campaign(db, account)
    assert deliver(db, settings, webhook("c_2", text="nice photo")) == ["processed"]
    assert comment_row(db, "c_2").status == "no_match"
    assert deliver(db, settings, webhook("c_2", text="price")) == ["processed"]
    assert actions(db, users.tenant_id) == ["campaign_no_match", "webhook_duplicate_comment"]
    assert deliver(db, settings, webhook("c_3", page_id="999000999")) == ["unrouted"]
    assert reply_jobs(db) == []
    # The Page's own comments never trigger.
    assert deliver(db, settings, webhook("c_4", author=PAGE)) == ["processed"]
    assert db.scalar(select(ChannelComment).where(ChannelComment.comment_id == "c_4")) is None
    assert graph.calls == []


def test_draft_paused_other_post_and_disconnected_do_not_trigger(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    users, _connection, account = native_page(app, db, prefix="d4a-skip", settings=settings)
    campaign(db, account, name="Draft", status="draft")
    campaign(db, account, name="Paused", status="paused")
    campaign(db, account, name="Other post", scope="specific_post", post_id="556677889900_222")
    deliver(db, settings, webhook("c_5"))
    assert comment_row(db, "c_5").status == "no_match"
    account.status = "needs_reauth"
    db.commit()
    deliver(db, settings, webhook("c_6"))
    assert db.scalar(select(ChannelComment).where(ChannelComment.comment_id == "c_6")) is None
    assert actions(db, users.tenant_id)[-1] == "campaign_skipped"
    assert reply_jobs(db) == []


def test_specific_post_and_cooldown(app: Any, db: Session, graph: MockGraphTransport) -> None:
    settings = meta_settings()
    users, _connection, account = native_page(app, db, prefix="d4a-cool", settings=settings)
    row = campaign(db, account, scope="specific_post", post_id="556677889900_111")
    deliver(db, settings, webhook("c_7"))
    assert comment_row(db, "c_7").status == "queued"
    # Same person, same automation, inside the cooldown: no second DM.
    deliver(db, settings, webhook("c_8", text="price again"))
    assert comment_row(db, "c_8").status == "cooldown"
    assert len(reply_jobs(db)) == 1
    # Another person still gets one; the same lead contact is reused for repeat comments.
    deliver(db, settings, webhook("c_9", author="5647382910", name=None))
    nine = comment_row(db, "c_9")
    assert nine.status == "queued"
    assert nine.reply_text is not None and nine.reply_text.startswith("Hi there,")
    db.refresh(row)
    assert row.total_triggers == 2
    assert "cooldown_skip" in actions(db, users.tenant_id)


def test_one_private_reply_per_comment_oldest_wins(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, _connection, account = native_page(app, db, prefix="d4a-one", settings=settings)
    older = campaign(db, account, name="Older", created_at=datetime(2026, 1, 1, tzinfo=UTC))
    campaign(db, account, name="Newer", keywords=("price", "cost"))
    deliver(db, settings, webhook("c_10"))
    assert comment_row(db, "c_10").campaign_id == older.id
    assert len(reply_jobs(db)) == 1


def test_expired_private_reply_and_permanent_failure(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, _connection, account = native_page(app, db, prefix="d4a-exp", settings=settings)
    row = campaign(db, account)
    deliver(db, settings, webhook("c_11"))
    deliver(db, settings, webhook("c_12", author="5647382910"))
    first, second = reply_jobs(db)
    graph.reply(
        {"error": {"message": "Too old", "code": 100, "error_subcode": 2018278}}, status_code=400
    )
    assert run(db, settings, first) is None
    assert comment_row(db, "c_11").status == "expired"
    graph.fail(GraphTimeoutError("timed out"))
    assert run(db, settings, second) is None  # may have been sent: never retried
    twelve = comment_row(db, "c_12")
    assert (twelve.status, twelve.error_code) == ("failed", "unknown")
    db.refresh(row)
    assert (row.successful_sends, row.failed_sends) == (0, 2)


def test_retryable_error_retries_then_fails(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    _users, _connection, account = native_page(app, db, prefix="d4a-retry", settings=settings)
    campaign(db, account)
    deliver(db, settings, webhook("c_13"))
    [job] = reply_jobs(db)
    assert job.max_attempts == 5
    graph.reply({"error": {"message": "Service unavailable", "code": 2}}, status_code=503)
    with pytest.raises(SendRetry) as retry:
        run(db, settings, job)
    assert retry.value.delay == 60
    comment = comment_row(db, "c_13")
    assert (comment.status, comment.attempts) == ("queued", 1)
    job.attempts = job.max_attempts - 1
    graph.reply({"error": {"message": "Service unavailable", "code": 2}}, status_code=503)
    assert run(db, settings, job) is None
    assert comment_row(db, "c_13").status == "failed"


def test_auth_expired_marks_page(app: Any, db: Session, graph: MockGraphTransport) -> None:
    settings = meta_settings()
    _users, connection, account = native_page(app, db, prefix="d4a-auth", settings=settings)
    campaign(db, account)
    deliver(db, settings, webhook("c_14"))
    [job] = reply_jobs(db)
    graph.reply({"error": {"message": "Session expired", "code": 190}}, status_code=401)
    assert run(db, settings, job) is None
    assert comment_row(db, "c_14").status == "failed"
    db.refresh(account)
    db.refresh(connection)
    assert account.status == "needs_reauth"
    assert connection.health_reason == "token_expired"


def test_paused_before_send_skips(app: Any, db: Session, graph: MockGraphTransport) -> None:
    settings = meta_settings()
    _users, _connection, account = native_page(app, db, prefix="d4a-pause", settings=settings)
    row = campaign(db, account)
    deliver(db, settings, webhook("c_15"))
    row.status = "paused"
    db.commit()
    [job] = reply_jobs(db)
    assert run(db, settings, job) is None
    comment = comment_row(db, "c_15")
    assert (comment.status, comment.error_code) == ("skipped", "campaign_not_active")
    assert graph.calls == []


def test_render_failure_is_recorded(app: Any, db: Session, graph: MockGraphTransport) -> None:
    settings = meta_settings()
    _users, _connection, account = native_page(app, db, prefix="d4a-render", settings=settings)
    campaign(db, account, template="Hi {{unknown_var}}")
    deliver(db, settings, webhook("c_16"))
    comment = comment_row(db, "c_16")
    assert (comment.status, comment.error_code) == ("failed", "render_failed")
    assert reply_jobs(db) == []


def test_flag_off_job_does_not_run(app: Any, db: Session, graph: MockGraphTransport) -> None:
    settings = meta_settings()
    _users, _connection, account = native_page(app, db, prefix="d4a-flag", settings=settings)
    campaign(db, account)
    deliver(db, settings, webhook("c_17"))
    [job] = reply_jobs(db)
    reason = run_meta_job(db, job, meta_settings(meta_native_enabled=False))
    assert reason is not None and "META_NATIVE_ENABLED" in reason
    assert graph.calls == []


def test_inactive_automation_match_logs_campaign_skipped_inactive(
    app: Any, db: Session, graph: MockGraphTransport, caplog: pytest.LogCaptureFixture
) -> None:
    """Many `campaign_skipped_inactive` on the native Facebook path too: a paused automation of
    this Page would have matched, so it is logged instead of `campaign_no_match`; nothing is
    queued or sent. Another tenant's paused automation never counts."""
    settings = meta_settings()
    users, _connection, account = native_page(app, db, prefix="d4a-inact", settings=settings)
    _users_b, _cb, page_b = native_page(
        app, db, prefix="d4a-inact-b", page_id="999000111", settings=settings
    )
    campaign(db, page_b, name="B paused", status="paused", keywords=("hours",))
    paused = campaign(db, account, name="Paused", status="paused")
    with caplog.at_level(logging.INFO, logger="app.meta.automations.service"):
        deliver(db, settings, webhook("c_in1"))
        deliver(db, settings, webhook("c_in2", text="opening hours?"))
    assert comment_row(db, "c_in1").status == "no_match"
    assert actions(db, users.tenant_id) == ["campaign_skipped_inactive", "campaign_no_match"]
    row = db.scalar(
        select(AutomationLog).where(
            AutomationLog.tenant_id == users.tenant_id,
            AutomationLog.action == "campaign_skipped_inactive",
        )
    )
    assert row is not None and row.campaign_id == paused.id
    assert row.details == {
        "comment_id": "c_in1",
        "post_id": "556677889900_111",
        "status": "paused",
        "matched_keyword": "price",
    }
    [record] = [r for r in caplog.records if r.getMessage() == "campaign_skipped_inactive"]
    assert vars(record)["platform"] == "facebook"
    assert vars(record)["campaign_id"] == str(paused.id)
    assert reply_jobs(db) == [] and graph.calls == []


DM_TEXT = "Hi Mona, here is the price list: https://example.test/prices"


def test_public_comment_reply_is_posted_after_the_sent_dm(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    """`comment_reply_enabled`: after the private reply is sent, the stored public reply text is
    posted under the comment through the Page client, as on Instagram."""
    settings = meta_settings()
    users, _connection, account = native_page(app, db, prefix="d4a-pub", settings=settings)
    campaign(db, account, comment_reply="  Sent you a DM!  ")
    deliver(db, settings, webhook("c_p1"))
    [job] = reply_jobs(db)
    graph.reply({"recipient_id": PSID, "message_id": "m_reply_p1"})
    graph.reply({"id": "556677889900_111_42"})
    assert run(db, settings, job) is None
    private, public = graph.calls
    assert (private.path, private.json["message"]["text"]) == (f"/{PAGE}/messages", DM_TEXT)
    assert (public.method, public.path) == ("POST", "/c_p1/comments")
    assert public.json == {"message": "Sent you a DM!"}
    assert public.token_location == "query" and public.token
    assert comment_row(db, "c_p1").status == "sent"
    assert actions(db, users.tenant_id)[-2:] == ["message_sent", "comment_reply_sent"]


@pytest.mark.parametrize(
    ("answer", "error_code"),
    [
        ({"error": {"code": 4, "message": "Too many calls"}}, "rate_limited"),
        ({"error": {"code": 190, "message": "Invalid token"}}, "channel_disconnected"),
        ({"error": {"code": 200, "message": "Needs pages_manage_engagement"}}, "unknown"),
        (GraphTimeoutError("timed out"), "unknown"),
    ],
)
def test_public_reply_failure_is_logged_and_never_changes_the_dm(
    app: Any, db: Session, graph: MockGraphTransport, answer: Any, error_code: str
) -> None:
    settings = meta_settings()
    users, connection, account = native_page(app, db, prefix="d4a-pubf", settings=settings)
    row = campaign(db, account, comment_reply="Sent you a DM!")
    deliver(db, settings, webhook("c_p2"))
    [job] = reply_jobs(db)
    graph.reply({"recipient_id": PSID, "message_id": "m_reply_p2"})
    if isinstance(answer, Exception):
        graph.fail(answer)
    else:
        graph.reply(answer, status_code=400)
    assert run(db, settings, job) is None
    assert len(graph.calls) == 2
    comment = comment_row(db, "c_p2")
    assert (comment.status, comment.error_code) == ("sent", None)
    db.refresh(row)
    db.refresh(account)
    assert (row.successful_sends, row.failed_sends) == (1, 0)
    # A refused public reply never marks the Page.
    assert account.status == "connected"
    log = db.scalar(
        select(AutomationLog).where(
            AutomationLog.tenant_id == users.tenant_id,
            AutomationLog.action == "comment_reply_failed",
        )
    )
    assert log is not None and log.details == {"comment_id": "c_p2", "error_code": error_code}
    assert "comment_reply_sent" not in actions(db, users.tenant_id)
    # Running the job again sends neither the DM nor the public reply twice.
    assert run(db, settings, job) is None
    assert len(graph.calls) == 2


def test_public_reply_off_blank_or_failed_dm_posts_nothing(
    app: Any, db: Session, graph: MockGraphTransport
) -> None:
    settings = meta_settings()
    users, _connection, account = native_page(app, db, prefix="d4a-puboff", settings=settings)
    blank = campaign(db, account, comment_reply="   ")
    deliver(db, settings, webhook("c_p3"))
    [job] = reply_jobs(db)
    graph.reply({"recipient_id": PSID, "message_id": "m_reply_p3"})
    assert run(db, settings, job) is None
    assert len(graph.calls) == 1
    # Enabled with text, but the private reply fails: no public reply.
    blank.status = "paused"
    db.commit()
    campaign(db, account, name="Second", keywords=("menu",), comment_reply="Sent you a DM!")
    deliver(db, settings, webhook("c_p4", text="menu please", author="5550001"))
    [job2] = [j for j in reply_jobs(db) if j.id != job.id]
    graph.reply(
        {"error": {"code": 10, "message": "Too old", "error_subcode": 2018278}}, status_code=400
    )
    assert run(db, settings, job2) is None
    assert len(graph.calls) == 2
    assert comment_row(db, "c_p4").status == "failed"  # code 10: permanent
    log = actions(db, users.tenant_id)
    assert "comment_reply_sent" not in log and "comment_reply_failed" not in log


def test_public_reply_tenant_isolation(app: Any, db: Session, graph: MockGraphTransport) -> None:
    """Tenant B's automation with a public reply never answers tenant A's comment."""
    settings = meta_settings()
    users_a, _ca, _page_a = native_page(app, db, prefix="d4a-pubiso-a", settings=settings)
    users_b, _cb, page_b = native_page(
        app, db, prefix="d4a-pubiso-b", page_id="999000222", settings=settings
    )
    campaign(db, page_b, comment_reply="B public reply")
    deliver(db, settings, webhook("c_p5"))  # addressed to tenant A's Page
    assert comment_row(db, "c_p5").status == "no_match"
    assert reply_jobs(db) == [] and graph.calls == []
    assert actions(db, users_b.tenant_id) == []
    assert actions(db, users_a.tenant_id) == ["campaign_no_match"]
