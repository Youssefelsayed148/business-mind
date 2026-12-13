"""Read new Instagram comments from the API while Meta does not send them as webhooks.

Meta delivers `comments` webhooks only to apps with Advanced Access, which needs App Review.
Until then this schedule reads the recent comments of every account that has an active
automation and hands them to the normal webhook store, so they take the same path as a real
delivery: same parser, same dedupe key, same automation. A comment that later also arrives as a
webhook is therefore answered once. Off unless INSTAGRAM_COMMENT_POLL_ENABLED is set; switch it
off again once Advanced Access is granted.

Limits: top-level comments only, the 50 newest of each of the 10 newest posts (plus posts an
automation names), and nothing older than the automation or `LOOKBACK`, so switching this on
never answers old comments.
"""

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import ChannelConnection, Job, MetaChannelAccount
from app.meta.automations.models import CommentCampaign
from app.meta.facebook.sender import mark_auth_expired
from app.meta.graph import GraphConfig, GraphError, GraphTransport
from app.meta.graph._oauth import expect_ok
from app.meta.instagram import client as graph_client
from app.meta.instagram.messaging import account_token, login_mode
from app.meta.jobs import register_job
from app.meta.scheduling import Schedule, register
from app.meta.webhooks.storage import store_delivery
from app.meta.whatsapp_campaigns.engine import enqueue_once

logger = logging.getLogger(__name__)

SCHEDULE_NAME = "meta_instagram_comment_poll"
JOB_TYPE = "meta_instagram_comment_poll_account"
INTERVAL_SECONDS = 60
LOOKBACK = timedelta(hours=1)
MEDIA_LIMIT = 10
COMMENT_FIELDS = "comments.limit(50){id,text,timestamp,from}"


def _enabled(settings: Settings) -> bool:
    return settings.meta_native_enabled and settings.instagram_comment_poll_enabled


def _active_campaigns(db: OrmSession, account: MetaChannelAccount) -> list[CommentCampaign]:
    return list(
        db.scalars(
            select(CommentCampaign).where(
                CommentCampaign.tenant_id == account.tenant_id,
                CommentCampaign.account_id == account.id,
                CommentCampaign.platform == "instagram",
                CommentCampaign.status == "active",
            )
        )
    )


def fan_out(db: OrmSession, settings: Settings) -> None:
    """One job per account that could answer a comment."""
    if not _enabled(settings):
        return
    accounts = db.execute(
        select(MetaChannelAccount.tenant_id, MetaChannelAccount.id)
        .join(
            ChannelConnection,
            (ChannelConnection.tenant_id == MetaChannelAccount.tenant_id)
            & (ChannelConnection.id == MetaChannelAccount.connection_id),
        )
        .where(
            MetaChannelAccount.platform == "instagram",
            MetaChannelAccount.status == "connected",
            ChannelConnection.mode == "native",
            ChannelConnection.status == "active",
            exists().where(
                CommentCampaign.tenant_id == MetaChannelAccount.tenant_id,
                CommentCampaign.account_id == MetaChannelAccount.id,
                CommentCampaign.status == "active",
            ),
        )
    ).all()
    for tenant_id, account_id in accounts:
        enqueue_once(
            db,
            settings,
            tenant_id=tenant_id,
            job_type=JOB_TYPE,
            key="account_id",
            value=account_id,
        )
    db.commit()


def _get(
    transport: GraphTransport,
    config: GraphConfig,
    token: str,
    path: str,
    params: dict[str, str | int],
) -> dict[str, Any]:
    response = transport.request("GET", path, params=params, token=token, token_location="query")
    return expect_ok(
        response,
        "Could not read Instagram comments",
        secrets=(token, config.app_secret.get_secret_value()),
    )


