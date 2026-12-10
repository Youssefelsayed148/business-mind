"""D7 data migration from Many into Business Mind's native Meta tables (tooling only).

Run through `scripts/meta_data_migration.py`; rehearse on restored copies only
(docs/cutover/D7-DATA-MIGRATION.md). Running it for real needs the owner.
"""

from app.meta.migration.core import TableReport, guard_database, stable_id
from app.meta.migration.run import (
    MigrationRefused,
    MigrationResult,
    load_tenant_map,
    migrate,
)

__all__ = [
    "MigrationRefused",
    "MigrationResult",
    "TableReport",
    "guard_database",
    "load_tenant_map",
    "migrate",
    "stable_id",
]
