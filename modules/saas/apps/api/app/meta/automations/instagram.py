"""Instagram comment-to-DM pipeline and follow gate on native accounts (D5b).

Logic carried from Many `workers/tasks.py` (the Instagram comment and postback loops of
`process_webhook_event`, `_send_private_reply_impl`, `send_follow_prompt_card`,
`check_follow_and_deliver`), `campaign_service.py`, `comment_service.py`, `cooldown_service.py`,
`lead_service.py` and `template_service.py` (all read only; the frozen Instagram files are not
touched). Same tables and API as the Facebook pipeline (D4a); the steps keep Many's order:
account connected -> store the comment once -> match active automations -> cooldown -> render
the DM -> lead (a Business Mind contact) -> queue the send as a `meta_*` job (ADR-028) ->
cooldown recorded.

Two delivery modes (`comment_campaigns.delivery_mode`):
- instant: the DM is the comment's private reply (`meta_instagram_private_reply`).
- follow_prompt: the private reply is a card with an "I'm following!" postback button
  (`meta_instagram_follow_prompt`); the comment row becomes `prompt_sent`. A tap arrives as an
  `instagram/postback` event and queues `meta_instagram_follow_check`, which asks Meta whether
  the person follows the account: yes -> the DM goes to the person's id (the tap opened the
  24-hour window; Meta allows one private reply per comment, already used by the card);
  no or unknown -> the same card is sent again so the button is live again.

Differences from Many, on purpose:
- One private reply per comment: only the oldest matching automation answers (as Facebook).
- The lead is a contact. The commenter's Instagram-scoped id is linked as the contact's
  Instagram identity (Many keys the lead on it), so a DM from that person lands on the lead.
- The card's button carries the comment row id (Many: the prompt message row id); the tap is
  only honoured for a comment of the account the tap was addressed to (tenant and account).
- A send that may have reached Meta (timeout, network error) is never retried.
- The public comment reply (`comment_reply_enabled`) is posted after the DM, as Many did for
  Instagram; its failure never changes the DM outcome.
"""

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as OrmSession

from app.channels.outbound import SendRetry
from app.core.config import Settings
from app.db.models import (
    ChannelConnection,
    Contact,
    ContactIdentity,
    Conversation,
    Job,
    Message,
    MetaChannelAccount,
)
from app.meta.automations import recorder, service
from app.meta.automations.matching import render_template
from app.meta.automations.models import ChannelComment, CommentCampaign
from app.meta.events import MetaEvent, register_processor
from app.meta.facebook.errors import map_meta_error
from app.meta.facebook.sender import mark_auth_expired
from app.meta.graph import GraphSendResult
from app.meta.graph.errors import AUTH_EXPIRED_CODES
from app.meta.instagram.messaging import (
    FOLLOW_BUTTON_LABEL,
    FOLLOW_CHECK_PREFIX,
    InstagramMessagingClient,
    account_token,
    messaging_client,
)
from app.meta.instagram.processors import normalize_igsid
from app.meta.jobs import enqueue_meta_job, register_job

logger = logging.getLogger(__name__)

REPLY_JOB = "meta_instagram_private_reply"
PROMPT_JOB = "meta_instagram_follow_prompt"
FOLLOW_CHECK_JOB = "meta_instagram_follow_check"
# Many: max_retries=4, so five tries in all, 60 s doubling between them.
MAX_ATTEMPTS = 5
RETRY_BASE_SECONDS = 60.0
_NO_ANSWER = {"network_error", "timeout", "http_error", "invalid_json"}
_WAITING = {"queued", "sending"}


def _connection(db: OrmSession, account: MetaChannelAccount) -> ChannelConnection | None:
    return db.scalar(
        select(ChannelConnection).where(
            ChannelConnection.tenant_id == account.tenant_id,
            ChannelConnection.id == account.connection_id,
        )
    )


def lead_contact(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    connection: ChannelConnection,
    author_id: str,
    author_name: str | None,
) -> Contact:
    """Many `upsert_lead_from_comment`: the person's existing contact on this account (their
    Instagram identity, or an earlier comment), else a new lead contact. The commenter's id is
    linked as the contact's Instagram identity, so their DMs land on the same contact."""
    held = db.scalar(
        select(Contact)
        .join(
            ContactIdentity,
            (ContactIdentity.contact_id == Contact.id)
            & (ContactIdentity.tenant_id == Contact.tenant_id),
        )
        .where(
            ContactIdentity.tenant_id == account.tenant_id,
            ContactIdentity.connection_id == connection.id,
            ContactIdentity.external_id == author_id,
        )
    )
    if held is not None:
        return held
    contact = service.lead_contact(
        db, account=account, connection=connection, author_id=author_id, author_name=author_name
    )
    igsid = normalize_igsid(author_id)
    if igsid is not None:
        service.link_messaging_identity(
            db, account=account, connection=connection, contact_id=contact.id, external_id=igsid
        )
    return contact


