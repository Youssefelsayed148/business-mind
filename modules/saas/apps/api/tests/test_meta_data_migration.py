"""D7: the Many -> Business Mind data migration (app/meta/migration, scripts/meta_data_migration).

Two throwaway databases: a Many-shaped source (`<base>_many_test`, DDL in
tests/meta_migration_many.py) and the usual Business Mind test database. No Meta, Many API or
network calls; tokens are test strings encrypted with a key generated per run.
"""

import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.models import (
    Bot,
    ChannelConnection,
    Contact,
    ContactIdentity,
    Conversation,
    Message,
    Tenant,
    User,
)
from app.db.session import sqlalchemy_url
from app.meta.credentials import decrypt_token
from app.meta.migration import MigrationRefused, guard_database, migrate, stable_id
from app.meta.migration.run import MigrationResult
from scripts import meta_data_migration as cli
from tests.conftest import create_database, disposable_url
from tests.meta_migration_many import (
    T0,
    ManyWorkspace,
    _insert,
    reset_many,
    seed_user,
    seed_workspace,
)

KEY = Fernet.generate_key().decode("ascii")
FERNET = Fernet(KEY.encode("ascii"))

TARGET_TABLES = (
    "channel_connections",
    "meta_channel_accounts",
    "channel_credentials",
    "contacts",
    "contact_identities",
    "whatsapp_consent",
    "whatsapp_consent_events",
    "whatsapp_templates",
    "whatsapp_qr_codes",
    "whatsapp_campaigns",
    "whatsapp_campaign_recipients",
    "comment_campaigns",
    "comment_campaign_keywords",
    "conversations",
    "messages",
    "audit_events",
)


@pytest.fixture(scope="module")
def many_url(base_url: str) -> str:
    name = str(make_url(base_url).database) + "_many_test"
    url = disposable_url(base_url, name)
    parsed = make_url(url)
    print(f"Many source test database: {parsed.host}/{parsed.database}")
    create_database(base_url, name)
    return url


@pytest.fixture
def many(many_url: str) -> Iterator[Engine]:
    source = create_engine(sqlalchemy_url(many_url))
    with source.begin() as conn:
        reset_many(conn)
    yield source
    source.dispose()


