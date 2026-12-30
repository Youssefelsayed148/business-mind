"""D5b Instagram comment-to-DM: comment -> match -> lead -> private reply or follow-prompt card,
the follow gate (tap -> follow check -> DM or the card again), cooldowns, retries, erasure and
tenant isolation.

Ported/adapted from Many's Instagram campaign tests (`test_webhook_processing.py`: comment row,
queued message, follow_prompt and final_delivery, duplicates, lead from comment, cooldown;
`test_send_private_reply.py`: success, expired private reply, token error not retried, 5xx
retried; `test_campaigns.py`: paused/draft automations never match) and the follow-gate tasks of
`workers/tasks.py`. All Graph calls go to a MockGraphTransport; no network.
"""

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.meta.instagram.client as ig_client
from app.channels.outbound import SendRetry
from app.core.config import Settings
from app.db.models import AuditEvent, Contact, ContactIdentity, Conversation, Job
from app.meta.automations.instagram import FOLLOW_CHECK_JOB, PROMPT_JOB, REPLY_JOB
from app.meta.automations.models import (
    AutomationLog,
    CampaignCooldown,
    ChannelComment,
    CommentCampaign,
    CommentCampaignKeyword,
)
from app.meta.graph import GraphTimeoutError
from app.meta.jobs import run_meta_job
from app.meta.registry import load_meta_engine
from tests.test_channel_events import _run_event
from tests.test_meta_instagram_messaging import (
    IG_ACCOUNT,
    IG_TOKEN,
    IGSID,
    IgGraph,
    deliver,
    ig_webhook,
    native_instagram,
)
from tests.test_meta_whatsapp_messaging import meta_settings

MEDIA = "18000000000000001"
TEMPLATE = "Hi {{username}}, here is the {{keyword}} list: {{link}}"
DM = "Hi mona.k, here is the price list: https://example.test/prices"


@pytest.fixture(autouse=True)
def _engine() -> None:
    load_meta_engine()


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[IgGraph]:
    state = IgGraph()
    monkeypatch.setattr(ig_client, "transport_factory", state.factory)
    yield state


