"""Comment polling, used while Meta sends no `comments` webhooks (no Advanced Access).

All Graph calls go to a MockGraphTransport; no network.
"""

import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.meta.instagram.client as ig_client
from app.core.config import Settings
from app.db.models import Job
from app.meta.automations.instagram import REPLY_JOB
from app.meta.automations.models import ChannelComment
from app.meta.instagram import comment_poll
from app.meta.registry import load_meta_engine
from app.meta.webhooks.models import MetaWebhookDelivery
from app.meta.webhooks.processing import JOB_TYPE as WEBHOOK_JOB
from tests.test_meta_instagram_comments import MEDIA, campaign, comment_webhook, jobs, run
from tests.test_meta_instagram_messaging import (
    IG_ACCOUNT,
    IG_TOKEN,
    IGSID,
    IgGraph,
    deliver,
    native_instagram,
)
from tests.test_meta_whatsapp_messaging import meta_settings

OTHER_MEDIA = "18000000000000002"


@pytest.fixture(autouse=True)
def _engine() -> None:
    load_meta_engine()


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[IgGraph]:
    state = IgGraph()
    monkeypatch.setattr(ig_client, "transport_factory", state.factory)
    yield state


def polling_settings(enabled: bool = True) -> Settings:
    return meta_settings().model_copy(update={"instagram_comment_poll_enabled": enabled})


def comment(
    comment_id: str,
    *,
    text: str = "What is the price?",
    author: str | None = IGSID,
    at: datetime | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": comment_id,
        "text": text,
        "timestamp": (at or datetime.now(UTC) + timedelta(seconds=2)).strftime(
            "%Y-%m-%dT%H:%M:%S+0000"
        ),
    }
    if author is not None:
        row["from"] = {"id": author, "username": "mona.k"}
    return row


def media(*comments: dict[str, Any], media_id: str = MEDIA) -> dict[str, Any]:
    return {"id": media_id, "comments": {"data": list(comments)}}


def poll(db: Session, settings: Settings) -> None:
    """One scheduled round: fan out, then run the queued jobs."""
    comment_poll.fan_out(db, settings)
    for job in jobs(db, comment_poll.JOB_TYPE):
        assert run(db, settings, job) is None


def stored(db: Session) -> list[str]:
    return list(db.scalars(select(ChannelComment.comment_id).order_by(ChannelComment.comment_id)))


def process(db: Session, settings: Settings) -> None:
    """What the worker does with the stored deliveries."""
    for job in jobs(db, WEBHOOK_JOB):
        assert run(db, settings, job) is None


def deliveries(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(MetaWebhookDelivery)) or 0


def test_off_switch_and_no_automation_mean_no_calls(app: Any, db: Session, graph: IgGraph) -> None:
    _, _, account = native_instagram(app, db, prefix="igp-off", settings=polling_settings())
    comment_poll.fan_out(db, polling_settings())  # no automation yet
    campaign(db, account, status="paused")
    comment_poll.fan_out(db, polling_settings())
    campaign(db, account)
    comment_poll.fan_out(db, polling_settings(enabled=False))
    assert jobs(db, comment_poll.JOB_TYPE) == [] and graph.mock.calls == []


def test_new_comment_is_answered_once_even_when_the_webhook_arrives_too(
    app: Any, db: Session, graph: IgGraph
) -> None:
    settings = polling_settings()
    _, _, account = native_instagram(app, db, prefix="igp-new", settings=settings, login="unified")
    campaign(db, account)
    feed = {"data": [media(comment("c_poll_1"))]}

    comment_poll.fan_out(db, settings)
    comment_poll.fan_out(db, settings)  # still queued: not queued twice
    [job] = jobs(db, comment_poll.JOB_TYPE)
    graph.mock.reply(feed)
    assert run(db, settings, job) is None
    call = graph.mock.last
    assert (call.method, call.path, call.token) == ("GET", f"/{IG_ACCOUNT}/media", IG_TOKEN)
    assert graph.hosts[-1] == "facebook"
    process(db, settings)
    assert stored(db) == ["c_poll_1"]
    assert len(jobs(db, REPLY_JOB)) == 1

    count = deliveries(db)
    graph.mock.reply(feed)
    poll(db, settings)
    assert deliveries(db) == count == 1
    assert deliver(db, settings, comment_webhook("c_poll_1")) == ["processed"]
    assert stored(db) == ["c_poll_1"] and len(jobs(db, REPLY_JOB)) == 1


def test_old_own_and_anonymous_comments_are_left_alone(
    app: Any, db: Session, graph: IgGraph, caplog: pytest.LogCaptureFixture
) -> None:
    settings = polling_settings()
    _, _, account = native_instagram(app, db, prefix="igp-skip", settings=settings)
    campaign(db, account)
    graph.mock.reply(
        {
            "data": [
                media(
                    comment("c_old", at=datetime.now(UTC) - timedelta(minutes=30)),
                    comment("c_own", author=IG_ACCOUNT),
                    comment("c_anon", author=None),
                )
            ]
        }
    )
    with caplog.at_level(logging.WARNING):
        poll(db, settings)
    assert graph.mock.last.path == "/me/media" and graph.hosts[-1] == "instagram_versioned"
    assert deliveries(db) == 0
    assert "1 comment(s)" in caplog.text and IG_TOKEN not in caplog.text


def test_a_named_older_post_is_read_on_its_own(app: Any, db: Session, graph: IgGraph) -> None:
    settings = polling_settings()
    _, _, account = native_instagram(app, db, prefix="igp-post", settings=settings)
    campaign(db, account, scope="specific_post", post_id=OTHER_MEDIA)
    graph.mock.reply({"data": [media()]})
    graph.mock.reply(media(comment("c_named"), media_id=OTHER_MEDIA))
    poll(db, settings)
    assert graph.mock.last.path == f"/{OTHER_MEDIA}"
    process(db, settings)
    assert stored(db) == ["c_named"]


def test_an_expired_token_asks_for_a_reconnect(app: Any, db: Session, graph: IgGraph) -> None:
    settings = polling_settings()
    _, connection, account = native_instagram(app, db, prefix="igp-exp", settings=settings)
    campaign(db, account)
    graph.mock.reply({"error": {"message": "expired", "code": 190}}, status_code=400)
    poll(db, settings)
    db.refresh(account)
    db.refresh(connection)
    assert (account.status, connection.health_status, connection.health_reason) == (
        "needs_reauth",
        "degraded",
        "token_expired",
    )
    comment_poll.fan_out(db, settings)
    assert (
        db.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.type == comment_poll.JOB_TYPE, Job.status == "pending")
        )
        == 0
    )