def process_comment(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    """The registered `instagram/comment` processor. Never commits (the router's job does)."""
    payload = event.payload
    comment_id = str(payload.get("comment_id") or "").strip()
    if not comment_id:
        return
    media_id = str(payload.get("media_id") or "").strip() or None
    author_id = str(payload.get("commenter_ig_id") or "").strip() or None
    raw_name = payload.get("username")
    author_name = raw_name.strip()[:255] if isinstance(raw_name, str) else None
    text = str(payload.get("comment_text") or "")
    tenant_id, platform = account.tenant_id, account.platform
    base = {"comment_id": comment_id, "media_id": media_id}

    if author_id is not None and author_id == account.external_id:
        # The account commenting on its own post never triggers an automation.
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
        post_id=media_id,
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

    matches = service.find_matching_campaigns(db, account, media_id, text)
    if not matches:
        comment.status = "no_match"
        service.log_no_match(db, account, post_id=media_id, comment_text=text, base=base)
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

    contact = lead_contact(
        db, account=account, connection=connection, author_id=author_id, author_name=author_name
    )
    follow_gate = campaign.delivery_mode == "follow_prompt"
    comment.contact_id = contact.id
    # Instant: the private reply. Follow gate: the DM sent once the follow is confirmed.
    comment.reply_text = rendered
    comment.status = "queued"
    comment.updated_at = datetime.now(UTC)
    campaign.total_triggers += 1
    db.flush()
    job = enqueue_meta_job(
        db,
        tenant_id=tenant_id,
        job_type=PROMPT_JOB if follow_gate else REPLY_JOB,
        payload={"comment_row_id": str(comment.id)},
        settings=settings,
        max_attempts=MAX_ATTEMPTS,
    )
    service.log_action(
        db,
        tenant_id=tenant_id,
        platform=platform,
        action="follow_prompt_queued" if follow_gate else "message_queued",
        campaign_id=campaign.id,
        account_id=account.id,
        details={
            **log,
            "contact_id": str(contact.id),
            "job_id": str(job.id),
            "delivery_mode": campaign.delivery_mode,
        },
    )
    service.record_cooldown(db, campaign, author_id)


def process_postback(
    db: OrmSession, settings: Settings, account: MetaChannelAccount, event: MetaEvent
) -> None:
    """The registered `instagram/postback` processor: a tap on a follow-prompt card.

    Other postback payloads (and quick replies) are not owned by this feature and are ignored,
    as in Many. The referenced comment must belong to this tenant AND this account."""
    payload = event.payload
    raw = payload.get("postback_payload")
    if not isinstance(raw, str) or not raw.startswith(FOLLOW_CHECK_PREFIX):
        return
    try:
        row_id = UUID(raw[len(FOLLOW_CHECK_PREFIX) :].strip())
    except ValueError:
        return
    sender = normalize_igsid(payload.get("sender_ig_id"))
    if sender is None or account.status != "connected":
        return
    comment = db.scalar(
        select(ChannelComment).where(
            ChannelComment.tenant_id == account.tenant_id,
            ChannelComment.account_id == account.id,
            ChannelComment.platform == "instagram",
            ChannelComment.id == row_id,
        )
    )
    if comment is None:
        service.log_action(
            db,
            tenant_id=account.tenant_id,
            platform=account.platform,
            action="follow_check_skipped",
            account_id=account.id,
            details={"reason": "unknown_prompt"},
        )
        return
    details = {
        "comment_id": comment.comment_id,
        "sender_matches_author": sender == comment.author_id,
    }
    if comment.status != "prompt_sent":
        service.log_action(
            db,
            tenant_id=account.tenant_id,
            platform=account.platform,
            action="follow_check_skipped",
            campaign_id=comment.campaign_id,
            account_id=account.id,
            details={**details, "reason": f"status_{comment.status}"},
        )
        return
    service.log_action(
        db,
        tenant_id=account.tenant_id,
        platform=account.platform,
        action="follow_check_postback_received",
        campaign_id=comment.campaign_id,
        account_id=account.id,
        details=details,
    )
    connection = _connection(db, account)
    campaign = db.scalar(
        select(CommentCampaign).where(
            CommentCampaign.tenant_id == comment.tenant_id,
            CommentCampaign.id == comment.campaign_id,
        )
    )
    if connection is not None and campaign is not None:
        mid = payload.get("mid")
        recorder.record(
            db,
            account=account,
            connection=connection,
            campaign=campaign,
            comment=comment,
            recipient_id=sender,
            kind="tap",
            text=(campaign.follow_prompt_button_label or "").strip() or FOLLOW_BUTTON_LABEL,
            provider_message_id=mid if isinstance(mid, str) else None,
        )
    enqueue_meta_job(
        db,
        tenant_id=account.tenant_id,
        job_type=FOLLOW_CHECK_JOB,
        payload={"comment_row_id": str(comment.id)},
        settings=settings,
        max_attempts=MAX_ATTEMPTS,
    )


# --- the send jobs --------------------------------------------------------------------------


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


Loaded = tuple[ChannelComment, CommentCampaign, MetaChannelAccount, ChannelConnection]


def _load(db: OrmSession, job: Job, waiting: set[str]) -> Loaded | None:
    """The job's comment (locked) and its automation, account and connection, or None when
    there is nothing to send (finished, paused, disconnected). Commits in that case."""
    raw = (job.payload or {}).get("comment_row_id")
    try:
        row_id = UUID(str(raw))
    except ValueError:
        return None
    comment = db.scalar(
        select(ChannelComment)
        .where(ChannelComment.id == row_id, ChannelComment.tenant_id == job.tenant_id)
        .with_for_update()
    )
    if comment is None or comment.platform != "instagram":
        return None
    if comment.status not in waiting:
        # Idempotent: a finished step is never sent again.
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
    return comment, campaign, account, connection


def _link_recipient(
    db: OrmSession,
    account: MetaChannelAccount,
    connection: ChannelConnection,
    comment: ChannelComment,
    result: GraphSendResult,
) -> None:
    """The Send API answers with the person's Instagram-scoped id: keep it on the lead."""
    igsid = normalize_igsid((result.raw_response or {}).get("recipient_id"))
    if igsid is not None:
        service.link_messaging_identity(
            db,
            account=account,
            connection=connection,
            contact_id=comment.contact_id,
            external_id=igsid,
        )


def _record_sent(
    db: OrmSession,
    loaded: Loaded,
    result: GraphSendResult,
    *,
    kind: recorder.Kind,
    with_comment: bool,
) -> None:
    """Show the sent card or message in the inbox, labelled as this automation's."""
    comment, campaign, account, connection = loaded
    text = comment.reply_text or ""
    if kind == "follow_card":
        parts = (campaign.follow_prompt_title, campaign.follow_prompt_description)
        text = "\n".join(part.strip() for part in parts if part and part.strip())
    recipient = normalize_igsid((result.raw_response or {}).get("recipient_id"))
    recorder.record(
        db,
        account=account,
        connection=connection,
        campaign=campaign,
        comment=comment,
        recipient_id=recipient or normalize_igsid(comment.author_id),
        kind=kind,
        text=text,
        provider_message_id=result.provider_message_id,
        with_comment=with_comment,
    )


def _has_interacted(db: OrmSession, connection: ChannelConnection, igsid: str) -> bool:
    """The person wrote to this account or tapped a card before. Only then does Meta share
    whether they follow it (user consent); a comment alone does not count."""
    return (
        db.scalar(
            select(Message.id)
            .join(
                Conversation,
                (Conversation.tenant_id == Message.tenant_id)
                & (Conversation.id == Message.conversation_id),
            )
            .where(
                Conversation.tenant_id == connection.tenant_id,
                Conversation.connection_id == connection.id,
                Conversation.external_conversation_id == igsid,
                or_(
                    Message.sender_type == "visitor",
                    Message.automation["kind"].as_string() == "tap",
                ),
            )
            .limit(1)
        )
        is not None
    )


def _comment_reply(
    db: OrmSession,
    client: InstagramMessagingClient,
    token: str,
    comment: ChannelComment,
    campaign: CommentCampaign,
    account: MetaChannelAccount,
) -> None:
    """Many: the public reply under the comment, after the DM; never changes the DM outcome."""
    text = (campaign.comment_reply_text or "").strip()
    if not campaign.comment_reply_enabled or not text:
        return
    try:
        result = client.reply_to_comment(token, comment.comment_id, text)
        ok = result.success
        error = None if ok else result.error_code
    except Exception:  # noqa: BLE001 - the DM is already sent; nothing here may undo it
        logger.exception("Instagram comment reply raised after a sent DM")
        ok, error = False, "exception"
    service.log_action(
        db,
        tenant_id=comment.tenant_id,
        platform=comment.platform,
        action="comment_reply_sent" if ok else "comment_reply_failed",
        campaign_id=campaign.id,
        account_id=account.id,
        details={"comment_id": comment.comment_id, **({"error_code": error} if error else {})},
    )


def _failed(
    db: OrmSession,
    job: Job,
    loaded: Loaded,
    result: GraphSendResult,
    *,
    retry_status: str,
    failed_action: str,
) -> None:
    """Many's outcome rules for a send that did not succeed (commits or raises SendRetry)."""
    comment, campaign, account, connection = loaded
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
        return
    if result.meta_error_code is None and result.error_code in _NO_ANSWER:
        # No usable answer: it may have reached Meta, so it is not retried (Many's rule).
        _finish(
            db,
            comment,
            campaign,
            account,
            status="failed",
            action=failed_action,
            error_code="unknown",
        )
        db.commit()
        return
    error_code = map_meta_error(result.meta_error_code, result.meta_error_subcode)
    if result.retryable and job.attempts < job.max_attempts:
        comment.status = retry_status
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
        db, comment, campaign, account, status="failed", action=failed_action, error_code=error_code
    )
    db.commit()