def campaign(
    db: Session,
    account: Any,
    *,
    keywords: tuple[str, ...] = ("price",),
    status: str = "active",
    mode: str = "instant",
    scope: str = "any_post",
    post_id: str | None = None,
    comment_reply: str | None = None,
) -> CommentCampaign:
    now = datetime.now(UTC)
    row = CommentCampaign(
        tenant_id=account.tenant_id,
        account_id=account.id,
        platform="instagram",
        name="Price DM",
        status=status,
        target_scope=scope,
        target_post_id=post_id,
        match_type="contains",
        message_template=TEMPLATE,
        link_url="https://example.test/prices",
        cooldown_hours=168,
        delivery_mode=mode,
        comment_reply_enabled=comment_reply is not None,
        comment_reply_text=comment_reply,
        follow_prompt_title="Follow us first",
        follow_prompt_description="Tap the button once you follow",
        follow_prompt_profile_url="https://instagram.com/acme.shop",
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


def comment_webhook(
    comment_id: str,
    *,
    text: str = "What is the price?",
    ig_id: str = IG_ACCOUNT,
    media_id: str = MEDIA,
    author: str | None = IGSID,
    username: str = "mona.k",
) -> dict[str, Any]:
    value: dict[str, Any] = {"id": comment_id, "text": text, "media": {"id": media_id}}
    if author is not None:
        value["from"] = {"id": author, "username": username}
    return {
        "object": "instagram",
        "entry": [{"id": ig_id, "changes": [{"field": "comments", "value": value}]}],
    }


def tap(row: ChannelComment, *, ig_id: str = IG_ACCOUNT, mid: str = "m_tap1") -> dict[str, Any]:
    return ig_webhook(
        ig_id,
        {"mid": mid},
        postback={"mid": mid, "payload": f"FOLLOW_CHECK:{row.id}"},
    )


def comment_row(db: Session, comment_id: str) -> ChannelComment:
    row = db.scalar(select(ChannelComment).where(ChannelComment.comment_id == comment_id))
    assert row is not None
    db.refresh(row)
    return row


def jobs(db: Session, job_type: str) -> list[Job]:
    return list(
        db.scalars(
            select(Job)
            .where(Job.type == job_type, Job.status == "pending")
            .order_by(Job.created_at)
        )
    )


def run(db: Session, settings: Settings, job: Job) -> str | None:
    job.attempts += 1
    job.status = "running"
    result = run_meta_job(db, job, settings)
    job.status = "succeeded"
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


def test_instant_private_reply_lead_identity_and_public_reply(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    users, connection, account = native_instagram(app, db, prefix="igc-inst", settings=settings)
    row = campaign(db, account, comment_reply="Sent you a DM!")
    assert deliver(db, settings, comment_webhook("c_1")) == ["processed"]

    comment = comment_row(db, "c_1")
    assert (comment.status, comment.campaign_id, comment.post_id) == ("queued", row.id, MEDIA)
    assert comment.reply_text == DM
    contact = db.get(Contact, comment.contact_id)
    assert contact is not None and contact.display_name == "mona.k"
    assert contact.custom_fields["lead_source"] == "comment_to_dm"
    identity = db.scalar(
        select(ContactIdentity).where(ContactIdentity.connection_id == connection.id)
    )
    assert identity is not None and (identity.external_id, identity.channel) == (IGSID, "instagram")
    assert identity.contact_id == contact.id
    assert db.scalar(select(CampaignCooldown).where(CampaignCooldown.author_id == IGSID))
    [job] = jobs(db, REPLY_JOB)

    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_reply_1"})
    graph.mock.reply({"id": "reply_1"})
    assert run(db, settings, job) is None
    send, public = graph.mock.calls
    assert send.path == f"/{IG_ACCOUNT}/messages" and send.token == IG_TOKEN
    assert send.json == {"recipient": {"comment_id": "c_1"}, "message": {"text": DM}}
    assert public.path == "/c_1/replies" and public.json == {"message": "Sent you a DM!"}
    comment = comment_row(db, "c_1")
    assert comment.status == "sent" and comment.provider_message_id == "m_reply_1"
    db.refresh(row)
    assert (row.total_triggers, row.successful_sends, row.failed_sends) == (1, 1, 0)
    assert actions(db, users.tenant_id) == [
        "campaign_matched",
        "message_queued",
        "message_sent",
        "comment_reply_sent",
    ]
    # Running the job again sends nothing (one private reply per comment).
    run(db, settings, job)
    assert len(graph.mock.calls) == 2

    # The commenter's DM lands on the lead contact.
    deliver(db, settings, ig_webhook(IG_ACCOUNT, {"mid": "m_dm", "text": "Thanks"}))
    _run_event(db, "instagram:m_dm", settings=settings)
    conversation = db.scalar(
        select(Conversation).where(Conversation.connection_id == connection.id)
    )
    assert conversation is not None and conversation.contact_id == contact.id


def test_follow_gate_card_tap_follow_check_and_dm(app: Any, db: Session, graph: IgGraph) -> None:
    settings = meta_settings()
    users, _connection, account = native_instagram(app, db, prefix="igc-gate", settings=settings)
    row = campaign(db, account, mode="follow_prompt")
    deliver(db, settings, comment_webhook("c_g"))
    assert jobs(db, REPLY_JOB) == []
    [prompt_job] = jobs(db, PROMPT_JOB)

    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_card"})
    run(db, settings, prompt_job)
    comment = comment_row(db, "c_g")
    assert comment.status == "prompt_sent" and comment.provider_message_id == "m_card"
    card = graph.mock.last.json
    assert card["recipient"] == {"comment_id": "c_g"}
    element = card["message"]["attachment"]["payload"]["elements"][0]
    assert element["title"] == "Follow us first"
    assert element["buttons"] == [
        {"type": "web_url", "title": "Visit profile", "url": "https://instagram.com/acme.shop"},
        {
            "type": "postback",
            "title": "I'm following!",
            "payload": f"FOLLOW_CHECK:{comment.id}",
        },
    ]

    # Tap while not following: the same card again, to the person's id; no DM.
    assert deliver(db, settings, tap(comment)) == ["processed"]
    [check] = jobs(db, FOLLOW_CHECK_JOB)
    graph.mock.reply({"is_user_follow_business": False})
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_card2"})
    run(db, settings, check)
    lookup, again = graph.mock.calls[-2:]
    assert lookup.method == "GET" and lookup.path == f"/{IGSID}"
    assert lookup.params == {"fields": "is_user_follow_business"} and lookup.token == IG_TOKEN
    assert again.json["recipient"] == {"id": IGSID}
    assert comment_row(db, "c_g").status == "prompt_sent"

    # Tap after following: the DM goes to the person's id, once.
    deliver(db, settings, tap(comment, mid="m_tap2"))
    [check] = jobs(db, FOLLOW_CHECK_JOB)
    graph.mock.reply({"is_user_follow_business": True})
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_final"})
    run(db, settings, check)
    assert graph.mock.last.json == {"recipient": {"id": IGSID}, "message": {"text": DM}}
    comment = comment_row(db, "c_g")
    assert comment.status == "sent" and comment.provider_message_id == "m_final"
    db.refresh(row)
    assert (row.successful_sends, row.failed_sends) == (1, 0)

    # A late tap does nothing.
    calls = len(graph.mock.calls)
    deliver(db, settings, tap(comment, mid="m_tap3"))
    assert jobs(db, FOLLOW_CHECK_JOB) == []
    assert len(graph.mock.calls) == calls
    log = actions(db, users.tenant_id)
    for action in (
        "follow_prompt_queued",
        "follow_prompt_sent",
        "follow_prompt_awaiting_tap",
        "follow_check_postback_received",
        "follow_not_confirmed_reprompted",
        "follow_confirmed_delivering",
        "final_delivery_sent",
        "follow_check_skipped",
    ):
        assert action in log, action


def test_other_postbacks_and_unknown_prompts_are_ignored(app: Any, db: Session) -> None:
    settings = meta_settings()
    users, _c, _account = native_instagram(app, db, prefix="igc-pb", settings=settings)
    other = ig_webhook(IG_ACCOUNT, {"mid": "x"}, postback={"mid": "x", "payload": "GET_STARTED"})
    assert deliver(db, settings, other) == ["processed"]
    bad = ig_webhook(IG_ACCOUNT, {"mid": "y"}, postback={"mid": "y", "payload": "FOLLOW_CHECK:no"})
    deliver(db, settings, bad)
    fake = ChannelComment(id=uuid4())
    deliver(db, settings, tap(fake, mid="z"))
    assert jobs(db, FOLLOW_CHECK_JOB) == []
    assert actions(db, users.tenant_id) == ["follow_check_skipped"]


def test_no_match_inactive_cooldown_duplicate_and_self_comment(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    users, _c, account = native_instagram(app, db, prefix="igc-skip", settings=settings)
    campaign(db, account, status="paused", keywords=("menu",))
    campaign(db, account, scope="specific_post", post_id="18000000000000999")
    live = campaign(db, account, keywords=("hours",))
    deliver(db, settings, comment_webhook("c_menu", text="menu please"))
    deliver(db, settings, comment_webhook("c_price", text="price?"))
    assert comment_row(db, "c_menu").status == "no_match"
    assert comment_row(db, "c_price").status == "no_match"

    deliver(db, settings, comment_webhook("c_h1", text="opening hours?"))
    deliver(db, settings, comment_webhook("c_h1", text="opening hours?"))  # duplicate delivery
    deliver(db, settings, comment_webhook("c_h2", text="hours again"))  # same person: cooldown
    deliver(db, settings, comment_webhook("c_own", text="hours", author=IG_ACCOUNT))
    assert comment_row(db, "c_h1").status == "queued"
    assert comment_row(db, "c_h2").status == "cooldown"
    assert db.scalar(select(ChannelComment).where(ChannelComment.comment_id == "c_own")) is None
    assert len(jobs(db, REPLY_JOB)) == 1
    db.refresh(live)
    assert live.total_triggers == 1
    log = actions(db, users.tenant_id)
    assert {"webhook_duplicate_comment", "cooldown_skip", "campaign_no_match"} <= set(log)
    assert graph.mock.calls == []


def test_send_outcomes_expired_token_retry_and_timeout(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    _users, connection, account = native_instagram(app, db, prefix="igc-out", settings=settings)
    row = campaign(db, account)
    for index, author in enumerate(("9100001", "9100002", "9100003", "9100004")):
        deliver(db, settings, comment_webhook(f"c_{index}", author=author))
    expired_job, retry_job, timeout_job, token_job = jobs(db, REPLY_JOB)

    graph.mock.reply(
        {"error": {"code": 100, "error_subcode": 2018278, "message": "too old"}}, status_code=400
    )
    run(db, settings, expired_job)
    assert comment_row(db, "c_0").status == "expired"

    graph.mock.reply({"error": {"code": 2, "message": "Service unavailable"}}, status_code=500)
    with pytest.raises(SendRetry):
        run(db, settings, retry_job)
    db.rollback()
    assert comment_row(db, "c_1").status == "queued"

    graph.mock.fail(GraphTimeoutError("timed out"))
    run(db, settings, timeout_job)
    assert (comment_row(db, "c_2").status, comment_row(db, "c_2").error_code) == (
        "failed",
        "unknown",
    )

    graph.mock.reply({"error": {"code": 190, "message": "Invalid token"}}, status_code=400)
    run(db, settings, token_job)
    assert comment_row(db, "c_3").status == "failed"
    db.refresh(account)
    db.refresh(connection)
    assert account.status == "needs_reauth" and connection.health_reason == "token_expired"
    db.refresh(row)
    assert row.failed_sends == 3


def test_paused_automation_or_disconnected_account_skips_the_send(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    _users, _c, account = native_instagram(app, db, prefix="igc-pause", settings=settings)
    row = campaign(db, account)
    deliver(db, settings, comment_webhook("c_p1", author="9200001"))
    deliver(db, settings, comment_webhook("c_p2", author="9200002"))
    first, second = jobs(db, REPLY_JOB)
    row.status = "paused"
    db.commit()
    run(db, settings, first)
    assert (comment_row(db, "c_p1").status, comment_row(db, "c_p1").error_code) == (
        "skipped",
        "campaign_not_active",
    )
    row.status = "active"
    account.status = "needs_reauth"
    db.commit()
    run(db, settings, second)
    assert comment_row(db, "c_p2").error_code == "account_not_connected"
    assert graph.mock.calls == []


def test_tenant_isolation_comments_campaigns_and_taps(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = meta_settings()
    a, _ca, acc_a = native_instagram(app, db, prefix="igc-iso-a", settings=settings)
    b, _cb, acc_b = native_instagram(
        app, db, prefix="igc-iso-b", ig_id="17841400000000002", settings=settings
    )
    campaign(db, acc_a, mode="follow_prompt")
    deliver(db, settings, comment_webhook("c_iso"))
    row = comment_row(db, "c_iso")
    assert row.tenant_id == a.tenant_id
    # B has no automation: the same words on B's account never use A's automation.
    deliver(db, settings, comment_webhook("c_iso_b", ig_id=acc_b.external_id))
    assert comment_row(db, "c_iso_b").status == "no_match"
    [prompt] = jobs(db, PROMPT_JOB)
    graph.mock.reply({"recipient_id": IGSID, "message_id": "m_card"})
    run(db, settings, prompt)
    # A tap delivered to B's account naming A's comment is refused.
    deliver(db, settings, tap(row, ig_id=acc_b.external_id, mid="m_cross"))
    assert jobs(db, FOLLOW_CHECK_JOB) == []
    assert "follow_check_skipped" in actions(db, b.tenant_id)
    assert "follow_check_postback_received" not in actions(db, a.tenant_id)
    # B's automations API cannot see A's automation.
    listed = b.call("admin", "GET", f"/api/v1/tenants/{b.tenant_id}/meta/automations")
    assert listed.status_code == 200 and str(row.campaign_id) not in listed.text
    detail = b.call(
        "admin", "GET", f"/api/v1/tenants/{b.tenant_id}/meta/automations/{row.campaign_id}"
    )
    assert detail.status_code == 404


def test_automations_api_creates_and_activates_an_instagram_follow_gate(
    app: Any, db: Session
) -> None:
    settings = meta_settings()
    users, _c, account = native_instagram(app, db, prefix="igc-api", settings=settings)
    base = f"/api/v1/tenants/{users.tenant_id}/meta/automations"
    created = users.call(
        "admin",
        "POST",
        base,
        json={
            "account_id": str(account.id),
            "platform": "instagram",
            "name": "Gate",
            "message_template": "Here you go {{username}}",
            "delivery_mode": "follow_prompt",
            "keywords": ["link"],
        },
    )
    assert created.status_code == 201, created.text
    automation = created.json()["id"]
    refused = users.call("admin", "POST", f"{base}/{automation}/activate", json={})
    assert refused.status_code == 422 and "FOLLOW_PROMPT_INCOMPLETE" in refused.text
    patched = users.call(
        "admin",
        "PATCH",
        f"{base}/{automation}",
        json={
            "follow_prompt_title": "Follow us",
            "follow_prompt_description": "Then tap",
            "follow_prompt_profile_url": "https://instagram.com/acme.shop",
        },
    )
    assert patched.status_code == 200, patched.text
    activated = users.call("admin", "POST", f"{base}/{automation}/activate", json={})
    assert activated.status_code == 200 and activated.json()["status"] == "active"


def test_erasure_clears_the_customers_comments_only(app: Any, db: Session, graph: IgGraph) -> None:
    settings = meta_settings()
    users, connection, account = native_instagram(app, db, prefix="igc-erase", settings=settings)
    _b, _cb, acc_b = native_instagram(
        app, db, prefix="igc-erase-b", ig_id="17841400000000002", settings=settings
    )
    campaign(db, account, mode="follow_prompt")
    campaign(db, acc_b)
    deliver(db, settings, comment_webhook("c_me"))
    deliver(db, settings, comment_webhook("c_other", author="9300001", username="other"))
    deliver(db, settings, comment_webhook("c_b", ig_id=acc_b.external_id))  # same id, tenant B
    mine = comment_row(db, "c_me")
    contact_id = mine.contact_id
    assert mine.status == "queued" and contact_id is not None

    response = users.call(
        "admin",
        "DELETE",
        f"/api/v1/tenants/{users.tenant_id}/contacts/{contact_id}?erase_messages=true",
    )
    assert response.status_code == 204, response.text
    db.expire_all()
    mine = comment_row(db, "c_me")
    assert (mine.text, mine.normalized_text, mine.author_name, mine.author_id) == (None,) * 4
    assert (mine.reply_text, mine.contact_id) == (None, None)
    assert (mine.status, mine.error_code) == ("skipped", "contact_erased")
    assert comment_row(db, "c_other").text == "What is the price?"
    assert comment_row(db, "c_b").author_id == IGSID
    cooldowns = set(db.scalars(select(CampaignCooldown.author_id)))
    assert cooldowns == {"9300001", IGSID}  # A's row for the erased person is gone, B's kept
    assert (
        db.scalar(
            select(func.count(CampaignCooldown.id)).where(
                CampaignCooldown.tenant_id == users.tenant_id
            )
        )
        == 1
    )
    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.tenant_id == users.tenant_id, AuditEvent.action == "contact.erasure"
        )
    )
    assert audit is not None and audit.metadata_json["channel_comments_scrubbed"] == 1
    # The pending card job finds nothing to send.
    [prompt] = [j for j in jobs(db, PROMPT_JOB) if j.payload["comment_row_id"] == str(mine.id)]
    run(db, settings, prompt)
    assert graph.mock.calls == []


def test_inactive_automation_match_logs_campaign_skipped_inactive(
    app: Any, db: Session, graph: IgGraph, caplog: pytest.LogCaptureFixture
) -> None:
    """Many `campaign_skipped_inactive`: no active automation took the comment, but a paused or
    draft one of this account would have. Logged (automation log row + structured log line)
    instead of `campaign_no_match`; nothing is sent. Another tenant's paused automation with the
    same keyword never counts."""
    settings = meta_settings()
    users, _c, account = native_instagram(app, db, prefix="igc-inact", settings=settings)
    _users_b, _cb, acc_b = native_instagram(
        app, db, prefix="igc-inact-b", ig_id="17841400000000077", settings=settings
    )
    campaign(db, acc_b, status="paused", keywords=("hours",))
    paused = campaign(db, account, status="paused", keywords=("menu",))
    campaign(db, account, status="draft", keywords=("menu",))  # newer: the oldest one is named
    with caplog.at_level(logging.INFO, logger="app.meta.automations.service"):
        deliver(db, settings, comment_webhook("c_inact", text="menu please"))
        deliver(db, settings, comment_webhook("c_hours", text="opening hours?"))
    assert comment_row(db, "c_inact").status == "no_match"
    assert comment_row(db, "c_hours").status == "no_match"
    rows = list(
        db.scalars(
            select(AutomationLog)
            .where(AutomationLog.tenant_id == users.tenant_id)
            .order_by(AutomationLog.created_at, AutomationLog.id)
        )
    )
    assert [r.action for r in rows] == ["campaign_skipped_inactive", "campaign_no_match"]
    skipped = rows[0]
    assert skipped.campaign_id == paused.id and skipped.account_id == account.id
    assert skipped.details == {
        "comment_id": "c_inact",
        "media_id": MEDIA,
        "status": "paused",
        "matched_keyword": "menu",
    }
    [record] = [r for r in caplog.records if r.getMessage() == "campaign_skipped_inactive"]
    fields = vars(record)
    assert record.levelno == logging.INFO
    assert fields["event"] == "campaign_skipped_inactive"
    assert fields["platform"] == "instagram"
    assert fields["tenant_id"] == str(users.tenant_id)
    assert fields["account_id"] == str(account.id)
    assert fields["campaign_id"] == str(paused.id)
    assert fields["comment_id"] == "c_inact"
    assert fields["campaign_status"] == "paused"
    assert fields["matched_keyword"] == "menu"
    assert jobs(db, REPLY_JOB) == [] and graph.mock.calls == []