class World:
    """Workspaces A (full, one delegated number), B (WhatsApp only) and C (not in the map)."""

    def __init__(self, many: Engine, db: Session) -> None:
        self.tenant_a, self.tenant_b, self.tenant_unmapped = uuid4(), uuid4(), uuid4()
        self.bot_a, self.bot_b = uuid4(), uuid4()
        self.delegated = uuid4()
        with many.begin() as conn:
            self.many_user = seed_user(conn)
            self.a: ManyWorkspace = seed_workspace(
                conn,
                slug="a",
                phone="1110001",
                wa_id="31600000001",
                fernet=FERNET,
                user_id=self.many_user,
                saas_connection_id=str(self.delegated),
            )
            self.b = seed_workspace(
                conn,
                slug="b",
                phone="2220002",
                wa_id="31600000002",
                fernet=FERNET,
                user_id=self.many_user,
                full=False,
            )
            self.c = seed_workspace(
                conn,
                slug="c",
                phone="3330003",
                wa_id="31600000003",
                fernet=FERNET,
                user_id=self.many_user,
                full=False,
            )
            # Not tied to any workspace: must not be copied.
            _insert(conn, "audit_logs", action="system.maintenance", message="x", created_at=T0)
        suffix = uuid4().hex[:8]
        self.bm_user = uuid4()
        db.add(
            User(
                id=self.bm_user,
                email=f"{suffix}@example.test",
                password_hash="x",
                legacy_many_user_id=self.many_user,
            )
        )
        for tenant, bot, slug in (
            (self.tenant_a, self.bot_a, "a"),
            (self.tenant_b, self.bot_b, "b"),
            (self.tenant_unmapped, None, "c"),
        ):
            db.add(Tenant(id=tenant, name=f"Tenant {slug}", slug=f"d7-{slug}-{suffix}"))
            db.flush()
            if bot is not None:
                db.add(Bot(id=bot, tenant_id=tenant, name=f"Bot {slug}"))
        db.flush()
        # Tenant A's number already runs through the delegated bridge (Phase B).
        db.add(
            ChannelConnection(
                id=self.delegated,
                tenant_id=self.tenant_a,
                bot_id=self.bot_a,
                channel="whatsapp",
                display_name="Bridge",
                mode="delegated",
                many_base_url="https://many.example.test",
                many_channel_ref=str(self.a.wa),
                status="active",
                ai_enabled=True,
                secret_ciphertext="not-a-real-secret",
                secret_key_version=1,
                health_status="unknown",
            )
        )
        db.flush()
        contact = Contact(
            tenant_id=self.tenant_a, display_name="Bridge contact", source_channel="whatsapp"
        )
        db.add(contact)
        db.flush()
        self.bridge_contact = contact.id
        db.add(
            ContactIdentity(
                tenant_id=self.tenant_a,
                contact_id=contact.id,
                channel="whatsapp",
                external_id="31600000001",
                connection_id=self.delegated,
            )
        )
        conversation = Conversation(
            tenant_id=self.tenant_a,
            bot_id=self.bot_a,
            contact_id=contact.id,
            channel="whatsapp",
            connection_id=self.delegated,
            external_conversation_id=str(self.a.wa_conversation),
            external_contact_id="31600000001",
            source="channel",
        )
        db.add(conversation)
        db.flush()
        self.bridge_conversation = conversation.id
        db.add(
            Message(
                tenant_id=self.tenant_a,
                bot_id=self.bot_a,
                conversation_id=conversation.id,
                sender_type="visitor",
                text="Hello",
                channel_message_id="wamid.in.a",
                created_at=T0 + timedelta(minutes=1),
            )
        )
        db.commit()
        self.map = {self.a.id: self.tenant_a, self.b.id: self.tenant_b}


def run(
    many: Engine, engine: Engine, tenant_map: dict[UUID, UUID], *, apply: bool
) -> MigrationResult:
    with many.connect() as source, engine.connect() as target:
        return migrate(
            source,
            target,
            tenant_map,
            apply=apply,
            verify_token_keys=True,
            token_keys=SecretStr(KEY),
        )


def counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {
            t: int(conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one())
            for t in TARGET_TABLES
        }


def scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar()


def report(result: MigrationResult, target_table: str, label_part: str = "") -> Any:
    return next(
        t for t in result.tables if t.target_table == target_table and label_part in t.label
    )


def test_dry_run_writes_nothing(many: Engine, engine: Engine, db: Session) -> None:
    world = World(many, db)
    before = counts(engine)
    result = run(many, engine, world.map, apply=False)
    assert not result.applied
    assert result.written > 0  # what an apply would write
    assert result.ok
    assert counts(engine) == before