def _no_token(db: OrmSession, loaded: Loaded) -> None:
    comment, campaign, account, _connection_row = loaded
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


_CONFIG_ERROR = GraphSendResult(success=False, error_code="unknown")


def handle_private_reply(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Instant mode: the DM is the comment's private reply."""
    loaded = _load(db, job, _WAITING)
    if loaded is None:
        return None
    comment, campaign, account, connection = loaded
    comment.status = "sending"
    comment.attempts += 1
    token = account_token(db, settings, account)
    if token is None:
        _no_token(db, loaded)
        return None
    try:
        with messaging_client(settings, account) as client:
            result = client.send_private_reply(
                token, account.external_id, comment.comment_id, comment.reply_text or ""
            )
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
                _link_recipient(db, account, connection, comment, result)
                _comment_reply(db, client, token, comment, campaign, account)
                _record_sent(db, loaded, result, kind="message", with_comment=True)
                db.commit()
                return None
    except ValueError:
        # Invalid Graph configuration: retrying cannot fix it.
        result = _CONFIG_ERROR
    _failed(db, job, loaded, result, retry_status="queued", failed_action="message_failed")
    return None


def handle_follow_prompt(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Follow gate, step 1: the card is the comment's private reply. A person Meta already
    confirms as a follower skips the card: the DM itself is the private reply."""
    loaded = _load(db, job, _WAITING)
    if loaded is None:
        return None
    comment, campaign, account, connection = loaded
    comment.status = "sending"
    comment.attempts += 1
    token = account_token(db, settings, account)
    if token is None:
        _no_token(db, loaded)
        return None
    try:
        with messaging_client(settings, account) as client:
            known = normalize_igsid(comment.author_id)
            if (
                known is not None
                and _has_interacted(db, connection, known)
                and client.is_following(token, known) is True
            ):
                result = client.send_private_reply(
                    token, account.external_id, comment.comment_id, comment.reply_text or ""
                )
                if not result.success:
                    _failed(
                        db,
                        job,
                        loaded,
                        result,
                        retry_status="queued",
                        failed_action="message_failed",
                    )
                    return None
                comment.provider_message_id = result.provider_message_id
                _finish(
                    db,
                    comment,
                    campaign,
                    account,
                    status="sent",
                    action="already_following_delivered",
                    extra={"provider_message_id": result.provider_message_id},
                )
                _link_recipient(db, account, connection, comment, result)
                _comment_reply(db, client, token, comment, campaign, account)
                _record_sent(db, loaded, result, kind="message", with_comment=True)
                db.commit()
                return None
            result = client.send_follow_prompt_card(
                token,
                account.external_id,
                title=campaign.follow_prompt_title or "",
                description=campaign.follow_prompt_description or "",
                profile_url=campaign.follow_prompt_profile_url,
                button_label=campaign.follow_prompt_button_label,
                profile_label=campaign.follow_prompt_profile_label,
                postback_ref=str(comment.id),
                comment_id=comment.comment_id,
            )
    except ValueError:
        result = _CONFIG_ERROR
    if not result.success:
        _failed(db, job, loaded, result, retry_status="queued", failed_action="message_failed")
        return None
    now = datetime.now(UTC)
    comment.status = "prompt_sent"
    comment.error_code = None
    comment.provider_message_id = result.provider_message_id
    comment.updated_at = now
    _link_recipient(db, account, connection, comment, result)
    for action in ("follow_prompt_sent", "follow_prompt_awaiting_tap"):
        service.log_action(
            db,
            tenant_id=comment.tenant_id,
            platform=comment.platform,
            action=action,
            campaign_id=campaign.id,
            account_id=account.id,
            details={
                "comment_id": comment.comment_id,
                "provider_message_id": result.provider_message_id,
            },
        )
    _record_sent(db, loaded, result, kind="follow_card", with_comment=True)
    db.commit()
    return None


def handle_follow_check(db: OrmSession, job: Job, settings: Settings) -> str | None:
    """Follow gate, step 2 (after a tap): DM when the follow is confirmed, else the card again.

    The DM goes to the commenter's id (Many: the lead's id), not as a private reply: the card
    used the one private reply Meta allows per comment, and the tap opened the 24-hour window."""
    loaded = _load(db, job, {"prompt_sent"})
    if loaded is None:
        return None
    comment, campaign, account, connection = loaded
    recipient = normalize_igsid(comment.author_id)
    if recipient is None:
        _finish(
            db,
            comment,
            campaign,
            account,
            status="skipped",
            action="follow_check_skipped",
            error_code="no_author",
        )
        db.commit()
        return None
    token = account_token(db, settings, account)
    if token is None:
        service.log_action(
            db,
            tenant_id=comment.tenant_id,
            platform=comment.platform,
            action="token_expired",
            campaign_id=campaign.id,
            account_id=account.id,
            details={"comment_id": comment.comment_id, "context": "follow_check"},
        )
        db.commit()
        return None
    try:
        with messaging_client(settings, account) as client:
            following = client.is_following(token, recipient)
            if following is True:
                service.log_action(
                    db,
                    tenant_id=comment.tenant_id,
                    platform=comment.platform,
                    action="follow_confirmed_delivering",
                    campaign_id=campaign.id,
                    account_id=account.id,
                    details={"comment_id": comment.comment_id},
                )
                comment.attempts += 1
                result = client.send_direct_message(
                    token, account.external_id, recipient, comment.reply_text or ""
                )
                if result.success:
                    comment.provider_message_id = result.provider_message_id
                    _finish(
                        db,
                        comment,
                        campaign,
                        account,
                        status="sent",
                        action="final_delivery_sent",
                        extra={"provider_message_id": result.provider_message_id},
                    )
                    _comment_reply(db, client, token, comment, campaign, account)
                    _record_sent(db, loaded, result, kind="message", with_comment=False)
                    db.commit()
                    return None
            else:
                resend = client.send_follow_prompt_card(
                    token,
                    account.external_id,
                    title=campaign.follow_prompt_title or "",
                    description=campaign.follow_prompt_description or "",
                    profile_url=campaign.follow_prompt_profile_url,
                    button_label=campaign.follow_prompt_button_label,
                    profile_label=campaign.follow_prompt_profile_label,
                    postback_ref=str(comment.id),
                    recipient_id=recipient,
                )
                service.log_action(
                    db,
                    tenant_id=comment.tenant_id,
                    platform=comment.platform,
                    action=(
                        "follow_reprompt_failed"
                        if not resend.success
                        # None: Meta gave no usable answer; the person may well be a follower.
                        else "follow_check_no_answer_reprompted"
                        if following is None
                        else "follow_not_confirmed_reprompted"
                    ),
                    campaign_id=campaign.id,
                    account_id=account.id,
                    details={
                        "comment_id": comment.comment_id,
                        "is_following": following,
                        **({} if resend.success else {"error_code": resend.error_code}),
                    },
                )
                if resend.success:
                    _record_sent(db, loaded, resend, kind="follow_card", with_comment=False)
                db.commit()
                return None
    except ValueError:
        result = _CONFIG_ERROR
    _failed(
        db, job, loaded, result, retry_status="prompt_sent", failed_action="final_delivery_failed"
    )
    return None


def register() -> None:
    register_processor("instagram", "comment", process_comment)
    register_processor("instagram", "postback", process_postback)
    register_job(REPLY_JOB, handle_private_reply)
    register_job(PROMPT_JOB, handle_follow_prompt)
    register_job(FOLLOW_CHECK_JOB, handle_follow_check)
