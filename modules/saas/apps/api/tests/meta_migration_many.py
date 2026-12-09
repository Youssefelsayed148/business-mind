"""A Many-shaped source database for the D7 migration tests.

Many's models (`backend/app/models`) live in another `app` package and cannot be imported next to
Business Mind's, so this is a minimal DDL of the tables and columns the migration reads, copied
from those models (types and the uniqueness rules that matter). Test data only: no real ids,
tokens or people.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.engine import Connection

MANY_DDL = """
CREATE TABLE alembic_version (version_num varchar(64) PRIMARY KEY);
CREATE TABLE workspaces (
  id uuid PRIMARY KEY, name varchar(255), slug varchar(255) UNIQUE, saas_tenant_id uuid,
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE users (
  id uuid PRIMARY KEY, email varchar(255) UNIQUE, password_hash varchar(255),
  role varchar(50), created_at timestamptz DEFAULT now());
CREATE TABLE whatsapp_accounts (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  phone_number_id varchar(255) UNIQUE, display_phone_number varchar(50),
  whatsapp_business_account_id varchar(255), status varchar(50) DEFAULT 'connected',
  business_vertical varchar(50) DEFAULT 'general', ai_enabled boolean DEFAULT false,
  ai_business_profile text, ai_tone_instructions text, ai_daily_message_cap int DEFAULT 100,
  ai_handoff_after_turns int DEFAULT 8, quality_rating varchar(20),
  messaging_limit_tier varchar(30), outreach_paused boolean NOT NULL DEFAULT false,
  outreach_paused_reason text, outreach_paused_at timestamptz, health_checked_at timestamptz,
  ctwa_counts_as_consent boolean NOT NULL DEFAULT false,
  transactional_utility_attested boolean NOT NULL DEFAULT false,
  opt_out_keywords jsonb, opt_in_keywords jsonb, opt_in_welcome_message text,
  outreach_daily_cap int NOT NULL DEFAULT 250,
  opt_in_link_salt uuid NOT NULL DEFAULT gen_random_uuid(),
  saas_delegation_enabled boolean NOT NULL DEFAULT false, saas_connection_id varchar(64),
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE facebook_pages (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  page_id varchar(255) UNIQUE, page_name varchar(255), status varchar(50) DEFAULT 'connected',
  business_vertical varchar(50) DEFAULT 'general', ai_enabled boolean DEFAULT false,
  ai_cold_dm_enabled boolean DEFAULT false, ai_business_profile text, ai_tone_instructions text,
  ai_daily_message_cap int DEFAULT 100, ai_handoff_after_turns int DEFAULT 8,
  saas_delegation_enabled boolean NOT NULL DEFAULT false, saas_connection_id varchar(64),
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE instagram_accounts (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  ig_user_id varchar(255) UNIQUE, ig_username varchar(255), status varchar(50) DEFAULT 'connected',
  business_vertical varchar(50) DEFAULT 'general', ai_enabled boolean DEFAULT false,
  ai_cold_dm_enabled boolean DEFAULT false, ai_business_profile text, ai_tone_instructions text,
  ai_daily_message_cap int DEFAULT 100, ai_handoff_after_turns int DEFAULT 8,
  saas_delegation_enabled boolean NOT NULL DEFAULT false, saas_connection_id varchar(64),
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE whatsapp_tokens (
  id uuid PRIMARY KEY, whatsapp_account_id uuid NOT NULL REFERENCES whatsapp_accounts(id),
  access_token text, token_type varchar(50), status varchar(50) DEFAULT 'active',
  expires_at timestamptz, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE facebook_tokens (
  id uuid PRIMARY KEY, facebook_page_id uuid NOT NULL REFERENCES facebook_pages(id),
  access_token text, token_type varchar(50), status varchar(50) DEFAULT 'active',
  expires_at timestamptz, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE meta_tokens (
  id uuid PRIMARY KEY, instagram_account_id uuid NOT NULL REFERENCES instagram_accounts(id),
  access_token text, token_type varchar(50), status varchar(50) DEFAULT 'active',
  expires_at timestamptz, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE campaigns (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  instagram_account_id uuid NOT NULL REFERENCES instagram_accounts(id), name varchar(255),
  description text, media_id varchar(255), media_url text,
  target_scope varchar(50) DEFAULT 'any_media', target_media_url text,
  target_media_shortcode varchar(255), target_media_id varchar(255),
  target_media_type varchar(50) DEFAULT 'unknown', target_media_label varchar(255),
  match_type varchar(50) DEFAULT 'contains', message_template text DEFAULT '', link_url text,
  cooldown_hours int DEFAULT 168, status varchar(50) DEFAULT 'draft',
  delivery_mode varchar(50) DEFAULT 'instant', follow_prompt_title text,
  follow_prompt_description text, follow_prompt_profile_url text,
  comment_reply_enabled boolean DEFAULT false, comment_reply_text text,
  ai_enabled boolean DEFAULT false, ai_handoff_after_turns int DEFAULT 8,
  total_triggers int DEFAULT 0, successful_sends int DEFAULT 0, failed_sends int DEFAULT 0,
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE campaign_keywords (
  id uuid PRIMARY KEY, campaign_id uuid NOT NULL REFERENCES campaigns(id),
  normalized_keyword varchar(255), created_at timestamptz DEFAULT now(),
  UNIQUE (campaign_id, normalized_keyword));
CREATE TABLE facebook_campaigns (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  facebook_page_id uuid NOT NULL REFERENCES facebook_pages(id), name varchar(255),
  description text, post_id varchar(255), target_scope varchar(50) DEFAULT 'any_post',
  target_post_id varchar(255), target_post_label varchar(255),
  match_type varchar(50) DEFAULT 'contains', message_template text DEFAULT '', link_url text,
  cooldown_hours int DEFAULT 168, status varchar(50) DEFAULT 'draft',
  delivery_mode varchar(50) DEFAULT 'instant', comment_reply_enabled boolean DEFAULT false,
  comment_reply_text text, ai_enabled boolean DEFAULT false, ai_handoff_after_turns int DEFAULT 8,
  total_triggers int DEFAULT 0, successful_sends int DEFAULT 0, failed_sends int DEFAULT 0,
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE facebook_campaign_keywords (
  id uuid PRIMARY KEY, campaign_id uuid NOT NULL REFERENCES facebook_campaigns(id),
  normalized_keyword varchar(255), created_at timestamptz DEFAULT now(),
  UNIQUE (campaign_id, normalized_keyword));
CREATE TABLE leads (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  instagram_account_id uuid REFERENCES instagram_accounts(id),
  platform varchar(50) DEFAULT 'instagram',
  whatsapp_account_id uuid REFERENCES whatsapp_accounts(id),
  facebook_page_id uuid REFERENCES facebook_pages(id), ig_user_id varchar(255),
  ig_username varchar(255), facebook_psid varchar(255), lead_source varchar(50) DEFAULT 'campaign',
  last_seen_at timestamptz, source_campaign_id uuid, source_comment_id uuid,
  status varchar(50) DEFAULT 'new', created_at timestamptz DEFAULT now());
CREATE TABLE whatsapp_contacts (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  whatsapp_account_id uuid NOT NULL REFERENCES whatsapp_accounts(id), wa_id varchar(32) NOT NULL,
  display_name varchar(255), lead_id uuid REFERENCES leads(id),
  marketing_consent varchar(20) NOT NULL DEFAULT 'unknown', consent_source varchar(40),
  consent_at timestamptz, opted_out_at timestamptz, last_inbound_at timestamptz,
  free_entry_point_expires_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (whatsapp_account_id, wa_id));
CREATE TABLE whatsapp_consent_events (
  id uuid PRIMARY KEY, contact_id uuid NOT NULL REFERENCES whatsapp_contacts(id),
  workspace_id uuid NOT NULL REFERENCES workspaces(id), event_type varchar(20) NOT NULL,
  source varchar(40) NOT NULL, evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
  actor_user_id uuid REFERENCES users(id), created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE whatsapp_templates (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  whatsapp_account_id uuid NOT NULL REFERENCES whatsapp_accounts(id),
  meta_template_id varchar(255), name varchar(512) NOT NULL, language varchar(16) NOT NULL,
  category varchar(20) NOT NULL, status varchar(20) NOT NULL DEFAULT 'draft',
  rejection_reason text, components jsonb NOT NULL DEFAULT '[]'::jsonb,
  quality_score varchar(20), last_synced_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (whatsapp_account_id, name, language));
CREATE TABLE whatsapp_qr_codes (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  whatsapp_account_id uuid NOT NULL REFERENCES whatsapp_accounts(id), code varchar(32) NOT NULL,
  label varchar(100) NOT NULL, tag varchar(40), prefilled_message varchar(140) NOT NULL,
  deep_link_url varchar(255) NOT NULL, created_by uuid REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(), deleted_at timestamptz,
  UNIQUE (whatsapp_account_id, code));
CREATE TABLE whatsapp_campaigns (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  whatsapp_account_id uuid NOT NULL REFERENCES whatsapp_accounts(id),
  template_id uuid NOT NULL REFERENCES whatsapp_templates(id), name varchar(255) NOT NULL,
  status varchar(20) NOT NULL DEFAULT 'draft', scheduled_at timestamptz, completed_at timestamptz,
  throttle_per_minute int NOT NULL DEFAULT 30, variable_mapping jsonb NOT NULL DEFAULT '{}'::jsonb,
  total_recipients int NOT NULL DEFAULT 0, sent_count int NOT NULL DEFAULT 0,
  delivered_count int NOT NULL DEFAULT 0, read_count int NOT NULL DEFAULT 0,
  failed_count int NOT NULL DEFAULT 0, skipped_count int NOT NULL DEFAULT 0,
  created_by uuid NOT NULL REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE conversations (
  id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
  lead_id uuid NOT NULL REFERENCES leads(id), campaign_id uuid REFERENCES campaigns(id),
  facebook_campaign_id uuid REFERENCES facebook_campaigns(id),
  instagram_account_id uuid REFERENCES instagram_accounts(id),
  platform varchar(50) DEFAULT 'instagram',
  whatsapp_account_id uuid REFERENCES whatsapp_accounts(id),
  facebook_page_id uuid REFERENCES facebook_pages(id), status varchar(50) DEFAULT 'bot_active',
  handoff_reason varchar(50), turn_count int DEFAULT 0, last_message_at timestamptz,
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE messages (
  id uuid PRIMARY KEY, campaign_id uuid, lead_id uuid REFERENCES leads(id), comment_id uuid,
  facebook_campaign_id uuid, facebook_comment_id uuid,
  conversation_id uuid REFERENCES conversations(id), whatsapp_campaign_id uuid,
  whatsapp_template_id uuid, direction varchar(20) DEFAULT 'outbound',
  rendered_body text, content text, message_type varchar(50) DEFAULT 'final_delivery',
  status varchar(50) DEFAULT 'queued', provider_message_id varchar(255),
  error_code varchar(100), error_message text, retryable boolean DEFAULT false,
  retry_count int DEFAULT 0, delivered_at timestamptz, read_at timestamptz,
  created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE whatsapp_campaign_recipients (
  id uuid PRIMARY KEY,
  campaign_id uuid NOT NULL REFERENCES whatsapp_campaigns(id) ON DELETE CASCADE,
  contact_id uuid NOT NULL REFERENCES whatsapp_contacts(id),
  status varchar(30) NOT NULL DEFAULT 'pending', message_id uuid REFERENCES messages(id),
  provider_message_id varchar(255), error_code varchar(100), error_message text,
  sent_at timestamptz, UNIQUE (campaign_id, contact_id));
CREATE TABLE audit_logs (
  id uuid PRIMARY KEY, actor_user_id uuid, actor_email varchar(255), action varchar(100),
  entity_type varchar(100), entity_id uuid, entity_name varchar(255),
  severity varchar(50) DEFAULT 'info', message text, metadata jsonb,
  created_at timestamptz DEFAULT now());
"""

T0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


def reset_many(conn: Connection) -> None:
    conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
    conn.execute(text("CREATE SCHEMA public"))
    for statement in MANY_DDL.split(";"):
        if statement.strip():
            conn.execute(text(statement))
    conn.execute(text("INSERT INTO alembic_version VALUES ('0033_sso_link')"))


def _insert(conn: Connection, table: str, **values: Any) -> UUID:
    values.setdefault("id", uuid4())
    columns = ", ".join(values)
    rendered = {k: json.dumps(v) if isinstance(v, dict | list) else v for k, v in values.items()}
    casts = ", ".join(
        f"CAST(:{k} AS jsonb)" if isinstance(v, dict | list) else f":{k}" for k, v in values.items()
    )
    conn.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({casts})"), rendered)
    identifier = values["id"]
    assert isinstance(identifier, UUID)
    return identifier


@dataclass
class ManyWorkspace:
    id: UUID
    wa: UUID
    fb: UUID | None = None
    ig: UUID | None = None
    wa_lead: UUID | None = None
    ig_lead: UUID | None = None
    fb_lead: UUID | None = None
    wa_conversation: UUID | None = None
    ig_conversation: UUID | None = None
    wa_contact: UUID | None = None


def seed_workspace(
    conn: Connection,
    *,
    slug: str,
    phone: str,
    wa_id: str,
    fernet: Fernet,
    user_id: UUID,
    full: bool = True,
    saas_connection_id: str | None = None,
) -> ManyWorkspace:
    """One workspace: a WhatsApp number (+ Page and Instagram account when `full`), leads,
    consent, a template, a QR code, a running campaign, comment campaigns, conversations,
    messages and audit rows."""
    ws = _insert(conn, "workspaces", name=slug, slug=slug)
    wa = _insert(
        conn,
        "whatsapp_accounts",
        workspace_id=ws,
        phone_number_id=phone,
        display_phone_number=f"+{phone}",
        whatsapp_business_account_id=f"waba-{phone}",
        ai_enabled=True,
        opt_in_keywords=["START"],
        outreach_daily_cap=300,
        saas_delegation_enabled=saas_connection_id is not None,
        saas_connection_id=saas_connection_id,
        created_at=T0,
        updated_at=T0,
    )
    _insert(
        conn,
        "whatsapp_tokens",
        whatsapp_account_id=wa,
        access_token=fernet.encrypt(f"wa-token-{slug}".encode()).decode(),
        status="active",
        expires_at=T0 + timedelta(days=60),
        created_at=T0,
        updated_at=T0,
    )
    result = ManyWorkspace(id=ws, wa=wa)
    result.wa_lead = _insert(
        conn,
        "leads",
        workspace_id=ws,
        platform="whatsapp",
        whatsapp_account_id=wa,
        ig_user_id=wa_id,
        created_at=T0,
        last_seen_at=T0 + timedelta(hours=1),
    )
    contact = _insert(
        conn,
        "whatsapp_contacts",
        workspace_id=ws,
        whatsapp_account_id=wa,
        wa_id=wa_id,
        display_name="Test Customer",
        lead_id=result.wa_lead,
        marketing_consent="opted_in",
        consent_source="inbound_keyword",
        consent_at=T0,
        created_at=T0,
        updated_at=T0,
    )
    result.wa_contact = contact
    for kind, offset in (("opt_in_unverified", 0), ("opt_in", 1)):
        _insert(
            conn,
            "whatsapp_consent_events",
            contact_id=contact,
            workspace_id=ws,
            event_type=kind,
            source="inbound_keyword",
            evidence={"keyword": "START"},
            actor_user_id=user_id,
            created_at=T0 + timedelta(minutes=offset),
        )
    template = _insert(
        conn,
        "whatsapp_templates",
        workspace_id=ws,
        whatsapp_account_id=wa,
        meta_template_id=f"tpl-{slug}",
        name="welcome",
        language="en",
        category="marketing",
        status="approved",
        components=[{"type": "BODY", "text": "Hi {{1}}"}],
        created_at=T0,
        updated_at=T0,
    )
    _insert(
        conn,
        "whatsapp_qr_codes",
        workspace_id=ws,
        whatsapp_account_id=wa,
        code=f"QR{slug}",
        label="Shop window",
        tag="window",
        prefilled_message="START window",
        deep_link_url=f"https://wa.me/message/QR{slug}",
        created_by=user_id,
        created_at=T0,
    )
    campaign = _insert(
        conn,
        "whatsapp_campaigns",
        workspace_id=ws,
        whatsapp_account_id=wa,
        template_id=template,
        name="Spring",
        status="running",
        throttle_per_minute=30,
        total_recipients=2,
        sent_count=1,
        created_by=user_id,
        created_at=T0,
        updated_at=T0,
    )
    _insert(
        conn,
        "whatsapp_campaign_recipients",
        campaign_id=campaign,
        contact_id=contact,
        status="sending",
    )
    result.wa_conversation = _insert(
        conn,
        "conversations",
        workspace_id=ws,
        lead_id=result.wa_lead,
        platform="whatsapp",
        whatsapp_account_id=wa,
        status="handed_off",
        handoff_reason="asked_for_human",
        last_message_at=T0 + timedelta(minutes=5),
        created_at=T0,
        updated_at=T0,
    )
    _insert(
        conn,
        "messages",
        lead_id=result.wa_lead,
        conversation_id=result.wa_conversation,
        direction="inbound",
        content="Hello",
        message_type="text",
        status="received",
        provider_message_id=f"wamid.in.{slug}",
        created_at=T0 + timedelta(minutes=1),
    )
    _insert(
        conn,
        "messages",
        lead_id=result.wa_lead,
        conversation_id=result.wa_conversation,
        direction="outbound",
        content="Hi, how can I help?",
        message_type="ai_conversation",
        status="delivered",
        provider_message_id=f"wamid.out.{slug}",
        created_at=T0 + timedelta(minutes=2),
    )
    _insert(
        conn,
        "audit_logs",
        actor_user_id=user_id,
        action="whatsapp_account.updated",
        entity_type="whatsapp_account",
        entity_id=wa,
        message="AI settings changed",
        created_at=T0,
    )
    if not full:
        return result
    fb = _insert(
        conn,
        "facebook_pages",
        workspace_id=ws,
        page_id=f"page-{slug}",
        page_name="Test Page",
        created_at=T0,
        updated_at=T0,
    )
    _insert(
        conn,
        "facebook_tokens",
        facebook_page_id=fb,
        access_token=fernet.encrypt(f"fb-token-{slug}".encode()).decode(),
        status="active",
        created_at=T0,
        updated_at=T0,
    )
    ig = _insert(
        conn,
        "instagram_accounts",
        workspace_id=ws,
        ig_user_id=f"ig-{slug}",
        ig_username=f"shop_{slug}",
        created_at=T0,
        updated_at=T0,
    )
    # Two Instagram tokens: the newest active one wins, the expired one is superseded.
    _insert(
        conn,
        "meta_tokens",
        instagram_account_id=ig,
        access_token=fernet.encrypt(b"ig-old-token").decode(),
        status="expired",
        created_at=T0 - timedelta(days=90),
        updated_at=T0 + timedelta(days=1),
    )
    _insert(
        conn,
        "meta_tokens",
        instagram_account_id=ig,
        access_token=fernet.encrypt(f"ig-token-{slug}".encode()).decode(),
        status="active",
        created_at=T0,
        updated_at=T0,
    )
    result.fb, result.ig = fb, ig
    result.fb_lead = _insert(
        conn,
        "leads",
        workspace_id=ws,
        platform="facebook",
        facebook_page_id=fb,
        ig_user_id=f"psid-{slug}",
        created_at=T0,
    )
    result.ig_lead = _insert(
        conn,
        "leads",
        workspace_id=ws,
        platform="instagram",
        instagram_account_id=ig,
        ig_user_id=f"igsid-{slug}",
        ig_username="customer_one",
        created_at=T0,
    )
    ig_campaign = _insert(
        conn,
        "campaigns",
        workspace_id=ws,
        instagram_account_id=ig,
        name="Giveaway",
        target_scope="specific_media",
        target_media_id="media-1",
        target_media_label="Reel",
        match_type="contains",
        message_template="Here is your link {link}",
        status="active",
        delivery_mode="follow_prompt",
        follow_prompt_title="Follow us",
        created_at=T0,
        updated_at=T0,
    )
    for keyword in ("link", "price"):
        _insert(conn, "campaign_keywords", campaign_id=ig_campaign, normalized_keyword=keyword)
    fb_campaign = _insert(
        conn,
        "facebook_campaigns",
        workspace_id=ws,
        facebook_page_id=fb,
        name="Menu",
        target_scope="any_post",
        match_type="exact",
        message_template="Menu: {link}",
        status="paused",
        created_at=T0,
        updated_at=T0,
    )
    _insert(conn, "facebook_campaign_keywords", campaign_id=fb_campaign, normalized_keyword="menu")
    result.ig_conversation = _insert(
        conn,
        "conversations",
        workspace_id=ws,
        lead_id=result.ig_lead,
        platform="instagram",
        instagram_account_id=ig,
        campaign_id=ig_campaign,
        status="bot_active",
        created_at=T0,
        updated_at=T0,
    )
    _insert(
        conn,
        "messages",
        lead_id=result.ig_lead,
        conversation_id=result.ig_conversation,
        direction="inbound",
        content="price?",
        message_type="text",
        status="received",
        provider_message_id=f"mid.in.{slug}",
        created_at=T0 + timedelta(minutes=3),
    )
    # A campaign DM without a conversation: reported as skipped, not migrated.
    _insert(
        conn,
        "messages",
        lead_id=result.ig_lead,
        campaign_id=ig_campaign,
        direction="outbound",
        rendered_body="Here is your link",
        message_type="final_delivery",
        status="sent",
        created_at=T0,
    )
    return result


def seed_user(conn: Connection) -> UUID:
    return _insert(conn, "users", email=f"{uuid4().hex}@example.test", password_hash="x")
