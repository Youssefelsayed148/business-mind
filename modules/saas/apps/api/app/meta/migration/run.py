"""D7: copy Many's Meta data into Business Mind's native tables (docs/cutover/D7-DATA-MIGRATION.md).

Only the workspaces named in the tenant map are read; a row of workspace B can only land in the
tenant mapped to B. The whole target run is one transaction under an advisory lock: `apply`
commits it, a dry run rolls it back (so the dry run reports exactly what apply would write and
leaves nothing behind). Many is read in a read-only, repeatable-read transaction.

Order (parents before children): accounts (channel connection + Meta account), tokens, leads
(contacts + identities), WhatsApp contacts (consent), consent ledger, templates, QR codes,
WhatsApp campaigns and recipients, comment campaigns and keywords, conversations, messages, audit.

Tokens: D0 decision 2. Many's Fernet ciphertext is copied unchanged into `channel_credentials`;
Many's TOKEN_ENCRYPTION_KEY is added to META_TOKEN_ENCRYPTION_KEYS so they decrypt as they are.
A token value is never decrypted unless `verify_token_keys` asks for a count of decryptable rows,
and never printed or stored anywhere else.

Safety choices (documented in the runbook):
- An account whose Business Mind connection is already `native` is skipped (D7 runs before D6).
- A Many account with no Business Mind connection gets a new connection in mode `native`, status
  `paused` (nothing sends until the owner activates it), bound to the tenant's oldest bot.
- Running or scheduled WhatsApp campaigns arrive `paused` (reason `migration`); in-flight
  recipients (`sending`) arrive `failed` with `migrated_in_flight`, so nothing is sent twice.
- Rows that the delegated bridge already created in Business Mind (contact identities, Many
  conversations, inbound messages with the same provider id) are linked, never duplicated.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Table, select, text
from sqlalchemy.engine import Connection

from app.db.models import (
    AuditEvent,
    Bot,
    ChannelConnection,
    ChannelCredential,
    Contact,
    ContactIdentity,
    Conversation,
    Message,
    MetaChannelAccount,
    Tenant,
    User,
)
from app.meta.automations.models import CommentCampaign, CommentCampaignKeyword
from app.meta.credentials import decrypt_token
from app.meta.migration.core import ManySource, Sink, TableReport, stable_id
from app.meta.whatsapp.models import WhatsappConsent, WhatsappConsentEvent
from app.meta.whatsapp_campaigns.models import WhatsappCampaign, WhatsappCampaignRecipient
from app.meta.whatsapp_outreach.models import WhatsappQrCode, WhatsappTemplate

LOCK_KEY = 0x0D7_D47A_0001  # advisory lock: "D7 data migration"


def _t(model: Any) -> Table:
    table = model.__table__
    assert isinstance(table, Table)
    return table


@dataclass(frozen=True)
class PlatformSpec:
    platform: str  # meta_channel_accounts.platform
    channel: str  # channel_connections.channel / contact_identities.channel
    table: str
    external_col: str
    name_col: str
    parent_col: str | None
    token_table: str
    token_fk: str
    credential_kind: str
    lead_fk: str
    settings_cols: tuple[str, ...]


_AI = (
    "business_vertical",
    "ai_enabled",
    "ai_business_profile",
    "ai_tone_instructions",
    "ai_daily_message_cap",
    "ai_handoff_after_turns",
)
PLATFORMS = (
    PlatformSpec(
        "whatsapp",
        "whatsapp",
        "whatsapp_accounts",
        "phone_number_id",
        "display_phone_number",
        "whatsapp_business_account_id",
        "whatsapp_tokens",
        "whatsapp_account_id",
        "access_token",
        "whatsapp_account_id",
        _AI
        + (
            "display_phone_number",
            "quality_rating",
            "messaging_limit_tier",
            "outreach_paused",
            "outreach_paused_reason",
            "outreach_paused_at",
            "health_checked_at",
            "ctwa_counts_as_consent",
            "transactional_utility_attested",
            "opt_out_keywords",
            "opt_in_keywords",
            "opt_in_welcome_message",
            "outreach_daily_cap",
            "opt_in_link_salt",
        ),
    ),
    PlatformSpec(
        "facebook",
        "messenger",
        "facebook_pages",
        "page_id",
        "page_name",
        None,
        "facebook_tokens",
        "facebook_page_id",
        "page_token",
        "facebook_page_id",
        _AI + ("ai_cold_dm_enabled",),
    ),
    PlatformSpec(
        "instagram",
        "instagram",
        "instagram_accounts",
        "ig_user_id",
        "ig_username",
        None,
        "meta_tokens",
        "instagram_account_id",
        "access_token",
        "instagram_account_id",
        _AI + ("ai_cold_dm_enabled",),
    ),
)

_ACCOUNT_STATUS = {
    "connected": "connected",
    "expiring_soon": "connected",
    "active": "connected",
    "expired": "needs_reauth",
    "needs_reauth": "needs_reauth",
    "token_expired": "needs_reauth",
    "disconnected": "disconnected",
    "revoked": "disconnected",
    "deleted": "disconnected",
    "erasure_pending": "disconnected",
}
_TEMPLATE_STATUS = {
    "pending": "pending",
    "approved": "approved",
    "rejected": "rejected",
    "paused": "paused",
    "disabled": "disabled",
    "deleted": "missing",
    "draft": "unknown",
}
_RECIPIENT_STATUS = {
    "queued": "pending",
    "pending": "pending",
    "sent": "sent",
    "delivered": "delivered",
    "read": "read",
    "failed": "failed",
    "skipped_no_consent": "skipped_not_eligible",
    "skipped_opted_out": "skipped_not_eligible",
    "skipped_not_eligible": "skipped_not_eligible",
}
_CONVERSATION = {
    "bot_active": ("ai", "open"),
    "handed_off": ("human", "waiting_human"),
    "closed": ("ai", "resolved"),
}
_DELIVERY = {
    "sent": "sent",
    "delivered": "delivered",
    "read": "read",
    "failed": "failed",
    "queued": "pending",
    "pending": "pending",
    "sending": "pending",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _ts(value: Any, fallback: datetime) -> datetime:
    return value if isinstance(value, datetime) else fallback


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


@dataclass
class AccountRef:
    tenant_id: UUID
    connection_id: UUID
    account_id: UUID
    bot_id: UUID
    channel: str
    platform: str
    location_id: UUID | None


@dataclass
class ConversationRef:
    tenant_id: UUID
    conversation_id: UUID
    bot_id: UUID
    existed: bool


@dataclass
class MigrationResult:
    applied: bool
    source_head: str | None
    tables: list[TableReport]
    unmapped_workspaces: int
    credentials_checked: int | None = None
    credentials_decryptable: int | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def written(self) -> int:
        return sum(t.written for t in self.tables)

    @property
    def ok(self) -> bool:
        return all(t.checksum_ok for t in self.tables)

    def as_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "source_head": self.source_head,
            "unmapped_workspaces": self.unmapped_workspaces,
            "written": self.written,
            "checksums_ok": self.ok,
            "credentials_checked": self.credentials_checked,
            "credentials_decryptable": self.credentials_decryptable,
            "tables": [t.as_dict() for t in self.tables],
            "notes": self.notes,
        }


class MigrationRefused(Exception):
    """The run cannot start (bad tenant map, lock held, missing schema). Nothing was written."""


def load_tenant_map(raw: Any) -> dict[UUID, UUID]:
    """Many workspace -> Business Mind tenant, from the owner's JSON.

    Accepts `[{"workspace_id": ..., "tenant_id": ...}, ...]` (the format of
    `scripts/identity_migrate.py map-apply`) or `{"<workspace_id>": "<tenant_id>"}`. Must be 1:1.
    """
    pairs: list[tuple[Any, Any]]
    if isinstance(raw, dict):
        pairs = list(raw.items())
    elif isinstance(raw, list):
        pairs = []
        for item in raw:
            if not isinstance(item, dict):
                raise MigrationRefused("Tenant map entries must be objects.")
            pairs.append((item.get("workspace_id"), item.get("tenant_id")))
    else:
        raise MigrationRefused("Tenant map must be a JSON list or object.")
    result: dict[UUID, UUID] = {}
    for workspace, tenant in pairs:
        try:
            ws, tn = UUID(str(workspace)), UUID(str(tenant))
        except ValueError:
            raise MigrationRefused("Tenant map holds a value that is not a UUID.") from None
        if ws in result:
            raise MigrationRefused("Tenant map lists a workspace twice.")
        if tn in result.values():
            raise MigrationRefused("Tenant map lists a tenant twice.")
        result[ws] = tn
    if not result:
        raise MigrationRefused("Tenant map is empty.")
    return result


class Migrator:
    def __init__(
        self,
        source: Connection,
        target: Connection,
        tenant_map: Mapping[UUID, UUID],
        *,
        token_keys: object | None = None,
    ) -> None:
        self.src = ManySource(source)
        self.db = target
        self.tenant_map = dict(tenant_map)
        self.ws = list(self.tenant_map)
        self.token_keys = token_keys
        self.reports: list[TableReport] = []
        self.notes: list[str] = []
        self.users: dict[UUID, UUID] = {}
        self.bots: dict[UUID, UUID] = {}
        self.accounts: dict[UUID, AccountRef] = {}
        self.leads: dict[UUID, UUID] = {}  # lead -> contact
        self.consents: dict[
            UUID, tuple[UUID, UUID, str]
        ] = {}  # wa contact -> tenant, consent, wa_id
        self.templates: dict[UUID, dict[str, Any]] = {}
        self.wa_campaigns: dict[UUID, tuple[UUID, UUID]] = {}
        self.comment_campaigns: dict[UUID, tuple[UUID, UUID]] = {}
        self.conversations: dict[UUID, ConversationRef] = {}
        self.entities: dict[UUID, tuple[UUID, UUID]] = {}  # Many id -> tenant, target id
        self.credential_ids: list[UUID] = []

    # -- helpers ---------------------------------------------------------------------------
    def _report(self, label: str, source_table: str, target_table: str) -> TableReport:
        report = TableReport(label, source_table, target_table)
        self.reports.append(report)
        return report

    def _sink(
        self, report: TableReport, model: Any, cols: list[str], *, append_only: bool = False
    ) -> Sink:
        return Sink(self.db, _t(model), report, checksum_cols=cols, append_only=append_only)

    def _user(self, many_user: Any) -> UUID | None:
        return self.users.get(many_user) if isinstance(many_user, UUID) else None

    def _counts(self, report: TableReport, table: str, scope_sql: str) -> None:
        report.source_total = self.src.count(f"FROM {table}")
        report.source_in_scope = self.src.count(f"FROM {table} s {scope_sql}", {"ws": self.ws})

    # -- preparation -----------------------------------------------------------------------
    def prepare(self) -> None:
        if not self.db.execute(
            text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK_KEY}
        ).scalar():
            raise MigrationRefused("Another D7 migration run holds the lock.")
        for table in ("workspaces", "leads"):
            if not self.src.has(table):
                raise MigrationRefused(f"The source database has no {table} table (not Many?).")
        tenants = {
            hit.id: hit.many_workspace_id
            for hit in self.db.execute(
                select(Tenant.id, Tenant.many_workspace_id).where(
                    Tenant.id.in_(list(self.tenant_map.values()))
                )
            )
        }
        known_ws = {
            r[0]
            for r in self.src.conn.execute(
                text("SELECT id FROM workspaces WHERE id = ANY(:ws)"), {"ws": self.ws}
            )
        }
        for workspace, tenant in self.tenant_map.items():
            if workspace not in known_ws:
                raise MigrationRefused("Tenant map names a workspace that Many does not have.")
            if tenant not in tenants:
                raise MigrationRefused(
                    "Tenant map names a tenant that Business Mind does not have."
                )
            linked = tenants[tenant]
            if linked is not None and linked != workspace:
                raise MigrationRefused(
                    "Tenant map disagrees with tenants.many_workspace_id for a tenant."
                )
        for hit in self.db.execute(
            select(User.id, User.legacy_many_user_id).where(User.legacy_many_user_id.is_not(None))
        ):
            self.users[hit.legacy_many_user_id] = hit.id
        for bot in self.db.execute(
            select(Bot.tenant_id, Bot.id)
            .where(Bot.tenant_id.in_(list(self.tenant_map.values())))
            .order_by(Bot.tenant_id, Bot.created_at, Bot.id)
        ):
            self.bots.setdefault(bot.tenant_id, bot.id)

    def unmapped_workspaces(self) -> int:
        return self.src.count("FROM workspaces WHERE NOT (id = ANY(:ws))", {"ws": self.ws})

    # -- 1. accounts and 2. tokens ---------------------------------------------------------
    def accounts_step(self) -> None:
        conn_report = self._report(
            "accounts -> channel_connections", "*_accounts/pages", "channel_connections"
        )
        acct_report = self._report(
            "accounts -> meta_channel_accounts", "*_accounts/pages", "meta_channel_accounts"
        )
        conn_sink = self._sink(
            conn_report,
            ChannelConnection,
            [
                "id",
                "tenant_id",
                "bot_id",
                "channel",
                "display_name",
                "mode",
                "status",
                "ai_enabled",
            ],
        )
        acct_sink = self._sink(
            acct_report,
            MetaChannelAccount,
            [
                "id",
                "tenant_id",
                "connection_id",
                "platform",
                "external_id",
                "parent_external_id",
                "display_name",
                "status",
                "settings",
            ],
        )
        existing = list(
            self.db.execute(
                select(
                    ChannelConnection.id,
                    ChannelConnection.tenant_id,
                    ChannelConnection.channel,
                    ChannelConnection.many_channel_ref,
                    ChannelConnection.status,
                    ChannelConnection.mode,
                    ChannelConnection.bot_id,
                    ChannelConnection.location_id,
                )
            )
        )
        by_id = {hit.id: hit for hit in existing}
        by_ref = {
            (hit.tenant_id, hit.channel, hit.many_channel_ref): hit
            for hit in existing
            if hit.many_channel_ref and hit.status != "revoked"
        }
        accounts = list(
            self.db.execute(
                select(
                    MetaChannelAccount.id,
                    MetaChannelAccount.connection_id,
                    MetaChannelAccount.platform,
                    MetaChannelAccount.external_id,
                    MetaChannelAccount.status,
                )
            )
        )
        account_by_conn = {hit.connection_id: hit for hit in accounts}
        live_assets = {
            (hit.platform, hit.external_id): hit for hit in accounts if hit.status != "disconnected"
        }
        now = _now()
        for spec in PLATFORMS:
            if not self.src.has(spec.table):
                self.notes.append(f"source has no {spec.table}")
                continue
            for report in (conn_report, acct_report):
                report.source_total += self.src.count(f"FROM {spec.table}")
                report.source_in_scope += self.src.count(
                    f"FROM {spec.table} WHERE workspace_id = ANY(:ws)", {"ws": self.ws}
                )
            wanted = [
                "id",
                "workspace_id",
                spec.external_col,
                spec.name_col,
                "status",
                "saas_connection_id",
                "created_at",
                "updated_at",
                *spec.settings_cols,
            ]
            if spec.parent_col:
                wanted.append(spec.parent_col)
            wanted = list(dict.fromkeys(wanted))
            sql = (
                f"SELECT {self.src.select_list(spec.table, 'a', wanted)} FROM {spec.table} a "
                "WHERE a.workspace_id = ANY(:ws) ORDER BY a.id"
            )
            for batch in self.src.stream(sql, {"ws": self.ws}):
                pending: list[tuple[UUID, dict[str, Any], dict[str, Any] | None, AccountRef]] = []
                for row in batch:
                    tenant = self.tenant_map[row["workspace_id"]]
                    status = _ACCOUNT_STATUS.get(str(row["status"] or ""), "needs_reauth")
                    own_conn = stable_id("connection", row["id"])
                    connection = None
                    ref = row.get("saas_connection_id")
                    try:
                        ref_id = UUID(str(ref)) if ref else None
                    except ValueError:
                        ref_id = None
                    if ref_id is not None and ref_id in by_id:
                        connection = by_id[ref_id]
                        if connection.tenant_id != tenant:
                            conn_report.skipped["connection_in_other_tenant"] += 1
                            continue
                        if connection.channel != spec.channel:
                            conn_report.skipped["connection_channel_mismatch"] += 1
                            continue
                    if connection is None:
                        connection = by_ref.get((tenant, spec.channel, str(row["id"])))
                    if connection is None and own_conn in by_id:
                        connection = by_id[own_conn]
                    created = connection is None or connection.id == own_conn
                    if connection is not None and connection.id != own_conn:
                        if connection.mode == "native":
                            conn_report.skipped["connection_already_native"] += 1
                            continue
                    elif connection is not None and connection.status not in ("paused", "revoked"):
                        conn_report.skipped["connection_live"] += 1
                        continue
                    connection_id = connection.id if connection is not None else own_conn
                    bot_id = connection.bot_id if connection is not None else self.bots.get(tenant)
                    if bot_id is None:
                        conn_report.skipped["tenant_has_no_bot"] += 1
                        continue
                    account_id = stable_id("meta_account", row["id"])
                    external = str(row[spec.external_col] or "")
                    if not external:
                        acct_report.skipped["no_external_id"] += 1
                        continue
                    on_conn = account_by_conn.get(connection_id)
                    link_account = False
                    if on_conn is not None and on_conn.id != account_id:
                        if on_conn.platform == spec.platform and on_conn.external_id == external:
                            account_id, link_account = on_conn.id, True
                        else:
                            acct_report.skipped["connection_has_other_account"] += 1
                            continue
                    claimed = live_assets.get((spec.platform, external))
                    if (
                        not link_account
                        and status != "disconnected"
                        and claimed is not None
                        and claimed.id != account_id
                    ):
                        acct_report.skipped["asset_claimed_elsewhere"] += 1
                        continue
                    display = str(row[spec.name_col] or external)[:200]
                    settings: dict[str, Any] = {
                        c: _json_safe(row[c]) for c in spec.settings_cols if row.get(c) is not None
                    }
                    settings["many_account_id"] = str(row["id"])
                    conn_row: dict[str, Any] | None = None
                    if created:
                        conn_row = {
                            "id": own_conn,
                            "tenant_id": tenant,
                            "bot_id": bot_id,
                            "channel": spec.channel,
                            "display_name": display,
                            "mode": "native",
                            "status": "revoked" if status == "disconnected" else "paused",
                            "ai_enabled": bool(row.get("ai_enabled")),
                            "health_status": "unknown",
                            "secret_key_version": 1,
                            "created_at": _ts(row["created_at"], now),
                            "updated_at": _ts(row["updated_at"], now),
                        }
                    else:
                        conn_report.linked_existing += 1
                    acct_row = None
                    if link_account:
                        acct_report.linked_existing += 1
                    else:
                        acct_row = {
                            "id": account_id,
                            "tenant_id": tenant,
                            "connection_id": connection_id,
                            "platform": spec.platform,
                            "external_id": external,
                            "parent_external_id": (
                                str(row[spec.parent_col])
                                if spec.parent_col and row[spec.parent_col]
                                else None
                            ),
                            "display_name": display,
                            "status": status,
                            "settings": settings,
                            "created_at": _ts(row["created_at"], now),
                            "updated_at": _ts(row["updated_at"], now),
                        }
                    location = connection.location_id if connection is not None else None
                    pending.append(
                        (
                            row["id"],
                            conn_row or {},
                            acct_row,
                            AccountRef(
                                tenant,
                                connection_id,
                                account_id,
                                bot_id,
                                spec.channel,
                                spec.platform,
                                location,
                            ),
                        )
                    )
                for _, conn_row, _, _ in pending:
                    if conn_row:
                        conn_sink.add(conn_row)
                ok_conns = conn_sink.flush()
                for _, conn_row, acct_row, _ in pending:
                    if conn_row and conn_row["id"] not in ok_conns:
                        acct_report.skipped["connection_not_written"] += 1
                        continue
                    if acct_row is not None:
                        acct_sink.add(acct_row)
                ok_accts = acct_sink.flush()
                for many_id, conn_row, acct_row, account in pending:
                    if conn_row and conn_row["id"] not in ok_conns:
                        continue
                    if acct_row is not None and acct_row["id"] not in ok_accts:
                        continue
                    self.accounts[many_id] = account
                    self.entities[many_id] = (account.tenant_id, account.account_id)
        conn_sink.verify()
        acct_sink.verify()

    def tokens_step(self) -> None:
        report = self._report("tokens -> channel_credentials", "*_tokens", "channel_credentials")
        sink = self._sink(
            report,
            ChannelCredential,
            ["id", "tenant_id", "connection_id", "kind", "ciphertext", "key_version", "expires_at"],
        )
        existing = {
            (hit.connection_id, hit.kind): hit.id
            for hit in self.db.execute(
                select(
                    ChannelCredential.id, ChannelCredential.connection_id, ChannelCredential.kind
                )
            )
        }
        now = _now()
        for spec in PLATFORMS:
            if not self.src.has(spec.token_table) or not self.src.has(spec.table):
                continue
            scope = (
                f"WHERE s.{spec.token_fk} IN "
                f"(SELECT id FROM {spec.table} WHERE workspace_id = ANY(:ws))"
            )
            report.source_total += self.src.count(f"FROM {spec.token_table}")
            report.source_in_scope += self.src.count(
                f"FROM {spec.token_table} s {scope}", {"ws": self.ws}
            )
            cols = self.src.select_list(
                spec.token_table,
                "s",
                [
                    "id",
                    spec.token_fk,
                    "access_token",
                    "status",
                    "expires_at",
                    "created_at",
                    "updated_at",
                ],
            )
            sql = (
                f"SELECT {cols} FROM {spec.token_table} s {scope} ORDER BY s.{spec.token_fk}, "
                "(s.status IN ('active', 'expiring_soon')) DESC, s.updated_at DESC NULLS LAST, "
                "s.created_at DESC NULLS LAST, s.id"
            )
            seen: set[UUID] = set()
            for batch in self.src.stream(sql, {"ws": self.ws}):
                for row in batch:
                    owner = row[spec.token_fk]
                    if owner in seen:
                        report.skipped["superseded_token"] += 1
                        continue
                    seen.add(owner)
                    account = self.accounts.get(owner)
                    if account is None:
                        report.skipped["account_not_migrated"] += 1
                        continue
                    if not row["access_token"]:
                        report.skipped["empty_token"] += 1
                        continue
                    own = stable_id("credential", row["id"])
                    other = existing.get((account.connection_id, spec.credential_kind))
                    if other is not None and other != own:
                        report.skipped["existing_credential_kept"] += 1
                        continue
                    sink.add(
                        {
                            "id": own,
                            "tenant_id": account.tenant_id,
                            "connection_id": account.connection_id,
                            "kind": spec.credential_kind,
                            # Copied as ciphertext (D0 decision 2); never decrypted here.
                            "ciphertext": str(row["access_token"]),
                            "key_version": 1,
                            "expires_at": row["expires_at"],
                            "scopes": [],
                            "created_at": _ts(row["created_at"], now),
                            "updated_at": _ts(row["updated_at"], now),
                        }
                    )
                sink.flush()
        sink.verify()
        self.credential_ids = list(sink.ids)

    def check_tokens(self) -> tuple[int, int]:
        """How many migrated credentials decrypt with the configured key list (no value kept)."""
        checked = decryptable = 0
        for start in range(0, len(self.credential_ids), 500):
            chunk = self.credential_ids[start : start + 500]
            for (ciphertext,) in self.db.execute(
                select(ChannelCredential.ciphertext).where(ChannelCredential.id.in_(chunk))
            ):
                checked += 1
                try:
                    decrypt_token(ciphertext, self.token_keys)
                except ValueError:
                    continue
                decryptable += 1
        return checked, decryptable

    # -- 3. leads ----------------------------------------------------------------------------
    def leads_step(self) -> None:
        contact_report = self._report("leads -> contacts", "leads", "contacts")
        ident_report = self._report("leads -> contact_identities", "leads", "contact_identities")
        contacts = self._sink(
            contact_report,
            Contact,
            ["id", "tenant_id", "display_name", "phone", "source_channel", "custom_fields"],
        )
        identities = self._sink(
            ident_report,
            ContactIdentity,
            ["id", "tenant_id", "contact_id", "channel", "external_id", "connection_id"],
        )
        scope = "WHERE s.workspace_id = ANY(:ws)"
        self._counts(contact_report, "leads", scope)
        self._counts(ident_report, "leads", scope)
        existing: dict[tuple[UUID, str], tuple[UUID, UUID]] = {}
        conn_ids = list({a.connection_id for a in self.accounts.values()})
        for start in range(0, len(conn_ids), 500):
            for hit in self.db.execute(
                select(
                    ContactIdentity.id,
                    ContactIdentity.connection_id,
                    ContactIdentity.external_id,
                    ContactIdentity.contact_id,
                ).where(ContactIdentity.connection_id.in_(conn_ids[start : start + 500]))
            ):
                existing[(hit.connection_id, hit.external_id)] = (hit.id, hit.contact_id)
        cols = self.src.select_list(
            "leads",
            "s",
            [
                "id",
                "workspace_id",
                "platform",
                "instagram_account_id",
                "whatsapp_account_id",
                "facebook_page_id",
                "ig_user_id",
                "ig_username",
                "status",
                "last_seen_at",
                "created_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM leads s {scope} ORDER BY s.id", {"ws": self.ws}
        ):
            planned: list[tuple[UUID, dict[str, Any], dict[str, Any]]] = []
            for row in batch:
                many_account = (
                    row["instagram_account_id"]
                    or row["whatsapp_account_id"]
                    or row["facebook_page_id"]
                )
                account = self.accounts.get(many_account) if many_account else None
                if account is None:
                    contact_report.skipped["account_not_migrated"] += 1
                    ident_report.skipped["account_not_migrated"] += 1
                    continue
                if self.tenant_map[row["workspace_id"]] != account.tenant_id:
                    contact_report.skipped["workspace_account_mismatch"] += 1
                    ident_report.skipped["workspace_account_mismatch"] += 1
                    continue
                external = str(row["ig_user_id"] or "")
                if not external:
                    contact_report.skipped["no_external_id"] += 1
                    ident_report.skipped["no_external_id"] += 1
                    continue
                own_ident = stable_id("identity", row["id"])
                found = existing.get((account.connection_id, external))
                if found is not None and found[0] != own_ident:
                    contact_report.linked_existing += 1
                    ident_report.linked_existing += 1
                    self.leads[row["id"]] = found[1]
                    self.entities[row["id"]] = (account.tenant_id, found[1])
                    continue
                contact_id = stable_id("contact", row["id"])
                handle = str(row["ig_username"]) if row["ig_username"] else None
                phone = external if account.channel == "whatsapp" else None
                created = _ts(row["created_at"], now)
                planned.append(
                    (
                        row["id"],
                        {
                            "id": contact_id,
                            "tenant_id": account.tenant_id,
                            "display_name": (handle or phone or "Channel visitor")[:120],
                            "phone": phone,
                            "stage": "new",
                            "tags": [],
                            "custom_fields": {"channel_handle": handle} if handle else {},
                            "consent": {},
                            "location_id": account.location_id,
                            "source_channel": account.channel,
                            "created_at": created,
                            "updated_at": _ts(row["last_seen_at"], created),
                        },
                        {
                            "id": own_ident,
                            "tenant_id": account.tenant_id,
                            "contact_id": contact_id,
                            "channel": account.channel,
                            "external_id": external,
                            "connection_id": account.connection_id,
                            "created_at": created,
                        },
                    )
                )
            for _, contact_row, _ in planned:
                contacts.add(contact_row)
            ok = contacts.flush()
            for _, contact_row, ident_row in planned:
                if contact_row["id"] in ok:
                    identities.add(ident_row)
                else:
                    ident_report.skipped["contact_not_written"] += 1
            ok_ident = identities.flush()
            for lead_id, contact_row, ident_row in planned:
                if ident_row["id"] in ok_ident:
                    self.leads[lead_id] = contact_row["id"]
                    self.entities[lead_id] = (contact_row["tenant_id"], contact_row["id"])
        contacts.verify()
        identities.verify()

    # -- 4./5. WhatsApp consent and its ledger -----------------------------------------------
    def consent_step(self) -> None:
        if not self.src.has("whatsapp_contacts"):
            self.notes.append("source has no whatsapp_contacts")
            return
        report = self._report(
            "whatsapp_contacts -> whatsapp_consent", "whatsapp_contacts", "whatsapp_consent"
        )
        sink = self._sink(
            report,
            WhatsappConsent,
            [
                "id",
                "tenant_id",
                "connection_id",
                "wa_id",
                "display_name",
                "marketing_consent",
                "consent_source",
                "consent_at",
                "opted_out_at",
                "last_inbound_at",
                "free_entry_expires_at",
            ],
        )
        scope = "WHERE s.workspace_id = ANY(:ws)"
        self._counts(report, "whatsapp_contacts", scope)
        existing = {
            (hit.connection_id, hit.wa_id): hit.id
            for hit in self.db.execute(
                select(WhatsappConsent.id, WhatsappConsent.connection_id, WhatsappConsent.wa_id)
            )
        }
        cols = self.src.select_list(
            "whatsapp_contacts",
            "s",
            [
                "id",
                "workspace_id",
                "whatsapp_account_id",
                "wa_id",
                "display_name",
                "marketing_consent",
                "consent_source",
                "consent_at",
                "opted_out_at",
                "last_inbound_at",
                "free_entry_point_expires_at",
                "created_at",
                "updated_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM whatsapp_contacts s {scope} ORDER BY s.id", {"ws": self.ws}
        ):
            planned: list[tuple[UUID, UUID, str]] = []
            for row in batch:
                account = self.accounts.get(row["whatsapp_account_id"])
                if account is None or account.tenant_id != self.tenant_map[row["workspace_id"]]:
                    report.skipped["account_not_migrated"] += 1
                    continue
                own = stable_id("wa_consent", row["id"])
                wa_id = str(row["wa_id"])
                other = existing.get((account.connection_id, wa_id))
                if other is not None and other != own:
                    report.linked_existing += 1
                    self.consents[row["id"]] = (account.tenant_id, other, wa_id)
                    continue
                sink.add(
                    {
                        "id": own,
                        "tenant_id": account.tenant_id,
                        "connection_id": account.connection_id,
                        "wa_id": wa_id,
                        "display_name": row["display_name"],
                        "marketing_consent": row["marketing_consent"] or "unknown",
                        "consent_source": row["consent_source"],
                        "consent_at": row["consent_at"],
                        "opted_out_at": row["opted_out_at"],
                        "last_inbound_at": row["last_inbound_at"],
                        "free_entry_expires_at": row["free_entry_point_expires_at"],
                        "created_at": _ts(row["created_at"], now),
                        "updated_at": _ts(row["updated_at"], now),
                    }
                )
                planned.append((row["id"], own, wa_id))
                self.entities[row["id"]] = (account.tenant_id, own)
            ok = sink.flush()
            for many_id, own, wa_id in planned:
                if own in ok:
                    self.consents[many_id] = (self.entities[many_id][0], own, wa_id)
        sink.verify()
        self._consent_events()

    def _consent_events(self) -> None:
        if not self.src.has("whatsapp_consent_events"):
            return
        report = self._report(
            "whatsapp_consent_events -> whatsapp_consent_events (ledger)",
            "whatsapp_consent_events",
            "whatsapp_consent_events",
        )
        sink = self._sink(
            report,
            WhatsappConsentEvent,
            [
                "id",
                "tenant_id",
                "consent_id",
                "event_type",
                "source",
                "evidence",
                "actor_user_id",
                "created_at",
            ],
            append_only=True,
        )
        scope = "WHERE s.workspace_id = ANY(:ws)"
        self._counts(report, "whatsapp_consent_events", scope)
        cols = self.src.select_list(
            "whatsapp_consent_events",
            "s",
            [
                "id",
                "contact_id",
                "workspace_id",
                "event_type",
                "source",
                "evidence",
                "actor_user_id",
                "created_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM whatsapp_consent_events s {scope} ORDER BY s.created_at, s.id",
            {"ws": self.ws},
        ):
            for row in batch:
                consent = self.consents.get(row["contact_id"])
                if consent is None or consent[0] != self.tenant_map[row["workspace_id"]]:
                    report.skipped["contact_not_migrated"] += 1
                    continue
                sink.add(
                    {
                        "id": stable_id("wa_consent_event", row["id"]),
                        "tenant_id": consent[0],
                        "consent_id": consent[1],
                        "event_type": row["event_type"],
                        "source": row["source"],
                        "evidence": row["evidence"] or {},
                        "actor_user_id": self._user(row["actor_user_id"]),
                        "created_at": _ts(row["created_at"], now),
                    }
                )
            sink.flush()
        sink.verify()

    # -- 6./7. templates and QR codes ----------------------------------------------------------
    def templates_step(self) -> None:
        if not self.src.has("whatsapp_templates"):
            return
        report = self._report(
            "whatsapp_templates -> whatsapp_templates", "whatsapp_templates", "whatsapp_templates"
        )
        sink = self._sink(
            report,
            WhatsappTemplate,
            [
                "id",
                "tenant_id",
                "connection_id",
                "meta_template_id",
                "name",
                "language",
                "category",
                "status",
                "rejection_reason",
                "components",
                "quality_score",
                "last_synced_at",
            ],
        )
        scope = "WHERE s.workspace_id = ANY(:ws)"
        self._counts(report, "whatsapp_templates", scope)
        existing = {
            (hit.connection_id, hit.name, hit.language): hit.id
            for hit in self.db.execute(
                select(
                    WhatsappTemplate.id,
                    WhatsappTemplate.connection_id,
                    WhatsappTemplate.name,
                    WhatsappTemplate.language,
                )
            )
        }
        cols = self.src.select_list(
            "whatsapp_templates",
            "s",
            [
                "id",
                "workspace_id",
                "whatsapp_account_id",
                "meta_template_id",
                "name",
                "language",
                "category",
                "status",
                "rejection_reason",
                "components",
                "quality_score",
                "last_synced_at",
                "created_at",
                "updated_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM whatsapp_templates s {scope} ORDER BY s.id", {"ws": self.ws}
        ):
            for row in batch:
                self.templates[row["id"]] = row
                account = self.accounts.get(row["whatsapp_account_id"])
                if account is None or account.tenant_id != self.tenant_map[row["workspace_id"]]:
                    report.skipped["account_not_migrated"] += 1
                    continue
                own = stable_id("wa_template", row["id"])
                other = existing.get((account.connection_id, row["name"], row["language"]))
                if other is not None and other != own:
                    report.linked_existing += 1
                    self.entities[row["id"]] = (account.tenant_id, other)
                    continue
                self.entities[row["id"]] = (account.tenant_id, own)
                sink.add(
                    {
                        "id": own,
                        "tenant_id": account.tenant_id,
                        "connection_id": account.connection_id,
                        "meta_template_id": row["meta_template_id"],
                        "name": row["name"],
                        "language": row["language"],
                        "category": row["category"],
                        "status": row["status"],
                        "rejection_reason": row["rejection_reason"],
                        "components": row["components"] or [],
                        "quality_score": row["quality_score"],
                        "last_synced_at": row["last_synced_at"],
                        "created_at": _ts(row["created_at"], now),
                        "updated_at": _ts(row["updated_at"], now),
                    }
                )
            sink.flush()
        sink.verify()

    def qr_step(self) -> None:
        if not self.src.has("whatsapp_qr_codes"):
            self.notes.append("source has no whatsapp_qr_codes (older Many head)")
            return
        report = self._report(
            "whatsapp_qr_codes -> whatsapp_qr_codes", "whatsapp_qr_codes", "whatsapp_qr_codes"
        )
        sink = self._sink(
            report,
            WhatsappQrCode,
            [
                "id",
                "tenant_id",
                "connection_id",
                "code",
                "label",
                "tag",
                "prefilled_message",
                "deep_link_url",
                "created_by",
                "deleted_at",
            ],
        )
        scope = "WHERE s.workspace_id = ANY(:ws)"
        self._counts(report, "whatsapp_qr_codes", scope)
        existing = {
            (hit.connection_id, hit.code): hit.id
            for hit in self.db.execute(
                select(WhatsappQrCode.id, WhatsappQrCode.connection_id, WhatsappQrCode.code)
            )
        }
        cols = self.src.select_list(
            "whatsapp_qr_codes",
            "s",
            [
                "id",
                "workspace_id",
                "whatsapp_account_id",
                "code",
                "label",
                "tag",
                "prefilled_message",
                "deep_link_url",
                "created_by",
                "created_at",
                "deleted_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM whatsapp_qr_codes s {scope} ORDER BY s.id", {"ws": self.ws}
        ):
            for row in batch:
                account = self.accounts.get(row["whatsapp_account_id"])
                if account is None or account.tenant_id != self.tenant_map[row["workspace_id"]]:
                    report.skipped["account_not_migrated"] += 1
                    continue
                if not (1 <= len(row["label"] or "") <= 100):
                    report.skipped["invalid_label"] += 1
                    continue
                own = stable_id("wa_qr", row["id"])
                other = existing.get((account.connection_id, row["code"]))
                if other is not None and other != own:
                    report.linked_existing += 1
                    continue
                self.entities[row["id"]] = (account.tenant_id, own)
                sink.add(
                    {
                        "id": own,
                        "tenant_id": account.tenant_id,
                        "connection_id": account.connection_id,
                        "code": row["code"],
                        "label": row["label"],
                        "tag": row["tag"],
                        "prefilled_message": row["prefilled_message"],
                        "deep_link_url": row["deep_link_url"],
                        "created_by": self._user(row["created_by"]),
                        "created_at": _ts(row["created_at"], now),
                        "deleted_at": row["deleted_at"],
                    }
                )
            sink.flush()
        sink.verify()

    # -- 8./9. WhatsApp campaigns -------------------------------------------------------------
    def wa_campaigns_step(self) -> None:
        if not self.src.has("whatsapp_campaigns"):
            return
        report = self._report(
            "whatsapp_campaigns -> whatsapp_campaigns", "whatsapp_campaigns", "whatsapp_campaigns"
        )
        sink = self._sink(
            report,
            WhatsappCampaign,
            [
                "id",
                "tenant_id",
                "account_id",
                "name",
                "status",
                "paused_reason",
                "template_name",
                "template_language",
                "template_category",
                "template_status",
                "template_components",
                "variable_mapping",
                "throttle_per_minute",
                "scheduled_at",
                "completed_at",
                "total_recipients",
                "sent_count",
                "delivered_count",
                "read_count",
                "failed_count",
                "skipped_count",
                "created_by",
            ],
        )
        scope = "WHERE s.workspace_id = ANY(:ws)"
        self._counts(report, "whatsapp_campaigns", scope)
        counters = (
            "total_recipients",
            "sent_count",
            "delivered_count",
            "read_count",
            "failed_count",
            "skipped_count",
        )
        cols = self.src.select_list(
            "whatsapp_campaigns",
            "s",
            [
                "id",
                "workspace_id",
                "whatsapp_account_id",
                "template_id",
                "name",
                "status",
                "scheduled_at",
                "completed_at",
                "throttle_per_minute",
                "variable_mapping",
                *counters,
                "created_by",
                "created_at",
                "updated_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM whatsapp_campaigns s {scope} ORDER BY s.id", {"ws": self.ws}
        ):
            planned: list[tuple[UUID, UUID, UUID]] = []
            for row in batch:
                account = self.accounts.get(row["whatsapp_account_id"])
                if account is None or account.tenant_id != self.tenant_map[row["workspace_id"]]:
                    report.skipped["account_not_migrated"] += 1
                    continue
                template = self.templates.get(row["template_id"])
                if template is None:
                    report.skipped["template_missing"] += 1
                    continue
                status = str(row["status"])
                paused_reason = None
                if status in ("running", "scheduled"):
                    status, paused_reason = "paused", "migration"
                own = stable_id("wa_campaign", row["id"])
                sink.add(
                    {
                        "id": own,
                        "tenant_id": account.tenant_id,
                        "account_id": account.account_id,
                        "name": row["name"],
                        "status": status,
                        "paused_reason": paused_reason,
                        "template_name": template["name"],
                        "template_language": template["language"],
                        "template_category": template["category"],
                        "template_status": _TEMPLATE_STATUS.get(str(template["status"]), "unknown"),
                        "template_components": template["components"] or [],
                        "template_synced_at": template["last_synced_at"],
                        "variable_mapping": row["variable_mapping"] or {},
                        "throttle_per_minute": min(
                            max(int(row["throttle_per_minute"] or 30), 1), 1000
                        ),
                        "scheduled_at": row["scheduled_at"],
                        "completed_at": row["completed_at"],
                        **{c: int(row[c] or 0) for c in counters},
                        "created_by": self._user(row["created_by"]),
                        "created_at": _ts(row["created_at"], now),
                        "updated_at": _ts(row["updated_at"], now),
                    }
                )
                planned.append((row["id"], account.tenant_id, own))
            ok = sink.flush()
            for many_id, tenant, own in planned:
                if own in ok:
                    self.wa_campaigns[many_id] = (tenant, own)
                    self.entities[many_id] = (tenant, own)
        sink.verify()
        self._recipients()

    def _recipients(self) -> None:
        if not self.src.has("whatsapp_campaign_recipients"):
            return
        report = self._report(
            "whatsapp_campaign_recipients -> whatsapp_campaign_recipients",
            "whatsapp_campaign_recipients",
            "whatsapp_campaign_recipients",
        )
        sink = self._sink(
            report,
            WhatsappCampaignRecipient,
            [
                "id",
                "tenant_id",
                "campaign_id",
                "consent_id",
                "wa_id",
                "status",
                "attempts",
                "provider_message_id",
                "error_code",
                "error_message",
                "sent_at",
            ],
        )
        scope = (
            "WHERE s.campaign_id IN "
            "(SELECT id FROM whatsapp_campaigns WHERE workspace_id = ANY(:ws))"
        )
        self._counts(report, "whatsapp_campaign_recipients", scope)
        cols = self.src.select_list(
            "whatsapp_campaign_recipients",
            "s",
            [
                "id",
                "campaign_id",
                "contact_id",
                "status",
                "provider_message_id",
                "error_code",
                "error_message",
                "sent_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols}, c.created_at AS c_created, c.updated_at AS c_updated "
            "FROM whatsapp_campaign_recipients s "
            "JOIN whatsapp_campaigns c ON c.id = s.campaign_id "
            f"{scope} ORDER BY s.id",
            {"ws": self.ws},
        ):
            for row in batch:
                campaign = self.wa_campaigns.get(row["campaign_id"])
                consent = self.consents.get(row["contact_id"])
                if campaign is None:
                    report.skipped["campaign_not_migrated"] += 1
                    continue
                if consent is None or consent[0] != campaign[0]:
                    report.skipped["contact_not_migrated"] += 1
                    continue
                raw = str(row["status"])
                status = _RECIPIENT_STATUS.get(raw, "failed")
                error_code = row["error_code"]
                if raw == "sending":
                    status, error_code = "failed", "migrated_in_flight"
                created = _ts(row["c_created"], now)
                sink.add(
                    {
                        "id": stable_id("wa_recipient", row["id"]),
                        "tenant_id": campaign[0],
                        "campaign_id": campaign[1],
                        "consent_id": consent[1],
                        "wa_id": consent[2],
                        "status": status,
                        "attempts": 1 if status in ("sent", "delivered", "read", "failed") else 0,
                        "provider_message_id": row["provider_message_id"],
                        "error_code": error_code,
                        "error_message": row["error_message"],
                        "sent_at": row["sent_at"],
                        "created_at": created,
                        "updated_at": _ts(row["sent_at"], _ts(row["c_updated"], created)),
                    }
                )
            sink.flush()
        sink.verify()

    # -- 10. comment-to-DM campaigns ------------------------------------------------------------
    def comment_campaigns_step(self) -> None:
        report = self._report(
            "campaigns + facebook_campaigns -> comment_campaigns", "campaigns", "comment_campaigns"
        )
        kw_report = self._report(
            "campaign keywords -> comment_campaign_keywords",
            "*campaign_keywords",
            "comment_campaign_keywords",
        )
        sink = self._sink(
            report,
            CommentCampaign,
            [
                "id",
                "tenant_id",
                "account_id",
                "platform",
                "name",
                "description",
                "status",
                "target_scope",
                "target_post_id",
                "target_post_label",
                "target_post_url",
                "match_type",
                "message_template",
                "link_url",
                "cooldown_hours",
                "delivery_mode",
                "comment_reply_enabled",
                "comment_reply_text",
                "follow_prompt_title",
                "follow_prompt_description",
                "follow_prompt_profile_url",
                "total_triggers",
                "successful_sends",
                "failed_sends",
            ],
        )
        kw_sink = self._sink(
            kw_report,
            CommentCampaignKeyword,
            ["id", "tenant_id", "campaign_id", "normalized_keyword"],
        )
        specs = (
            ("instagram", "campaigns", "instagram_account_id", "campaign_keywords"),
            ("facebook", "facebook_campaigns", "facebook_page_id", "facebook_campaign_keywords"),
        )
        now = _now()
        for platform, table, fk, kw_table in specs:
            if not self.src.has(table):
                continue
            scope = "WHERE s.workspace_id = ANY(:ws)"
            report.source_total += self.src.count(f"FROM {table}")
            report.source_in_scope += self.src.count(f"FROM {table} s {scope}", {"ws": self.ws})
            wanted = [
                "id",
                "workspace_id",
                fk,
                "name",
                "description",
                "status",
                "target_scope",
                "match_type",
                "message_template",
                "link_url",
                "cooldown_hours",
                "delivery_mode",
                "comment_reply_enabled",
                "comment_reply_text",
                "total_triggers",
                "successful_sends",
                "failed_sends",
                "created_at",
                "updated_at",
            ]
            if platform == "instagram":
                wanted += [
                    "media_id",
                    "target_media_id",
                    "target_media_label",
                    "target_media_url",
                    "follow_prompt_title",
                    "follow_prompt_description",
                    "follow_prompt_profile_url",
                ]
            else:
                wanted += ["post_id", "target_post_id", "target_post_label"]
            cols = self.src.select_list(table, "s", wanted)
            for batch in self.src.stream(
                f"SELECT {cols} FROM {table} s {scope} ORDER BY s.id", {"ws": self.ws}
            ):
                planned: list[tuple[UUID, UUID, UUID]] = []
                for row in batch:
                    account = self.accounts.get(row[fk])
                    if account is None or account.tenant_id != self.tenant_map[row["workspace_id"]]:
                        report.skipped["account_not_migrated"] += 1
                        continue
                    match_type = str(row["match_type"] or "contains")
                    if match_type not in ("contains", "exact", "starts_with"):
                        report.skipped["unknown_match_type"] += 1
                        continue
                    status = str(row["status"] or "draft")
                    if status not in ("draft", "active", "paused"):
                        status = "paused"
                    specific = str(row["target_scope"] or "").startswith("specific")
                    if platform == "instagram":
                        post_id = row["target_media_id"] or row["media_id"]
                        label, url = row["target_media_label"], row["target_media_url"]
                    else:
                        post_id = row["target_post_id"] or row["post_id"]
                        label, url = row["target_post_label"], None
                    delivery = str(row["delivery_mode"] or "instant")
                    own = stable_id(f"comment_campaign:{platform}", row["id"])
                    sink.add(
                        {
                            "id": own,
                            "tenant_id": account.tenant_id,
                            "account_id": account.account_id,
                            "platform": platform,
                            "name": row["name"] or "Automation",
                            "description": row["description"],
                            "status": status,
                            "target_scope": "specific_post" if specific else "any_post",
                            "target_post_id": post_id,
                            "target_post_label": label,
                            "target_post_url": url,
                            "match_type": match_type,
                            "message_template": row["message_template"] or "",
                            "link_url": row["link_url"],
                            "cooldown_hours": max(int(row["cooldown_hours"] or 0), 0),
                            "delivery_mode": delivery
                            if delivery in ("instant", "follow_prompt")
                            else "instant",
                            "comment_reply_enabled": bool(row["comment_reply_enabled"]),
                            "comment_reply_text": row["comment_reply_text"],
                            "follow_prompt_title": row.get("follow_prompt_title"),
                            "follow_prompt_description": row.get("follow_prompt_description"),
                            "follow_prompt_profile_url": row.get("follow_prompt_profile_url"),
                            "total_triggers": int(row["total_triggers"] or 0),
                            "successful_sends": int(row["successful_sends"] or 0),
                            "failed_sends": int(row["failed_sends"] or 0),
                            "created_by": None,
                            "created_at": _ts(row["created_at"], now),
                            "updated_at": _ts(row["updated_at"], now),
                        }
                    )
                    planned.append((row["id"], account.tenant_id, own))
                ok = sink.flush()
                for many_id, tenant, own in planned:
                    if own in ok:
                        self.comment_campaigns[many_id] = (tenant, own)
                        self.entities[many_id] = (tenant, own)
            if not self.src.has(kw_table):
                continue
            kw_scope = (
                f"WHERE s.campaign_id IN (SELECT id FROM {table} WHERE workspace_id = ANY(:ws))"
            )
            kw_report.source_total += self.src.count(f"FROM {kw_table}")
            kw_report.source_in_scope += self.src.count(
                f"FROM {kw_table} s {kw_scope}", {"ws": self.ws}
            )
            kw_cols = self.src.select_list(
                kw_table, "s", ["id", "campaign_id", "normalized_keyword", "created_at"]
            )
            for batch in self.src.stream(
                f"SELECT {kw_cols} FROM {kw_table} s {kw_scope} ORDER BY s.id", {"ws": self.ws}
            ):
                for row in batch:
                    campaign = self.comment_campaigns.get(row["campaign_id"])
                    if campaign is None:
                        kw_report.skipped["campaign_not_migrated"] += 1
                        continue
                    kw_sink.add(
                        {
                            "id": stable_id(f"comment_keyword:{platform}", row["id"]),
                            "tenant_id": campaign[0],
                            "campaign_id": campaign[1],
                            "normalized_keyword": row["normalized_keyword"],
                            "created_at": _ts(row["created_at"], now),
                        }
                    )
                kw_sink.flush()
        sink.verify()
        kw_sink.verify()

    # -- 11./12. conversations and messages ----------------------------------------------------
    def conversations_step(self) -> None:
        report = self._report("conversations -> conversations", "conversations", "conversations")
        sink = self._sink(
            report,
            Conversation,
            [
                "id",
                "tenant_id",
                "bot_id",
                "contact_id",
                "channel",
                "connection_id",
                "external_conversation_id",
                "external_contact_id",
                "mode",
                "status",
                "handoff_reason",
                "last_message_at",
                "source",
            ],
        )
        if not self.src.has("conversations"):
            return
        scope = "WHERE s.workspace_id = ANY(:ws)"
        self._counts(report, "conversations", scope)
        existing: dict[tuple[UUID, str], tuple[UUID, UUID]] = {}
        conn_ids = list({a.connection_id for a in self.accounts.values()})
        for start in range(0, len(conn_ids), 500):
            for hit in self.db.execute(
                select(
                    Conversation.id,
                    Conversation.connection_id,
                    Conversation.external_conversation_id,
                    Conversation.bot_id,
                ).where(Conversation.connection_id.in_(conn_ids[start : start + 500]))
            ):
                if hit.external_conversation_id:
                    existing[(hit.connection_id, hit.external_conversation_id)] = (
                        hit.id,
                        hit.bot_id,
                    )
        cols = self.src.select_list(
            "conversations",
            "s",
            [
                "id",
                "workspace_id",
                "lead_id",
                "campaign_id",
                "facebook_campaign_id",
                "instagram_account_id",
                "whatsapp_account_id",
                "facebook_page_id",
                "status",
                "handoff_reason",
                "last_message_at",
                "created_at",
                "updated_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols}, l.ig_user_id AS lead_external FROM conversations s "
            f"JOIN leads l ON l.id = s.lead_id {scope} ORDER BY s.id",
            {"ws": self.ws},
        ):
            planned: list[tuple[UUID, ConversationRef]] = []
            for row in batch:
                many_account = (
                    row["instagram_account_id"]
                    or row["whatsapp_account_id"]
                    or row["facebook_page_id"]
                )
                account = self.accounts.get(many_account) if many_account else None
                if account is None or account.tenant_id != self.tenant_map[row["workspace_id"]]:
                    report.skipped["account_not_migrated"] += 1
                    continue
                contact_id = self.leads.get(row["lead_id"])
                if contact_id is None:
                    report.skipped["lead_not_migrated"] += 1
                    continue
                own = stable_id("conversation", row["id"])
                external = str(row["id"])  # what the delegated bridge used (Many conversation id)
                found = existing.get((account.connection_id, external))
                if found is not None and found[0] != own:
                    report.linked_existing += 1
                    self.conversations[row["id"]] = ConversationRef(
                        account.tenant_id, found[0], found[1], True
                    )
                    self.entities[row["id"]] = (account.tenant_id, found[0])
                    continue
                mode, status = _CONVERSATION.get(str(row["status"]), ("ai", "open"))
                sink.add(
                    {
                        "id": own,
                        "tenant_id": account.tenant_id,
                        "bot_id": account.bot_id,
                        "contact_id": contact_id,
                        "channel": account.channel,
                        "connection_id": account.connection_id,
                        "external_conversation_id": external,
                        "external_contact_id": row["lead_external"],
                        "origin": {"type": "campaign"}
                        if row["campaign_id"] or row["facebook_campaign_id"]
                        else None,
                        "mode": mode,
                        "status": status,
                        "handoff_reason": row["handoff_reason"],
                        "last_message_at": row["last_message_at"],
                        "source": "channel",
                        "created_at": _ts(row["created_at"], now),
                        "updated_at": _ts(row["updated_at"], now),
                    }
                )
                planned.append(
                    (row["id"], ConversationRef(account.tenant_id, own, account.bot_id, False))
                )
            ok = sink.flush()
            for many_id, ref in planned:
                if ref.conversation_id in ok:
                    self.conversations[many_id] = ref
                    self.entities[many_id] = (ref.tenant_id, ref.conversation_id)
        sink.verify()

    def messages_step(self) -> None:
        report = self._report("messages -> messages", "messages", "messages")
        sink = self._sink(
            report,
            Message,
            [
                "id",
                "tenant_id",
                "bot_id",
                "conversation_id",
                "sender_type",
                "text",
                "channel_message_id",
                "delivery_status",
                "error_code",
                "created_at",
            ],
        )
        if not self.src.has("messages"):
            return
        scope = (
            "WHERE s.conversation_id IN "
            "(SELECT id FROM conversations WHERE workspace_id = ANY(:ws))"
        )
        report.source_total = self.src.count("FROM messages")
        report.source_in_scope = self.src.count(f"FROM messages s {scope}", {"ws": self.ws})
        report.skipped["no_conversation"] = self.src.count(
            "FROM messages s WHERE s.conversation_id IS NULL AND s.lead_id IN "
            "(SELECT id FROM leads WHERE workspace_id = ANY(:ws))",
            {"ws": self.ws},
        )
        # Messages the delegated bridge already stored in pre-existing conversations.
        seen: dict[UUID, tuple[set[str], datetime | None]] = {}
        loaded: set[UUID] = set()
        pre = [ref.conversation_id for ref in self.conversations.values() if ref.existed]
        for start in range(0, len(pre), 500):
            chunk = pre[start : start + 500]
            for conv_id in chunk:
                seen[conv_id] = (set(), None)
            for hit in self.db.execute(
                select(
                    Message.id,
                    Message.conversation_id,
                    Message.channel_message_id,
                    Message.created_at,
                ).where(Message.conversation_id.in_(chunk))
            ):
                loaded.add(hit.id)
                ids, first = seen[hit.conversation_id]
                if hit.channel_message_id:
                    ids.add(hit.channel_message_id)
                first = hit.created_at if first is None or hit.created_at < first else first
                seen[hit.conversation_id] = (ids, first)
        cols = self.src.select_list(
            "messages",
            "s",
            [
                "id",
                "conversation_id",
                "direction",
                "message_type",
                "content",
                "rendered_body",
                "status",
                "provider_message_id",
                "error_code",
                "created_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM messages s {scope} ORDER BY s.id", {"ws": self.ws}
        ):
            for row in batch:
                ref = self.conversations.get(row["conversation_id"])
                if ref is None:
                    report.skipped["conversation_not_migrated"] += 1
                    continue
                created = _ts(row["created_at"], now)
                provider = row["provider_message_id"]
                own = stable_id("message", row["id"])
                if ref.existed and own not in loaded:
                    ids, first = seen.get(ref.conversation_id, (set(), None))
                    if provider and provider in ids:
                        report.linked_existing += 1
                        continue
                    if not provider and first is not None and created >= first:
                        report.skipped["bridge_period_without_provider_id"] += 1
                        continue
                inbound = str(row["direction"]) == "inbound"
                kind = str(row["message_type"] or "")
                if inbound:
                    sender = "visitor"
                elif kind == "ai_conversation":
                    sender = "ai"
                elif kind == "text":
                    sender = "agent"
                else:
                    sender = "system"
                sink.add(
                    {
                        "id": own,
                        "tenant_id": ref.tenant_id,
                        "bot_id": ref.bot_id,
                        "conversation_id": ref.conversation_id,
                        "sender_type": sender,
                        "text": str(row["content"] or row["rendered_body"] or ""),
                        "channel_message_id": provider,
                        "delivery_status": None
                        if inbound
                        else _DELIVERY.get(str(row["status"]), "failed"),
                        "error_code": row["error_code"],
                        "needs_human": False,
                        "created_at": created,
                    }
                )
            sink.flush()
        sink.verify()

    # -- 13. audit ------------------------------------------------------------------------------
    def audit_step(self) -> None:
        if not self.src.has("audit_logs"):
            return
        report = self._report("audit_logs -> audit_events", "audit_logs", "audit_events")
        sink = self._sink(
            report,
            AuditEvent,
            [
                "id",
                "tenant_id",
                "actor_user_id",
                "action",
                "target_type",
                "target_id",
                "metadata_json",
                "created_at",
            ],
            append_only=True,
        )
        report.source_total = self.src.count("FROM audit_logs")
        cols = self.src.select_list(
            "audit_logs",
            "s",
            [
                "id",
                "actor_user_id",
                "action",
                "entity_type",
                "entity_id",
                "entity_name",
                "severity",
                "message",
                "metadata",
                "created_at",
            ],
        )
        now = _now()
        for batch in self.src.stream(
            f"SELECT {cols} FROM audit_logs s ORDER BY s.created_at, s.id"
        ):
            for row in batch:
                entity = self.entities.get(row["entity_id"]) if row["entity_id"] else None
                if entity is None:
                    meta = row["metadata"] if isinstance(row["metadata"], dict) else {}
                    try:
                        ws = UUID(str(meta.get("workspace_id")))
                    except ValueError:
                        ws = None
                    tenant = self.tenant_map.get(ws) if ws else None
                    if tenant is None:
                        report.skipped["not_in_a_mapped_workspace"] += 1
                        continue
                    target_id = str(row["entity_id"]) if row["entity_id"] else None
                else:
                    tenant, target_id = entity[0], str(entity[1])
                report.source_in_scope += 1
                sink.add(
                    {
                        "id": stable_id("audit", row["id"]),
                        "tenant_id": tenant,
                        "actor_user_id": self._user(row["actor_user_id"]),
                        "action": f"many.{row['action']}",
                        "target_type": row["entity_type"],
                        "target_id": target_id,
                        "metadata_json": {
                            "source": "many",
                            "many_entity_id": str(row["entity_id"]) if row["entity_id"] else None,
                            "entity_name": row["entity_name"],
                            "severity": row["severity"],
                            "message": row["message"],
                            "metadata": row["metadata"],
                        },
                        "created_at": _ts(row["created_at"], now),
                    }
                )
            sink.flush()
        sink.verify()

    # -- run -------------------------------------------------------------------------------------
    def run(self) -> list[TableReport]:
        self.prepare()
        steps: list[Callable[[], None]] = [
            self.accounts_step,
            self.tokens_step,
            self.leads_step,
            self.consent_step,
            self.templates_step,
            self.qr_step,
            self.wa_campaigns_step,
            self.comment_campaigns_step,
            self.conversations_step,
            self.messages_step,
            self.audit_step,
        ]
        for step in steps:
            step()
        return self.reports


def migrate(
    source: Connection,
    target: Connection,
    tenant_map: Mapping[UUID, UUID],
    *,
    apply: bool,
    verify_token_keys: bool = False,
    token_keys: object | None = None,
) -> MigrationResult:
    """Run the whole migration in one target transaction; commit only when `apply`."""
    source.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    migrator = Migrator(source, target, tenant_map, token_keys=token_keys)
    result = MigrationResult(
        applied=False, source_head=migrator.src.head(), tables=[], unmapped_workspaces=0
    )
    with target.begin() as transaction:
        result.tables = migrator.run()
        result.unmapped_workspaces = migrator.unmapped_workspaces()
        result.notes = migrator.notes
        if verify_token_keys:
            result.credentials_checked, result.credentials_decryptable = migrator.check_tokens()
        if apply:
            transaction.commit()
            result.applied = True
        else:
            transaction.rollback()
    return result
