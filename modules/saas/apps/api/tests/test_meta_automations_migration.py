"""Phase D4a: migration 0047_meta_comment_automations upgrades, downgrades and upgrades again."""

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from app.db.session import sqlalchemy_url
from tests.conftest import create_database, disposable_url, run_migrations

TABLES = {
    "comment_campaigns",
    "comment_campaign_keywords",
    "channel_comments",
    "campaign_cooldowns",
    "automation_logs",
}


def _tables(url: str) -> set[str]:
    engine = create_engine(sqlalchemy_url(url))
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_migration_0047_up_down_up(base_url: str) -> None:
    name = str(make_url(base_url).database) + "_m0047_test"
    url = disposable_url(base_url, name)
    create_database(base_url, name)
    run_migrations(url, upgrade_to="0047_meta_comment_automations")
    assert TABLES <= _tables(url)
    run_migrations(url, upgrade_to="", downgrade_to="0046_meta_whatsapp_campaigns")
    assert not TABLES & _tables(url)
    assert {"meta_grants", "meta_compliance_requests"} <= _tables(url)
    run_migrations(url, upgrade_to="head")
    assert TABLES <= _tables(url)