def test_apply_copies_and_second_apply_is_a_noop(many: Engine, engine: Engine, db: Session) -> None:
    world = World(many, db)
    first = run(many, engine, world.map, apply=True)
    assert first.applied and first.ok and first.written > 0

    # Accounts: the delegated number is linked (mode stays delegated); Page and Instagram get
    # new native connections that stay paused until the cutover (D6) activates them.
    assert (
        scalar(engine, "SELECT mode FROM channel_connections WHERE id = :i", i=world.delegated)
        == "delegated"
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM meta_channel_accounts WHERE connection_id = :i "
            "AND platform = 'whatsapp' AND external_id = '1110001'",
            i=world.delegated,
        )
        == 1
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM channel_connections WHERE tenant_id = :t "
            "AND mode = 'native' AND status = 'paused'",
            t=world.tenant_a,
        )
        == 2
    )
    settings = scalar(
        engine, "SELECT settings FROM meta_channel_accounts WHERE external_id = '1110001'"
    )
    assert settings["opt_in_keywords"] == ["START"] and settings["outreach_daily_cap"] == 300
    assert settings["many_account_id"] == str(world.a.wa)

    # Tokens are copied as Many's ciphertext (D0 decision 2) and decrypt with Many's key.
    with many.connect() as conn:
        source_ct = conn.execute(
            text("SELECT access_token FROM whatsapp_tokens WHERE whatsapp_account_id = :a"),
            {"a": world.a.wa},
        ).scalar()
    target_ct = scalar(
        engine,
        "SELECT ciphertext FROM channel_credentials WHERE connection_id = :c "
        "AND kind = 'access_token'",
        c=world.delegated,
    )
    assert target_ct == source_ct
    assert decrypt_token(target_ct, SecretStr(KEY)) == "wa-token-a"
    assert first.credentials_checked == first.credentials_decryptable == 4
    tokens = report(first, "channel_credentials")
    assert tokens.planned == 4 and tokens.skipped["superseded_token"] == 1
    ig_ct = scalar(
        engine,
        "SELECT c.ciphertext FROM channel_credentials c JOIN "
        "meta_channel_accounts a ON a.connection_id = c.connection_id "
        "WHERE a.platform = 'instagram'",
    )
    assert decrypt_token(ig_ct, SecretStr(KEY)) == "ig-token-a"

    # Consent ledger, templates, QR codes.
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM whatsapp_consent_events WHERE tenant_id = :t",
            t=world.tenant_a,
        )
        == 2
    )
    assert (
        scalar(
            engine, "SELECT count(*) FROM whatsapp_templates WHERE tenant_id = :t", t=world.tenant_a
        )
        == 1
    )
    assert (
        scalar(
            engine, "SELECT count(*) FROM whatsapp_qr_codes WHERE tenant_id = :t", t=world.tenant_a
        )
        == 1
    )

    # A running campaign arrives paused; an in-flight recipient arrives failed (never re-sent).
    with engine.connect() as conn:
        campaign = conn.execute(
            text("SELECT status, paused_reason FROM whatsapp_campaigns WHERE tenant_id = :t"),
            {"t": world.tenant_a},
        ).one()
        recipient = conn.execute(
            text(
                "SELECT status, error_code FROM whatsapp_campaign_recipients WHERE tenant_id = :t"
            ),
            {"t": world.tenant_a},
        ).one()
    assert tuple(campaign) == ("paused", "migration")
    assert tuple(recipient) == ("failed", "migrated_in_flight")

    # Comment automations: Instagram + Facebook campaigns with their keywords.
    assert (
        scalar(
            engine, "SELECT count(*) FROM comment_campaigns WHERE tenant_id = :t", t=world.tenant_a
        )
        == 2
    )
    assert scalar(engine, "SELECT count(*) FROM comment_campaign_keywords") == 3

    # The bridge's identity and conversation are reused, not duplicated; its message is matched
    # by provider id, Many's reply is added.
    assert (
        scalar(engine, "SELECT count(*) FROM contact_identities WHERE external_id = '31600000001'")
        == 1
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM conversations WHERE external_conversation_id = :e",
            e=str(world.a.wa_conversation),
        )
        == 1
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM messages WHERE conversation_id = :c",
            c=world.bridge_conversation,
        )
        == 2
    )
    messages = report(first, "messages")
    assert messages.linked_existing == 1 and messages.skipped["no_conversation"] == 1
    assert (
        scalar(
            engine,
            "SELECT status FROM conversations WHERE id = :i",
            i=stable_id("conversation", world.a.ig_conversation),
        )
        == "open"
    )

    # Audit: one row per workspace, actor mapped; the unscoped row is not copied.
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM audit_events WHERE action = 'many.whatsapp_account.updated'",
        )
        == 2
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM audit_events WHERE action LIKE 'many.%' AND actor_user_id = :u",
            u=world.bm_user,
        )
        == 2
    )
    assert report(first, "audit_events").skipped["not_in_a_mapped_workspace"] == 2  # sys + C

    after_first = counts(engine)
    second = run(many, engine, world.map, apply=True)
    assert second.ok and second.written == 0
    assert all(t.inserted == t.updated == 0 for t in second.tables)
    assert counts(engine) == after_first
    assert [t.planned for t in second.tables] == [t.planned for t in first.tables]


