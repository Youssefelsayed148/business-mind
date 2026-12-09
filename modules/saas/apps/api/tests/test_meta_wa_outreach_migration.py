"""Phase D2b: migration 0045_meta_whatsapp_outreach upgrades, downgrades and upgrades again."""

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from app.db.session import sqlalchemy_url
from tests.conftest import create_database, disposable_url, run_migrations

TABLES = {"whatsapp_consent_events", "whatsapp_templates", "whatsapp_qr_codes"}


def _state(url: str) -> tuple[set[str], set[str], set[str]]:
    engine = create_engine(sqlalchemy_url(url))
    try:
        inspector = inspect(engine)
        columns = {column["name"] for column in inspector.get_columns("whatsapp_consent")}
        indexes = {index["name"] or "" for index in inspector.get_indexes("whatsapp_consent")}
        return set(inspector.get_table_names()), columns, indexes
    finally:
        engine.dispose()


def test_migration_0045_up_down_up(base_url: str) -> None:
    name = str(make_url(base_url).database) + "_m0045_test"
    url = disposable_url(base_url, name)
    create_database(base_url, name)
    run_migrations(url, upgrade_to="0045_meta_whatsapp_outreach")
    tables, columns, indexes = _state(url)
    assert TABLES <= tables
    assert "display_name" in columns and "uq_whatsapp_consent_tenant_id" in indexes

    run_migrations(url, upgrade_to="", downgrade_to="0044_meta_compliance")
    tables, columns, indexes = _state(url)
    assert not TABLES & tables and "whatsapp_consent" in tables
    assert "display_name" not in columns and "uq_whatsapp_consent_tenant_id" not in indexes

    run_migrations(url, upgrade_to="head")
    tables, columns, _ = _state(url)
    assert TABLES <= tables and "display_name" in columns
