"""Seed fake native Meta accounts (WhatsApp, Facebook, Instagram) for one organization.

Dev/walk aid only (post-D step A2): lets the client screens that need a connected native
account render against a throwaway database without any Meta call. It writes rows directly:
a ``ChannelConnection`` (mode ``native``) plus a ``MetaChannelAccount`` per platform. No
token is stored, so nothing can ever be sent to Meta with these rows.

Refuses any database whose name does not end in ``_test``. Never reads a dotenv file.

Usage (from modules/saas/apps/api):
    ENVIRONMENT=test DATABASE_URL=postgresql://postgres@127.0.0.1:55480/a2_walk_test \\
        python -m scripts.dev_seed_native_meta --tenant <tenant uuid>
"""

from __future__ import annotations

import argparse
import os
import sys
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db.models import Bot, ChannelConnection, MetaChannelAccount, Tenant
from app.db.session import sqlalchemy_url

FAKE_WHATSAPP_PHONE_ID = "100000000000001"
FAKE_WABA_ID = "200000000000001"
FAKE_PAGE_ID = "300000000000001"
FAKE_INSTAGRAM_ID = "17841400000000001"


def guard_database(database_url: str) -> str:
    """Return the database name, or raise unless it is a throwaway ``*_test`` database."""
    if not database_url:
        raise SystemExit("DATABASE_URL is not set.")
    name = make_url(database_url).database or ""
    if not name.endswith("_test"):
        raise SystemExit(f"Refusing to seed database {name!r}: the name must end in _test.")
    return name


def _account(
    db: Session,
    *,
    tenant: Tenant,
    bot: Bot,
    platform: str,
    external_id: str,
    display_name: str,
    parent_external_id: str | None = None,
    settings: dict[str, object] | None = None,
) -> MetaChannelAccount:
    existing = db.scalar(
        select(MetaChannelAccount).where(
            MetaChannelAccount.tenant_id == tenant.id,
            MetaChannelAccount.platform == platform,
            MetaChannelAccount.external_id == external_id,
        )
    )
    if existing is not None:
        return existing
    connection = ChannelConnection(
        tenant_id=tenant.id,
        bot_id=bot.id,
        channel={"facebook": "messenger"}.get(platform, platform),
        display_name=display_name,
        mode="native",
        status="active",
        ai_enabled=True,
        health_status="healthy",
    )
    db.add(connection)
    db.flush()
    account = MetaChannelAccount(
        tenant_id=tenant.id,
        connection_id=connection.id,
        platform=platform,
        external_id=external_id,
        parent_external_id=parent_external_id,
        display_name=display_name,
        status="connected",
        settings=settings or {},
    )
    db.add(account)
    db.flush()
    return account


def seed(db: Session, tenant_id: UUID) -> list[MetaChannelAccount]:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise SystemExit(f"Organization {tenant_id} not found.")
    bot = db.scalar(select(Bot).where(Bot.tenant_id == tenant.id).order_by(Bot.created_at))
    if bot is None:
        raise SystemExit("The organization has no bot; finish sign-up first.")
    accounts = [
        _account(
            db,
            tenant=tenant,
            bot=bot,
            platform="whatsapp",
            external_id=FAKE_WHATSAPP_PHONE_ID,
            parent_external_id=FAKE_WABA_ID,
            display_name="Walk test number",
            settings={"display_phone_number": "+1 555-010-0199"},
        ),
        _account(
            db,
            tenant=tenant,
            bot=bot,
            platform="facebook",
            external_id=FAKE_PAGE_ID,
            display_name="Walk test Page",
        ),
        _account(
            db,
            tenant=tenant,
            bot=bot,
            platform="instagram",
            external_id=FAKE_INSTAGRAM_ID,
            display_name="walk_test_ig",
            settings={"username": "walk_test_ig"},
        ),
    ]
    db.commit()
    return accounts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenant", required=True, type=UUID, help="organization id")
    args = parser.parse_args(argv)
    database_url = os.environ.get("DATABASE_URL", "")
    name = guard_database(database_url)
    url = make_url(database_url)
    print(f"Seeding native Meta accounts: host={url.host}:{url.port} db={name}", flush=True)
    engine = create_engine(sqlalchemy_url(database_url))
    try:
        with Session(engine) as db:
            for account in seed(db, args.tenant):
                print(f"  {account.platform}: {account.external_id} ({account.display_name})")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