def test_tenant_mapping_isolation(many: Engine, engine: Engine, db: Session) -> None:
    world = World(many, db)
    result = run(many, engine, world.map, apply=True)
    assert result.ok and result.unmapped_workspaces == 1
    # Workspace B's rows only in tenant B, and nothing of B in tenant A.
    assert (
        scalar(
            engine, "SELECT count(*) FROM contact_identities WHERE tenant_id = :t", t=world.tenant_b
        )
        == 1
    )
    assert (
        scalar(
            engine,
            "SELECT external_id FROM contact_identities WHERE tenant_id = :t",
            t=world.tenant_b,
        )
        == "31600000002"
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM contact_identities WHERE tenant_id = :t AND "
            "external_id = '31600000002'",
            t=world.tenant_a,
        )
        == 0
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM meta_channel_accounts WHERE external_id = "
            "'2220002' AND tenant_id <> :t",
            t=world.tenant_b,
        )
        == 0
    )
    for table in (
        "messages",
        "conversations",
        "whatsapp_templates",
        "whatsapp_campaigns",
        "audit_events",
        "channel_credentials",
    ):
        assert (
            scalar(engine, f"SELECT count(*) FROM {table} WHERE tenant_id = :t", t=world.tenant_b)
            >= 1
        ), table
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM whatsapp_campaigns WHERE tenant_id = :a AND id = :b",
            a=world.tenant_a,
            b=stable_id("wa_campaign", world.b.id),
        )
        == 0
    )
    # Workspace C (not in the map) lands nowhere.
    assert (
        scalar(engine, "SELECT count(*) FROM meta_channel_accounts WHERE external_id = '3330003'")
        == 0
    )
    assert (
        scalar(engine, "SELECT count(*) FROM contact_identities WHERE external_id = '31600000003'")
        == 0
    )
    for table in TARGET_TABLES:
        assert (
            scalar(
                engine,
                f"SELECT count(*) FROM {table} WHERE tenant_id = :t",
                t=world.tenant_unmapped,
            )
            == 0
        ), table


def test_tenant_map_must_agree_with_tenant_link(many: Engine, engine: Engine, db: Session) -> None:
    world = World(many, db)
    db.execute(
        text("UPDATE tenants SET many_workspace_id = :w WHERE id = :t"),
        {"w": world.a.id, "t": world.tenant_b},
    )
    db.commit()
    before = counts(engine)
    swapped = {world.a.id: world.tenant_a, world.b.id: world.tenant_b}
    with pytest.raises(MigrationRefused, match="disagrees"):
        run(many, engine, swapped, apply=True)
    with pytest.raises(MigrationRefused, match="does not have"):
        run(many, engine, {uuid4(): world.tenant_a}, apply=True)
    assert counts(engine) == before