def _rows(value: object) -> list[dict[str, Any]]:
    data = value.get("data") if isinstance(value, dict) else None
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def read_media(
    settings: Settings,
    account: MetaChannelAccount,
    token: str,
    named_media: set[str],
) -> list[dict[str, Any]]:
    """The recent posts, and any post an automation names, each with its newest comments."""
    unified = login_mode(account) == "unified"
    config = (
        graph_client.graph_config(settings)
        if unified
        else graph_client.instagram_login_config(settings)
    )
    host: graph_client.Host = "facebook" if unified else "instagram_versioned"
    fields = f"id,{COMMENT_FIELDS}"
    with graph_client.graph_transport(config, host) as transport:
        media = _rows(
            _get(
                transport,
                config,
                token,
                f"/{account.external_id}/media" if unified else "/me/media",
                {"fields": fields, "limit": MEDIA_LIMIT},
            )
        )
        for media_id in sorted(named_media - {str(item.get("id")) for item in media}):
            if media_id.isdigit():
                media.append(_get(transport, config, token, f"/{media_id}", {"fields": fields}))
    return media


def _created(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def webhook_payload(
    ig_id: str, media: list[dict[str, Any]], since: datetime
) -> tuple[dict[str, Any] | None, int]:
    """The comments newer than `since`, shaped as Meta's `comments` webhook, oldest first; and
    how many were left out because Meta did not say who wrote them."""
    changes: list[tuple[datetime, dict[str, Any]]] = []
    anonymous = 0
    for post in media:
        for comment in _rows(post.get("comments")):
            created = _created(comment.get("timestamp"))
            author = comment.get("from")
            if created is None or created < since or not comment.get("id"):
                continue
            if not isinstance(author, dict) or not author.get("id"):
                anonymous += 1
                continue
            if str(author["id"]) == ig_id:
                continue
            value = {
                "id": str(comment["id"]),
                "text": str(comment.get("text") or ""),
                "media": {"id": str(post.get("id"))},
                "from": {"id": str(author["id"]), "username": author.get("username")},
                "created_time": int(created.timestamp()),
            }
            changes.append((created, {"field": "comments", "value": value}))
    if not changes:
        return None, anonymous
    changes.sort(key=lambda item: item[0])
    entry = {"id": ig_id, "changes": [change for _, change in changes]}
    return {"object": "instagram", "entry": [entry]}, anonymous


def _flag_expired_token(db: OrmSession, account: MetaChannelAccount) -> None:
    connection = db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
        )
    )
    if connection is not None:
        mark_auth_expired(account, connection)
        db.commit()


def poll_account(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, now: datetime | None = None
) -> int:
    """Store the new comments of one account; returns how many were new."""
    now = now or datetime.now(UTC)
    campaigns = _active_campaigns(db, account)
    token = account_token(db, settings, account)
    if not campaigns or not token:
        return 0
    since = max(now - LOOKBACK, min(c.updated_at for c in campaigns))
    named = {c.target_post_id for c in campaigns if c.target_post_id}
    try:
        media = read_media(settings, account, token, named)
    except GraphError as exc:
        logger.warning(
            "Instagram comment poll failed for account %s (status %s, Meta code %s)",
            account.id,
            exc.status_code,
            exc.meta_code,
        )
        if exc.is_auth_expired:
            _flag_expired_token(db, account)
        return 0
    payload, anonymous = webhook_payload(account.external_id, media, since)
    if anonymous:
        logger.warning(
            "Instagram comment poll: %s comment(s) on account %s have no author and were left out",
            anonymous,
            account.id,
        )
    if payload is None:
        return 0
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return store_delivery(db, settings, payload, raw).stored


def run_poll(db: OrmSession, job: Job, settings: Settings) -> str | None:
    if not _enabled(settings):
        return None
    try:
        account_id = UUID(str((job.payload or {}).get("account_id")))
    except ValueError:
        return "Invalid job payload."
    account = db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == job.tenant_id,
            MetaChannelAccount.id == account_id,
            MetaChannelAccount.platform == "instagram",
            MetaChannelAccount.status == "connected",
        )
    )
    if account is not None:
        poll_account(db, settings, account)
    return None


register_job(JOB_TYPE, run_poll)
SCHEDULE = register(
    Schedule(name=SCHEDULE_NAME, handler=fan_out, interval_seconds=INTERVAL_SECONDS)
)
