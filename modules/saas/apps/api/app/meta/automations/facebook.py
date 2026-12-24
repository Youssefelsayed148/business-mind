"""Facebook comment-to-DM pipeline on native Pages (D4a).

Ported from Many `workers/tasks._process_facebook_comment_events` and
`send_facebook_private_reply`. The webhook receiver parses a new Page comment
(`app/meta/webhooks/facebook.py`, kind `comment`) and the native event router hands it to
`process_comment` for the live native Page it is addressed to. The steps keep Many's order:
Page connected -> store the comment once -> match active automations -> cooldown -> render the
DM -> lead (a Business Mind contact) -> queue the private reply as a `meta_facebook_private_reply`
job (ADR-028) -> cooldown recorded.

Differences from Many, on purpose:
- One private reply per comment. Meta accepts a single private reply per comment, so only the
  oldest matching automation answers; `GET .../automations/conflicts` warns about overlaps.
- The lead is a contact. The private reply's `recipient_id` (the PSID) becomes the contact's
  Messenger identity, so the person's answer lands in the same inbox conversation (D3a).
- The public comment reply (`comment_reply_enabled` + `comment_reply_text`) is posted under the
  comment after the private reply is sent, the same way as Instagram (Many acted on it for
  Instagram only). Its failure never changes the DM outcome. Meta needs the Page token to carry
  `pages_manage_engagement` for this call; without it Meta refuses and `comment_reply_failed` is
  logged.
- A send that may have reached Meta (timeout, network error) is never retried.
"""

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.channels.outbound import SendRetry
from app.core.config import Settings
from app.db.models import ChannelConnection, Job, MetaChannelAccount
from app.meta.automations import recorder, service
from app.meta.automations.matching import render_template
from app.meta.automations.models import ChannelComment, CommentCampaign
from app.meta.credentials import CredentialMissing, read_credential
from app.meta.events import MetaEvent, register_processor
from app.meta.facebook import client as graph_client
from app.meta.facebook.errors import map_meta_error
from app.meta.facebook.processors import normalize_psid
from app.meta.facebook.sender import PAGE_TOKEN, mark_auth_expired
from app.meta.graph import FacebookPageClient, GraphSendResult
from app.meta.graph.errors import AUTH_EXPIRED_CODES
from app.meta.jobs import enqueue_meta_job, register_job

logger = logging.getLogger(__name__)

JOB_TYPE = "meta_facebook_private_reply"
# Many: max_retries=4, so five tries in all, 60 s doubling between them.
MAX_ATTEMPTS = 5
RETRY_BASE_SECONDS = 60.0
_NO_ANSWER = {"network_error", "timeout", "http_error", "invalid_json"}


def _connection(db: OrmSession, account: MetaChannelAccount) -> ChannelConnection | None:
    return db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
        )
    )


