"""Migration 0043_meta_whatsapp: up, down, up on the disposable test database."""

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from tests.conftest import run_migrations


def test_whatsapp_consent_migration_up_down_up(engine: Engine) -> None:
    url = engine.url.render_as_string(hide_password=False)
    assert "whatsapp_consent" in inspect(engine).get_table_names()
    run_migrations(url, upgrade_to="", downgrade_to="0041_meta_foundations")
    assert "whatsapp_consent" not in inspect(engine).get_table_names()
    run_migrations(url)
    inspector = inspect(engine)
    assert "whatsapp_consent" in inspector.get_table_names()
    indexes = {index["name"] for index in inspector.get_indexes("whatsapp_consent")}
    assert {"uq_whatsapp_consent_connection_wa", "ix_whatsapp_consent_tenant"} <= indexes
