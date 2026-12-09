"""Phase D2c: migration 0046_meta_whatsapp_campaigns upgrades, downgrades and upgrades again."""

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from app.db.session import sqlalchemy_url
from tests.conftest import create_database, disposable_url, run_migrations

TABLES = {"whatsapp_campaigns", "whatsapp_campaign_recipients", "whatsapp_outreach_buckets"}


def _tables(url: str) -> set[str]:
    engine = create_engine(sqlalchemy_url(url))
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_migration_0046_up_down_up(base_url: str) -> None:
    name = str(make_url(base_url).database) + "_m0046_test"
    url = disposable_url(base_url, name)
    create_database(base_url, name)
    run_migrations(url, upgrade_to="0046_meta_whatsapp_campaigns")
    assert TABLES <= _tables(url)
    assert "whatsapp_consent" in _tables(url)
    run_migrations(url, upgrade_to="", downgrade_to="0045_meta_whatsapp_outreach")
    tables = _tables(url)
    assert not TABLES & tables
    assert {"whatsapp_consent", "meta_grants"} <= tables  # earlier steps untouched
    run_migrations(url, upgrade_to="head")
    assert TABLES <= _tables(url)