def test_report_counts_and_checksums(many: Engine, engine: Engine, db: Session) -> None:
    world = World(many, db)
    result = run(many, engine, world.map, apply=True)
    for table in result.tables:
        assert table.checksum_ok, table.label
        assert table.planned == table.target_present, table.label
        assert table.source_checksum == table.target_checksum, table.label
    contacts = report(result, "contacts")
    assert (contacts.source_total, contacts.source_in_scope) == (
        5,
        4,
    )  # A: 3 leads, B: 1, C: 1 (unmapped)
    identities = report(result, "contact_identities")
    assert identities.linked_existing == 1 and identities.planned == 3
    conversations = report(result, "conversations")
    assert (conversations.source_in_scope, conversations.linked_existing) == (3, 1)

    # A changed target row is detected and repaired; nothing else is touched.
    db.execute(
        text("UPDATE contacts SET display_name = 'edited' WHERE id = :i"),
        {"i": stable_id("contact", world.b.wa_lead)},
    )
    db.commit()
    repaired = run(many, engine, world.map, apply=True)
    assert report(repaired, "contacts").updated == 1
    assert repaired.written == 1 and repaired.ok


def test_guard_refuses_databases_not_ending_in_test() -> None:
    with pytest.raises(ValueError, match="does not end in _test"):
        guard_database(
            "postgresql://u@db.internal:5432/business_mind", owner_approval=False, role="target"
        )
    assert guard_database(
        "postgresql://u@db.internal:5432/bm_restored", owner_approval=True, role="target"
    ) == ("db.internal", "bm_restored")
    assert (
        guard_database("postgresql://u@h/x_test", owner_approval=False, role="Many")[1] == "x_test"
    )


def test_cli_refuses_non_test_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    tenant_map = tmp_path / "map.json"
    tenant_map.write_text(json.dumps({str(uuid4()): str(uuid4())}), "utf-8")
    monkeypatch.setenv("D7_MANY", "postgresql://u:pw-secret@127.0.0.1:1/many_test")
    monkeypatch.setenv("D7_TARGET", "postgresql://u:pw-secret@127.0.0.1:1/business_mind")
    code = cli.main(
        [
            "--many-url",
            "D7_MANY",
            "--target-url",
            "D7_TARGET",
            "--tenant-map",
            str(tenant_map),
            "--apply",
        ]
    )
    out = capsys.readouterr().out
    assert code == 2 and "Refusing the target database 'business_mind'" in out
    assert "pw-secret" not in out
    monkeypatch.setenv("D7_TARGET", "postgresql://u:pw-secret@127.0.0.1:1/many_test")
    assert (
        cli.main(
            ["--many-url", "D7_MANY", "--target-url", "D7_TARGET", "--tenant-map", str(tenant_map)]
        )
        == 2
    )
    assert "same database" in capsys.readouterr().out


def test_cli_end_to_end(
    many: Engine,
    engine: Engine,
    db: Session,
    many_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    world = World(many, db)
    tenant_map = tmp_path / "map.json"
    tenant_map.write_text(
        json.dumps([{"workspace_id": str(w), "tenant_id": str(t)} for w, t in world.map.items()]),
        "utf-8",
    )
    monkeypatch.setenv("D7_MANY", many_url)
    monkeypatch.setenv("D7_TARGET", engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv(cli.TOKEN_KEYS_ENV, KEY)
    args = [
        "--many-url",
        "D7_MANY",
        "--target-url",
        "D7_TARGET",
        "--tenant-map",
        str(tenant_map),
        "--verify-token-keys",
    ]
    before = counts(engine)
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "Would write (dry run, rolled back)" in out and counts(engine) == before

    report_path = tmp_path / "report.json"
    assert cli.main([*args, "--apply", "--report-json", str(report_path)]) == 0
    out = capsys.readouterr().out
    assert "Credentials decryptable with META_TOKEN_ENCRYPTION_KEYS: 4/4" in out
    assert "MISMATCH" not in out and "://" not in out and KEY not in out
    with many.connect() as conn:
        for (ciphertext,) in conn.execute(text("SELECT access_token FROM whatsapp_tokens")):
            assert ciphertext not in out
    saved = json.loads(report_path.read_text("utf-8"))
    assert saved["applied"] and saved["checksums_ok"] and saved["written"] > 0

    assert cli.main([*args, "--apply"]) == 0
    assert "Written: 0 row(s). Checksums: OK." in capsys.readouterr().out
