"""Building blocks of the D7 Many -> Business Mind data migration.

- Stable keys: every row the migration writes gets a deterministic id (uuid5 of the Many table
  and the Many id), so a re-run finds its own rows and an upsert by id is idempotent.
- `Sink`: batched upsert by id (`ON CONFLICT (id) DO UPDATE ... WHERE something differs`), so an
  unchanged re-run writes 0 rows. A row that collides with another unique key of the target is
  never forced: it is skipped and reported as a conflict (with the constraint name).
- Checksums: an order-independent sum of SHA-256 digests over the mapped columns, computed once
  from what the migration meant to write and once from what the target holds.
- `ManySource`: read-only access to Many's database (a read-only, repeatable-read transaction),
  tolerant of optional columns that older Many heads lack.

Nothing here prints or returns a token, a URL or a password: reports hold counts and digests only.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import Table, literal_column, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import IntegrityError

NAMESPACE = uuid5(NAMESPACE_URL, "business-mind:d7:many-data-migration")
_MOD = 2**256
BATCH = 500


def stable_id(kind: str, source_id: object) -> UUID:
    """The target id of the row made from Many row `source_id` (same input, same id)."""
    return uuid5(NAMESPACE, f"{kind}:{source_id}")


def database_name(url: str) -> tuple[str, str]:
    """(host, database name) of a URL; the password is never part of the answer."""
    parsed = make_url(url)
    return parsed.host or "", str(parsed.database or "")


def guard_database(url: str, *, owner_approval: bool, role: str) -> tuple[str, str]:
    """Refuse a database whose name does not end in `_test` unless the owner approved."""
    try:
        host, name = database_name(url)
    except Exception:
        raise ValueError(f"The {role} database URL is not a valid URL.") from None
    if not name:
        raise ValueError(f"The {role} database URL names no database.")
    if not name.endswith("_test") and not owner_approval:
        raise ValueError(
            f"Refusing the {role} database {name!r}: its name does not end in _test. Only a "
            "restored copy may be used, and only with --i-have-owner-approval."
        )
    return host, name


def _norm(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    if isinstance(value, UUID | Decimal):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, dict | list | tuple):
        return json.loads(json.dumps(value, sort_keys=True, default=str))
    return str(value)


def row_digest(values: Sequence[Any]) -> int:
    line = json.dumps([_norm(v) for v in values], sort_keys=True, separators=(",", ":"))
    return int.from_bytes(hashlib.sha256(line.encode("utf-8")).digest(), "big")


@dataclass
class TableReport:
    """Counts for one source -> target pair. Never holds row contents."""

    label: str
    source_table: str
    target_table: str
    source_total: int = 0
    source_in_scope: int = 0
    planned: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    linked_existing: int = 0
    skipped: Counter[str] = field(default_factory=Counter)
    target_present: int = 0
    source_checksum: int = 0
    target_checksum: int = 0

    @property
    def written(self) -> int:
        return self.inserted + self.updated

    @property
    def checksum_ok(self) -> bool:
        return self.source_checksum == self.target_checksum and self.planned == self.target_present

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "source_table": self.source_table,
            "target_table": self.target_table,
            "source_total": self.source_total,
            "source_in_scope": self.source_in_scope,
            "planned": self.planned,
            "inserted": self.inserted,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "linked_existing": self.linked_existing,
            "skipped": dict(sorted(self.skipped.items())),
            "target_present": self.target_present,
            "source_checksum": f"{self.source_checksum:064x}",
            "target_checksum": f"{self.target_checksum:064x}",
            "checksum_ok": self.checksum_ok,
        }


class Sink:
    """Batched, idempotent writer for one target table.

    `add(row)` queues a full row (same keys for every row); `flush()` writes the queue and returns
    the ids that are now in the target as planned. `verify()` re-reads those ids and fills the
    target side of the report. `checksum_cols` are the columns compared on both sides.
    """

    def __init__(
        self,
        conn: Connection,
        table: Table,
        report: TableReport,
        *,
        checksum_cols: Sequence[str],
        append_only: bool = False,
    ) -> None:
        self.conn = conn
        self.table = table
        self.report = report
        self.append_only = append_only
        self.checksum_cols = list(checksum_cols)
        self.pending: list[dict[str, Any]] = []
        self.ids: list[UUID] = []

    def add(self, row: dict[str, Any]) -> None:
        self.pending.append(row)

    def flush(self) -> set[UUID]:
        rows, self.pending = self.pending, []
        done: set[UUID] = set()
        for start in range(0, len(rows), BATCH):
            done |= self._write(rows[start : start + BATCH])
        return done

    def _statement(self, rows: list[dict[str, Any]]) -> Any:
        stmt = pg_insert(self.table).values(rows)
        if self.append_only:
            stmt = stmt.on_conflict_do_nothing(index_elements=[self.table.c.id])
        else:
            columns = [c for c in rows[0] if c not in ("id", "created_at")]
            stmt = stmt.on_conflict_do_update(
                index_elements=[self.table.c.id],
                set_={c: stmt.excluded[c] for c in columns},
                where=or_(*[self.table.c[c].is_distinct_from(stmt.excluded[c]) for c in columns]),
            )
        return stmt.returning(self.table.c.id, literal_column("(xmax = 0)").label("fresh"))

    def _write(self, rows: list[dict[str, Any]]) -> set[UUID]:
        if not rows:
            return set()
        try:
            with self.conn.begin_nested():
                result = self.conn.execute(self._statement(rows)).all()
        except IntegrityError as exc:
            if len(rows) > 1:
                done: set[UUID] = set()
                for row in rows:
                    done |= self._write([row])
                return done
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            self.report.skipped[f"conflict:{constraint or 'unique'}"] += 1
            return set()
        fresh = {row[0]: bool(row[1]) for row in result}
        for row in rows:
            row_id = row["id"]
            self.report.planned += 1
            if row_id in fresh:
                if fresh[row_id]:
                    self.report.inserted += 1
                else:
                    self.report.updated += 1
            else:
                self.report.unchanged += 1
            self.report.source_checksum = (
                self.report.source_checksum + row_digest([row[c] for c in self.checksum_cols])
            ) % _MOD
            self.ids.append(row_id)
        return {row["id"] for row in rows}

    def verify(self) -> None:
        if self.pending:
            self.flush()
        selected = [self.table.c[c] for c in self.checksum_cols]
        for start in range(0, len(self.ids), 1000):
            chunk = self.ids[start : start + 1000]
            for row in self.conn.execute(select(*selected).where(self.table.c.id.in_(chunk))):
                self.report.target_present += 1
                values = list(row)
                self.report.target_checksum = (
                    self.report.target_checksum + row_digest(values)
                ) % _MOD


class ManySource:
    """Read-only view of Many's database inside one repeatable-read, read-only transaction."""

    def __init__(self, conn: Connection) -> None:
        self.conn = conn
        self._columns: dict[str, set[str]] = {}

    def columns(self, table: str) -> set[str]:
        if table not in self._columns:
            rows = self.conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = :t"
                ),
                {"t": table},
            )
            self._columns[table] = {str(r[0]) for r in rows}
        return self._columns[table]

    def has(self, table: str) -> bool:
        return bool(self.columns(table))

    def head(self) -> str | None:
        if not self.has("alembic_version"):
            return None
        value = self.conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        return str(value) if value is not None else None

    def select_list(self, table: str, alias: str, wanted: Iterable[str]) -> str:
        present = self.columns(table)
        return ", ".join(f'{alias}."{c}"' if c in present else f'NULL AS "{c}"' for c in wanted)

    def count(self, sql_from: str, params: Mapping[str, Any] | None = None) -> int:
        return int(
            self.conn.execute(text(f"SELECT count(*) {sql_from}"), dict(params or {})).scalar() or 0
        )

    def stream(
        self, sql: str, params: Mapping[str, Any] | None = None, size: int = 1000
    ) -> Iterator[list[dict[str, Any]]]:
        result = self.conn.execution_options(stream_results=True, yield_per=size).execute(
            text(sql), dict(params or {})
        )
        for part in result.mappings().partitions(size):
            yield [dict(r) for r in part]