def process_comment(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    """The registered `facebook/comment` processor. Never commits (the router's job does)."""
    payload = event.payload
    comment_id = str(payload.get("comment_id") or "").strip()
    if not comment_id:
        return
    post_id = str(payload.get("post_id") or "").strip() or None
    author_id = str(payload.get("commenter_id") or "").strip() or None
    raw_name = payload.get("commenter_name")
    author_name = raw_name.strip()[:255] if isinstance(raw_name, str) else None
    text = str(payload.get("comment_text") or "")
    tenant_id, platform = account.tenant_id, account.platform
    base = {"comment_id": comment_id, "post_id": post_id}

    if author_id is not None and author_id == account.external_id:
        # The Page commenting on its own post never triggers an automation.
        return
    if account.status != "connected":
        service.log_action(
            db,
            tenant_id=tenant_id,
            platform=platform,
            action="campaign_skipped",
            account_id=account.id,
            details={**base, "reason": "account_not_connected", "status": account.status},
        )
        return
    connection = _connection(db, account)
    if connection is None:
        return

    comment = service.store_comment(
        db,
        account,
        comment_id=comment_id,
        post_id=post_id,
        author_id=author_id,
        author_name=author_name,
        text=text,
    )
    if comment is None:
        service.log_action(
            db,
            tenant_id=tenant_id,
            platform=platform,
            action="webhook_duplicate_comment",
            account_id=account.id,
            details=base,
        )
        return

    matches = service.find_matching_campaigns(db, account, post_id, text)
    if not matches:
        comment.status = "no_match"
        service.log_no_match(db, account, post_id=post_id, comment_text=text, base=base)
        return

    match = matches[0]
    campaign = match.campaign
    comment.campaign_id = campaign.id
    comment.matched_keyword = match.matched_keyword
    log = {**base, "matched_keyword": match.matched_keyword}
    service.log_action(
        db,
        tenant_id=tenant_id,
        platform=platform,
        action="campaign_matched",
        campaign_id=campaign.id,
        account_id=account.id,
        details={**log, "other_matches": len(matches) - 1},
    )
    if author_id is None:
        comment.status = "skipped"
        comment.error_code = "no_author"
        return
    if service.in_cooldown(db, campaign, author_id):
        comment.status = "cooldown"
        service.log_action(
            db,
            tenant_id=tenant_id,
            platform=platform,
            action="cooldown_skip",
            campaign_id=campaign.id,
            account_id=account.id,
            details=base,
        )
        return
    try:
        rendered = render_template(
            campaign.message_template,
            {
                "username": author_name or "there",
                "campaign_name": campaign.name,
                "keyword": match.matched_keyword,
                "link": campaign.link_url or "",
            },
        )
    except ValueError:
        comment.status = "failed"
        comment.error_code = "render_failed"
        service.log_action(
            db,
            tenant_id=tenant_id,
            platform=platform,
            action="message_render_failed",
            campaign_id=campaign.id,
            account_id=account.id,
            details=base,
        )
        return

    contact = service.lead_contact(
        db, account=account, connection=connection, author_id=author_id, author_name=author_name
    )
    comment.contact_id = contact.id
    comment.reply_text = rendered
    comment.status = "queued"
    comment.updated_at = datetime.now(UTC)
    campaign.total_triggers += 1
    db.flush()
    job = enqueue_meta_job(
        db,
        tenant_id=tenant_id,
        job_type=JOB_TYPE,
        payload={"comment_row_id": str(comment.id)},
        settings=settings,
        max_attempts=MAX_ATTEMPTS,
    )
    service.log_action(
        db,
        tenant_id=tenant_id,
        platform=platform,
        action="message_queued",
        campaign_id=campaign.id,
        account_id=account.id,
        details={**log, "contact_id": str(contact.id), "job_id": str(job.id)},
    )
    service.record_cooldown(db, campaign, author_id)


# --- the private reply job ------------------------------------------------------------------


def _send(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, comment: ChannelComment
) -> GraphSendResult | None:
    try:
        token = read_credential(
            db,
            tenant_id=account.tenant_id,
            connection_id=account.connection_id,
            kind=PAGE_TOKEN,
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        return None
    config = graph_client.graph_config(settings)
    with graph_client.graph_transport(config) as transport:
        return FacebookPageClient(transport, config).send_private_reply(
            token, account.external_id, comment.comment_id, comment.reply_text or ""
        )


def _comment_reply(
    db: OrmSession,
    settings: Settings,
    account: MetaChannelAccount,
    comment: ChannelComment,
    campaign: CommentCampaign,
) -> None:
    """The public reply under the comment, after the sent DM (as Instagram); never changes the
    DM outcome. Failures are logged with the same error mapping as the Facebook sends."""
    text = (campaign.comment_reply_text or "").strip()
    if not campaign.comment_reply_enabled or not text:
        return
    error: str | None = None
    try:
        token = read_credential(
            db,
            tenant_id=account.tenant_id,
            connection_id=account.connection_id,
            kind=PAGE_TOKEN,
            key_value=settings.meta_token_encryption_keys,
        )
    except (CredentialMissing, ValueError):
        token, error = None, "no_token"
    if token is not None:
        try:
            config = graph_client.graph_config(settings)
            with graph_client.graph_transport(config) as transport:
                result = FacebookPageClient(transport, config).reply_to_comment(
                    token, comment.comment_id, text
                )
            if not result.success:
                if result.meta_error_code is None and result.error_code in _NO_ANSWER:
                    error = "unknown"
                else:
                    error = map_meta_error(result.meta_error_code, result.meta_error_subcode)
        except Exception:  # noqa: BLE001 - the DM is already sent; nothing here may undo it
            logger.exception("Facebook comment reply raised after a sent DM")
            error = "exception"
    service.log_action(
        db,
        tenant_id=comment.tenant_id,
        platform=comment.platform,
        action="comment_reply_failed" if error else "comment_reply_sent",
        campaign_id=campaign.id,
        account_id=account.id,
        details={"comment_id": comment.comment_id, **({"error_code": error} if error else {})},
    )


def _finish(
    db: OrmSession,
    comment: ChannelComment,
    campaign: CommentCampaign | None,
    account: MetaChannelAccount | None,
    *,
    status: str,
    action: str,
    error_code: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    now = datetime.now(UTC)
    comment.status = status
    comment.error_code = error_code
    comment.updated_at = now
    if status == "sent":
        comment.replied_at = now
    if campaign is not None and status == "sent":
        campaign.successful_sends += 1
    elif campaign is not None and status in {"failed", "expired"}:
        campaign.failed_sends += 1
    details: dict[str, Any] = {"comment_id": comment.comment_id, **(extra or {})}
    if error_code:
        details["error_code"] = error_code
    service.log_action(
        db,
        tenant_id=comment.tenant_id,
        platform=comment.platform,
        action=action,
        campaign_id=comment.campaign_id,
        account_id=account.id if account is not None else comment.account_id,
        details=details,
    )


def handle_private_reply(db: OrmSession, job: Job, settings: Settings) -> str | None:
    raw = (job.payload or {}).get("comment_row_id")
    try:
        row_id = UUID(str(raw))
    except ValueError:
        return "Invalid job payload."
    comment = db.scalar(
        select(ChannelComment)
        .where(ChannelComment.id == row_id, ChannelComment.tenant_id == job.tenant_id)
        .with_for_update()
    )
    if comment is None or comment.platform != "facebook":
        return None
    if comment.status in {"sent", "expired", "skipped", "failed"}:
        # Idempotent: a finished reply is never sent again.
        db.commit()
        return None
    campaign = (
        db.scalar(
            select(CommentCampaign).where(
                CommentCampaign.tenant_id == comment.tenant_id,
                CommentCampaign.id == comment.campaign_id,
            )
        )
        if comment.campaign_id is not None
        else None
    )
    account = db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == comment.tenant_id,
            MetaChannelAccount.id == comment.account_id,
        )
    )
    connection = _connection(db, account) if account is not None else None
    if campaign is None or campaign.status != "active":
        _finish(
            db,
            comment,
            campaign,
            account,
            status="skipped",
            action="message_skipped",
            error_code="campaign_not_active",
        )
        db.commit()
        return None
    if account is None or connection is None or account.status != "connected":
        _finish(
            db,
            comment,
            campaign,
            account,
            status="skipped",
            action="message_skipped",
            error_code="account_not_connected",
        )
        db.commit()
        return None

    comment.status = "sending"
    comment.attempts += 1
    try:
        result = _send(db, settings, account, comment)
    except ValueError:
        # Invalid Graph configuration: retrying cannot fix it.
        result = GraphSendResult(success=False, error_code="unknown")
    if result is None:
        _finish(
            db,
            comment,
            campaign,
            account,
            status="failed",
            action="token_expired",
            error_code="no_token",
        )
        db.commit()
        return None

    if result.success:
        comment.provider_message_id = result.provider_message_id
        _finish(
            db,
            comment,
            campaign,
            account,
            status="sent",
            action="message_sent",
            extra={"provider_message_id": result.provider_message_id},
        )
        psid = normalize_psid((result.raw_response or {}).get("recipient_id"))
        if psid is None:
            logger.warning(
                "Private reply sent without a usable recipient_id; the lead keeps no PSID",
                extra={"comment_row_id": str(comment.id)},
            )
        else:
            service.link_messaging_identity(
                db,
                account=account,
                connection=connection,
                contact_id=comment.contact_id,
                external_id=psid,
            )
        _comment_reply(db, settings, account, comment, campaign)
        recorder.record(
            db,
            account=account,
            connection=connection,
            campaign=campaign,
            comment=comment,
            recipient_id=psid,
            kind="message",
            text=comment.reply_text or "",
            provider_message_id=result.provider_message_id,
            with_comment=True,
        )
        db.commit()
        return None

    if result.error_code == "expired_private_reply":
        _finish(
            db,
            comment,
            campaign,
            account,
            status="expired",
            action="message_expired",
            error_code="expired_private_reply",
        )
        db.commit()
        return None
    if result.meta_error_code is None and result.error_code in _NO_ANSWER:
        # No usable answer: it may have reached Meta, so it is not retried (Many's rule).
        _finish(
            db,
            comment,
            campaign,
            account,
            status="failed",
            action="message_failed",
            error_code="unknown",
        )
        db.commit()
        return None
    error_code = map_meta_error(result.meta_error_code, result.meta_error_subcode)
    if result.retryable and job.attempts < job.max_attempts:
        comment.status = "queued"
        comment.error_code = error_code
        service.log_action(
            db,
            tenant_id=comment.tenant_id,
            platform=comment.platform,
            action="message_failed_retryable",
            campaign_id=campaign.id,
            account_id=account.id,
            details={"comment_id": comment.comment_id, "attempt": job.attempts},
        )
        db.commit()
        raise SendRetry(RETRY_BASE_SECONDS * 2 ** max(0, job.attempts - 1))
    if result.meta_error_code in AUTH_EXPIRED_CODES:
        mark_auth_expired(account, connection)
    _finish(
        db,
        comment,
        campaign,
        account,
        status="failed",
        action="message_failed",
        error_code=error_code,
    )
    db.commit()
    return None


def register() -> None:
    register_processor("facebook", "comment", process_comment)
    register_job(JOB_TYPE, handle_private_reply)
