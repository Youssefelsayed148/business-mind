"""Phase D4c: migration 0044_meta_compliance upgrades, downgrades and upgrades again."""

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from app.db.session import sqlalchemy_url
from tests.conftest import create_database, disposable_url, run_migrations


def _tables(url: str) -> set[str]:
    engine = create_engine(sqlalchemy_url(url))
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_migration_0044_up_down_up(base_url: str) -> None:
    name = str(make_url(base_url).database) + "_m0044_test"
    url = disposable_url(base_url, name)
    create_database(base_url, name)
    run_migrations(url, upgrade_to="0044_meta_compliance")
    assert {"meta_grants", "meta_compliance_requests"} <= _tables(url)
    run_migrations(url, upgrade_to="", downgrade_to="0041_meta_foundations")
    assert not {"meta_grants", "meta_compliance_requests"} & _tables(url)
    run_migrations(url, upgrade_to="head")
    assert {"meta_grants", "meta_compliance_requests"} <= _tables(url)
