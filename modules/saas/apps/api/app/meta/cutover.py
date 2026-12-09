"""D6 cutover: move one channel connection between `delegated` (Many) and `native` (Business Mind).

A connection is either delegated or native, never both (docs/PHASE-D-PLAN.md section 6). The
switch is per connection, so channels move one by one (WhatsApp, Facebook, Instagram last) and
roll back by switching the mode back. Nothing here calls Meta or Many: the operator changes the
Meta app settings (webhook URL, OAuth redirect) and turns Many's delegation off by hand, following
`docs/cutover/RUNBOOK-NATIVE-META.md`.

The pre-switch checklist is read-only. A switch only happens when every check passes; each switch
and rollback writes an audit event. Tokens are decrypted to prove they are readable and never
returned, printed or logged.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.audit import record_audit
from app.core.config import Settings
from app.db.models import ChannelConnection, ChannelCredential, MetaChannelAccount
from app.meta.credentials import decrypt_token
from app.meta.delivery import get_sender

Mode = Literal["delegated", "native"]

# channel_connections.channel -> meta_channel_accounts.platform
CHANNEL_PLATFORM = {"whatsapp": "whatsapp", "messenger": "facebook", "instagram": "instagram"}
# The credential kind each platform's native sender reads.
PLATFORM_CREDENTIAL = {
    "whatsapp": "access_token",
    "facebook": "page_token",
    "instagram": "access_token",
}
# Recommended order of the move (Instagram last).
CUTOVER_ORDER = ("whatsapp", "messenger", "instagram")


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class Checklist:
    connection_id: UUID
    tenant_id: UUID | None
    channel: str | None
    mode: str | None
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(check.ok for check in self.checks)

    def add(self, name: str, ok: bool, detail: str) -> bool:
        self.checks.append(Check(name, ok, detail))
        return ok


class CutoverRefused(Exception):
    """The switch was refused; `checklist` says why. Nothing was changed."""

    def __init__(self, message: str, checklist: Checklist | None = None) -> None:
        super().__init__(message)
        self.checklist = checklist


def _connection(db: OrmSession, connection_id: UUID, *, lock: bool = False) -> ChannelConnection:
    statement = select(ChannelConnection).where(ChannelConnection.id == connection_id)
    if lock:
        statement = statement.with_for_update()
    row = db.scalar(statement)
    if row is None:
        raise CutoverRefused("Connection not found.")
    return row


def native_checklist(
    db: OrmSession,
    settings: Settings,
    connection_id: UUID,
    *,
    backup_confirmed: bool,
    now: datetime | None = None,
) -> Checklist:
    """Read-only pre-switch checklist for delegated -> native."""
    from app.meta.registry import load_meta_engine

    load_meta_engine()  # registers the native senders; no network, no database
    now = now or datetime.now(UTC)
    row = db.scalar(select(ChannelConnection).where(ChannelConnection.id == connection_id))
    if row is None:
        checklist = Checklist(connection_id, None, None, None)
        checklist.add("connection", False, "No connection with this id.")
        return checklist
    checklist = Checklist(connection_id, row.tenant_id, row.channel, row.mode)
    checklist.add(
        "flag",
        settings.meta_native_enabled,
        "META_NATIVE_ENABLED is on."
        if settings.meta_native_enabled
        else "META_NATIVE_ENABLED is off.",
    )
    checklist.add(
        "backup",
        backup_confirmed,
        "Operator confirmed a fresh database backup."
        if backup_confirmed
        else "Take and verify a backup first, then pass the backup confirmation.",
    )
    checklist.add("mode", row.mode == "delegated", f"Current mode is {row.mode}.")
    checklist.add("status", row.status == "active", f"Connection status is {row.status}.")
    checklist.add(
        "health",
        row.health_status != "unhealthy",
        f"Health is {row.health_status}.",
    )
    platform = CHANNEL_PLATFORM.get(row.channel)
    checklist.add(
        "sender",
        get_sender(row.channel) is not None,
        f"Native sender for {row.channel} is "
        + ("registered." if get_sender(row.channel) is not None else "missing."),
    )
    account = db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == row.tenant_id,
            MetaChannelAccount.connection_id == row.id,
        )
    )
    has_account = (
        account is not None and account.platform == platform and account.status == "connected"
    )
    checklist.add(
        "account",
        has_account,
        "Meta account is linked and connected."
        if has_account
        else "No connected Meta account of the right platform is linked (run the D7 import).",
    )
    kind = PLATFORM_CREDENTIAL.get(platform or "", "")
    credential = db.scalar(
        select(ChannelCredential).where(
            ChannelCredential.tenant_id == row.tenant_id,
            ChannelCredential.connection_id == row.id,
            ChannelCredential.kind == kind,
        )
    )
    readable = False
    detail = f"No {kind or 'token'} stored in Business Mind."
    if credential is not None:
        try:
            decrypt_token(credential.ciphertext, settings.meta_token_encryption_keys)
            readable = True
            detail = f"{kind} is present and decrypts."
        except ValueError:
            detail = f"{kind} does not decrypt with META_TOKEN_ENCRYPTION_KEYS."
        if readable and credential.expires_at is not None and credential.expires_at <= now:
            readable = False
            detail = f"{kind} has expired; reconnect or refresh before the switch."
    checklist.add("token", readable, detail)
    rollback_possible = row.many_base_url is not None and row.secret_ciphertext is not None
    checklist.add(
        "rollback",
        rollback_possible,
        "Many delegation fields are kept, so a rollback is possible."
        if rollback_possible
        else "Many delegation fields are missing: a rollback would be impossible.",
    )
    return checklist


def switch_to_native(
    db: OrmSession,
    settings: Settings,
    connection_id: UUID,
    *,
    operator: str,
    backup_confirmed: bool,
) -> Checklist:
    """Flip one connection to native if every check passes (caller commits)."""
    row = _connection(db, connection_id, lock=True)
    checklist = native_checklist(db, settings, connection_id, backup_confirmed=backup_confirmed)
    if not checklist.ok:
        raise CutoverRefused("Pre-switch checklist failed.", checklist)
    row.mode = "native"
    row.updated_at = datetime.now(UTC)
    record_audit(
        db,
        action="meta_cutover.switched_native",
        tenant_id=row.tenant_id,
        actor_user_id=None,
        target_type="channel_connection",
        target_id=str(row.id),
        metadata={"channel": row.channel, "operator": operator[:120]},
    )
    db.flush()
    return checklist


def rollback_to_delegated(
    db: OrmSession, connection_id: UUID, *, operator: str, reason: str
) -> ChannelConnection:
    """Switch a native connection back to Many delegation (caller commits).

    Only connections that still carry their Many delegation fields can go back; a connection
    created natively in Business Mind has no Many side to return to.
    """
    row = _connection(db, connection_id, lock=True)
    if row.mode != "native":
        raise CutoverRefused(f"Connection is already {row.mode}.")
    if row.many_base_url is None or row.secret_ciphertext is None:
        raise CutoverRefused("This connection was created natively; it has no Many side.")
    row.mode = "delegated"
    row.updated_at = datetime.now(UTC)
    record_audit(
        db,
        action="meta_cutover.rolled_back",
        tenant_id=row.tenant_id,
        actor_user_id=None,
        target_type="channel_connection",
        target_id=str(row.id),
        metadata={"channel": row.channel, "operator": operator[:120], "reason": reason[:500]},
    )
    db.flush()
    return row


@dataclass(frozen=True)
class StatusRow:
    connection_id: UUID
    tenant_id: UUID
    channel: str
    mode: str
    status: str
    health_status: str
    has_account: bool


def cutover_status(db: OrmSession, tenant_id: UUID | None = None) -> list[StatusRow]:
    """Every connection with its mode, in the recommended cutover order."""
    statement = select(ChannelConnection)
    if tenant_id is not None:
        statement = statement.where(ChannelConnection.tenant_id == tenant_id)
    rows = list(db.scalars(statement))
    linked = set(
        db.scalars(
            select(MetaChannelAccount.connection_id).where(
                MetaChannelAccount.connection_id.in_([row.id for row in rows])
            )
        )
    )
    order = {channel: index for index, channel in enumerate(CUTOVER_ORDER)}
    rows.sort(key=lambda row: (order.get(row.channel, 99), str(row.tenant_id), str(row.id)))
    return [
        StatusRow(
            connection_id=row.id,
            tenant_id=row.tenant_id,
            channel=row.channel,
            mode=row.mode,
            status=row.status,
            health_status=row.health_status,
            has_account=row.id in linked,
        )
        for row in rows
    ]
