"""Phase B: migration 0049_plans_entitlements_lifecycle upgrades, downgrades and upgrades again."""

from uuid import uuid4

import psycopg
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from app.db.session import sqlalchemy_url
from tests.conftest import create_database, disposable_url, run_migrations

TABLES = {"billing_accounts", "billing_events"}
REVISION = "0049_plans_entitlements"


def _schema(url: str) -> tuple[set[str], set[str]]:
    engine = create_engine(sqlalchemy_url(url))
    try:
        inspector = inspect(engine)
        columns = {column["name"] for column in inspector.get_columns("tenants")}
        return set(inspector.get_table_names()), columns
    finally:
        engine.dispose()


def test_migration_0049_up_down_up(base_url: str) -> None:
    name = str(make_url(base_url).database) + "_m0049_test"
    url = disposable_url(base_url, name)
    create_database(base_url, name)
    # A tenant that exists before the migration keeps working as `active`.
    run_migrations(url, upgrade_to="", downgrade_to="base")
    run_migrations(url, upgrade_to="0047_meta_comment_automations")
    tenant_id = uuid4()
    plain = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(plain, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO tenants (id, name, slug, created_at) VALUES (%s, 'Old', %s, NOW())",
            (tenant_id, f"old-{tenant_id.hex[:8]}"),
        )
    run_migrations(url, upgrade_to=REVISION)
    tables, columns = _schema(url)
    assert TABLES <= tables
    assert {"lifecycle_state", "lifecycle_changed_at"} <= columns
    with psycopg.connect(plain, autocommit=True) as conn:
        row = conn.execute(
            "SELECT lifecycle_state FROM tenants WHERE id = %s", (tenant_id,)
        ).fetchone()
        assert row is not None and row[0] == "active"
    run_migrations(url, upgrade_to="", downgrade_to="0047_meta_comment_automations")
    tables, columns = _schema(url)
    assert not TABLES & tables
    assert not {"lifecycle_state", "lifecycle_changed_at"} & columns
    run_migrations(url, upgrade_to="head")
    tables, columns = _schema(url)
    assert TABLES <= tables
    assert "lifecycle_state" in columns
