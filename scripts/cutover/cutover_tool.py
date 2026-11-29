#!/usr/bin/env python3
"""Phase 7A rehearsal and cutover helper (read-only except `migrate --apply`).

Subcommands
  inventory   alembic head, database size and exact row count of every table -> JSON on stdout
              (and --out). Read-only.
  compare     two inventory files (before, after): head change, tables added or removed, row
              count differences. Exits 1 if any difference is not listed in --expect-changed or
              --expect-new-tables. Read-only.
  plan        compare the database head with the migration chain in the repository: prints the
              steps that `alembic upgrade head` would run. Refuses (exit 2) when the database
              head is not part of the chain (unknown head). Read-only.
  migrate     `plan`, then (only with --apply) take the advisory lock, check the backup manifest
              and run `alembic upgrade head`, timing it. Without --apply it stops after the plan.
  keycheck    decrypt a sample of stored Fernet ciphertexts with the key ring from an
              environment variable and report ok/failed counts. Never prints a secret, a
              ciphertext or a key. Read-only.
  schema-dump / schema-compat
              dump the columns of a database at the OLD head; later check that a database
              migrated to the NEW head still has everything old code needs and adds no NOT NULL
              column without a default. This is the static half of "old code against new schema".
  fkcheck     list constraints that are NOT VALID and count orphan rows for every foreign key.
              Read-only.
  beatcheck   count running Celery beat processes in a `docker ps` listing; exactly one is OK.

Connections come from the environment only (name given with --db-env) and are never printed:
only host-free database name and counts are. Every subcommand can append a timing line to
--timing-log. Real runs are for staging copies, never a live database, unless the owner says so.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

LOCK_KEY = 0x7A_CA7_0001  # advisory lock id: "7A cutover"
COUNT_SQL = """
SELECT n.nspname, c.relname
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg\\_toast%'
ORDER BY n.nspname, c.relname
"""

# Default places that hold Fernet ciphertexts (read from the models; see docs/PHASE-7-REHEARSAL.md).
DEFAULT_KEY_COLUMNS = {
    "many": [
        "whatsapp_tokens.access_token",
        "facebook_tokens.access_token",
        "meta_tokens.access_token",
        "whatsapp_accounts.saas_secret_encrypted",
        "facebook_pages.saas_secret_encrypted",
        "instagram_accounts.saas_secret_encrypted",
    ],
    "saas": ["channel_connections.secret_ciphertext"],
}
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


# --- migration chain (read from files; no database) ------------------------------------------


def read_chain(versions_dir: Path) -> list[str]:
    """Return revision ids in upgrade order. Raises ValueError unless there is one linear chain."""
    revs: dict[str, str | None] = {}
    for path in sorted(versions_dir.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        rev = re.search(
            r"^revision(?:\s*:\s*[^=]+)?\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE
        )
        down = re.search(
            r"^down_revision(?:\s*:\s*[^=]+)?\s*=\s*(None|['\"][^'\"]+['\"])",
            text,
            re.MULTILINE,
        )
        if not rev or not down:
            continue
        revs[rev.group(1)] = (
            None if down.group(1) == "None" else down.group(1).strip("'\"")
        )
    roots = [r for r, d in revs.items() if d is None]
    if len(roots) != 1:
        raise ValueError(f"expected one root revision, found {len(roots)}")
    children: dict[str, list[str]] = {}
    for rev, down in revs.items():
        if down is not None:
            children.setdefault(down, []).append(rev)
    chain = [roots[0]]
    while chain[-1] in children:
        nxt = children[chain[-1]]
        if len(nxt) != 1:
            raise ValueError(f"branch after {chain[-1]}")
        chain.append(nxt[0])
    if len(chain) != len(revs):
        raise ValueError("revisions exist that are not on the single chain")
    return chain


def plan_steps(chain: list[str], current: str | None) -> list[str]:
    """Revisions that still have to run. Raises LookupError for a head that is not in the chain."""
    if current is None:
        return list(chain)
    if current not in chain:
        raise LookupError(current)
    return chain[chain.index(current) + 1 :]


# --- database helpers -------------------------------------------------------------------------


def connect(env_name: str) -> Any:
    url = os.environ.get(env_name)
    if not url:
        raise SystemExit(f"{env_name} is not set")
    try:
        import psycopg
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("psycopg is required") from exc
    return psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://"))


def db_name(conn: Any) -> str:
    return str(conn.execute("SELECT current_database()").fetchone()[0])


def current_head(conn: Any) -> str | None:
    exists = conn.execute("SELECT to_regclass('public.alembic_version')").fetchone()[0]
    if exists is None:
        return None
    rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    if len(rows) > 1:
        raise SystemExit("alembic_version has more than one row (branched database)")
    return str(rows[0][0]) if rows else None


def inventory(conn: Any) -> dict[str, Any]:
    started = time.monotonic()
    tables = conn.execute(COUNT_SQL).fetchall()
    counts: dict[str, int] = {}
    for schema, table in tables:
        # Identifiers come from the catalog; quote them anyway.
        row = conn.execute(f'SELECT count(*) FROM "{schema}"."{table}"').fetchone()
        counts[f"{schema}.{table}"] = int(row[0])
    size = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    return {
        "database": db_name(conn),
        "taken_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "head": current_head(conn),
        "size_bytes": int(size),
        "tables": counts,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }


def compare(
    before: dict[str, Any],
    after: dict[str, Any],
    expect_changed: set[str],
    expect_new: set[str],
) -> dict[str, Any]:
    b, a = before["tables"], after["tables"]
    # Accept "table" as well as "schema.table" in the expectation lists.
    expect_changed = {x if "." in x else f"public.{x}" for x in expect_changed}
    expect_new = {x if "." in x else f"public.{x}" for x in expect_new}
    added = sorted(set(a) - set(b))
    removed = sorted(set(b) - set(a))
    changed = {t: [b[t], a[t]] for t in sorted(set(a) & set(b)) if a[t] != b[t]}
    unexplained = (
        [f"removed table {t}" for t in removed]
        + [f"new table {t}" for t in added if t not in expect_new]
        + [
            f"count changed {t}: {v[0]} -> {v[1]}"
            for t, v in changed.items()
            if t not in expect_changed
        ]
    )
    return {
        "head_before": before.get("head"),
        "head_after": after.get("head"),
        "tables_added": added,
        "tables_removed": removed,
        "counts_changed": changed,
        "unexplained": unexplained,
        "ok": not unexplained,
    }


# --- schema dump and old-code compatibility ---------------------------------------------------

COLUMNS_SQL = """
SELECT table_name, column_name, data_type, is_nullable, column_default IS NOT NULL, is_generated
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position
"""


def schema_dump(conn: Any) -> dict[str, Any]:
    """Columns of every public table: type, nullable, has default."""
    tables: dict[str, dict[str, dict[str, Any]]] = {}
    for table, column, dtype, nullable, has_default, generated in conn.execute(
        COLUMNS_SQL
    ).fetchall():
        tables.setdefault(table, {})[column] = {
            "type": dtype,
            "nullable": nullable == "YES",
            "has_default": bool(has_default) or generated == "ALWAYS",
        }
    return {"database": db_name(conn), "head": current_head(conn), "tables": tables}


def schema_compat(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Can code written for the `old` schema keep working on the `new` one?

    Breaking: an old table or column is gone, an old column changed type, or a column added to
    an old table is NOT NULL without a default (an old INSERT would fail).
    """
    problems: list[str] = []
    for table, cols in old["tables"].items():
        if table not in new["tables"]:
            problems.append(f"table removed: {table}")
            continue
        for col, spec in cols.items():
            now = new["tables"][table].get(col)
            if now is None:
                problems.append(f"column removed: {table}.{col}")
            elif now["type"] != spec["type"]:
                problems.append(
                    f"type changed: {table}.{col} {spec['type']} -> {now['type']}"
                )
            elif spec["nullable"] and not now["nullable"]:
                problems.append(f"column became NOT NULL: {table}.{col}")
        for col, now in new["tables"][table].items():
            if col not in cols and not now["nullable"] and not now["has_default"]:
                problems.append(f"new NOT NULL column without default: {table}.{col}")
    return {
        "old_head": old.get("head"),
        "new_head": new.get("head"),
        "breaking": problems,
        "new_tables": sorted(set(new["tables"]) - set(old["tables"])),
        "ok": not problems,
    }


# --- keycheck ---------------------------------------------------------------------------------


def keyring(env_name: str) -> Any:
    from cryptography.fernet import Fernet, MultiFernet

    raw = os.environ.get(env_name, "")
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        raise SystemExit(f"{env_name} is not set")
    try:
        return MultiFernet([Fernet(p.encode("ascii")) for p in parts])
    except (ValueError, UnicodeEncodeError):
        raise SystemExit(f"{env_name} does not hold valid Fernet keys") from None


def keycheck(conn: Any, ring: Any, columns: list[str], limit: int) -> dict[str, Any]:
    from cryptography.fernet import InvalidToken

    report: dict[str, Any] = {}
    for spec in columns:
        table, _, column = spec.partition(".")
        if not (_IDENT.match(table) and _IDENT.match(column)):
            raise SystemExit(f"bad column spec: {spec!r} (use table.column, lowercase)")
        exists = conn.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
            "AND table_name=%s AND column_name=%s",
            (table, column),
        ).fetchone()
        if not exists:
            report[spec] = {"status": "missing_column"}
            continue
        rows = conn.execute(
            f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL AND "{column}" <> \'\' LIMIT %s',
            (limit,),
        ).fetchall()
        ok = bad = 0
        for (value,) in rows:
            try:
                ring.decrypt(str(value).encode("ascii"))
                ok += 1
            except (InvalidToken, UnicodeEncodeError):
                bad += 1
        report[spec] = {
            "status": "ok" if bad == 0 else "FAILED",
            "checked": ok + bad,
            "decrypted": ok,
            "failed": bad,
        }
    report["ok"] = all(
        v["status"] in ("ok", "missing_column") for k, v in report.items() if k != "ok"
    )
    return report


# --- fkcheck ----------------------------------------------------------------------------------

FK_SQL = """
SELECT con.conname, con.convalidated, child.relname, parent.relname,
       (SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(con.conkey) WITH ORDINALITY k(att, ord)
          JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.att),
       (SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(con.confkey) WITH ORDINALITY k(att, ord)
          JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.att)
FROM pg_constraint con
JOIN pg_class child ON child.oid = con.conrelid
JOIN pg_class parent ON parent.oid = con.confrelid
JOIN pg_namespace n ON n.oid = child.relnamespace
WHERE con.contype = 'f' AND n.nspname = 'public'
ORDER BY child.relname, con.conname
"""


def fkcheck(conn: Any) -> dict[str, Any]:
    not_valid: list[str] = []
    orphans: dict[str, int] = {}
    total = 0
    for name, validated, child, parent, ccols, pcols in conn.execute(FK_SQL).fetchall():
        total += 1
        if not validated:
            not_valid.append(f"{child}.{name}")
        cond_child = " AND ".join(f'c."{c}" IS NOT NULL' for c in ccols)
        join = " AND ".join(
            f'p."{pc}" = c."{cc}"' for cc, pc in zip(ccols, pcols, strict=True)
        )
        count = conn.execute(
            f'SELECT count(*) FROM "{child}" c WHERE {cond_child} '
            f'AND NOT EXISTS (SELECT 1 FROM "{parent}" p WHERE {join})'
        ).fetchone()[0]
        if count:
            orphans[f"{child}.{name}"] = int(count)
    return {
        "foreign_keys": total,
        "not_valid": not_valid,
        "orphans": orphans,
        "ok": not not_valid and not orphans,
    }


# --- beatcheck --------------------------------------------------------------------------------


def count_beats(listing: str) -> list[str]:
    """Lines of a `docker ps --format '{{.Names}} {{.Command}} {{.Status}}'` listing that run beat."""
    found = []
    for line in listing.splitlines():
        low = line.lower()
        if "beat" in low and "celery" in low and re.search(r"\bup\b", low):
            found.append(line.split()[0])
    return found


# --- migrate ----------------------------------------------------------------------------------


def backup_ok(manifest: Path, max_age_hours: float) -> tuple[bool, str]:
    """A manifest is JSON {"file": path, "sha256": hex, "taken_at": iso}; the file must match."""
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        file = Path(data["file"])
        taken = datetime.fromisoformat(data["taken_at"])
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError) as exc:
        return False, f"manifest unreadable: {type(exc).__name__}"
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=UTC)
    if digest != data["sha256"]:
        return False, "backup file checksum does not match the manifest"
    if datetime.now(UTC) - taken > timedelta(hours=max_age_hours):
        return False, f"backup is older than {max_age_hours} hours"
    return True, "backup manifest ok"


def log_timing(path: str | None, name: str, started: float, **extra: Any) -> None:
    if not path:
        return
    line = {
        "step": name,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seconds": round(time.monotonic() - started, 3),
        **extra,
    }
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


# --- command line -----------------------------------------------------------------------------


def _emit(obj: dict[str, Any], out: str | None) -> None:
    text = json.dumps(obj, indent=2, sort_keys=True)
    print(text)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    p.add_argument("--timing-log", help="append one JSON line per step to this file")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("inventory")
    s.add_argument("--db-env", required=True)
    s.add_argument("--out")
    s = sub.add_parser("compare")
    s.add_argument("before")
    s.add_argument("after")
    s.add_argument(
        "--expect-changed", default="", help="comma list of tables allowed to differ"
    )
    s.add_argument(
        "--expect-new-tables", default="", help="comma list of tables allowed to be new"
    )
    s = sub.add_parser("plan")
    s.add_argument("--db-env", required=True)
    s.add_argument("--versions-dir", required=True)
    s = sub.add_parser("migrate")
    s.add_argument("--db-env", required=True)
    s.add_argument("--versions-dir", required=True)
    s.add_argument(
        "--alembic-dir",
        required=True,
        help="folder holding alembic.ini; alembic runs there",
    )
    s.add_argument("--backup-manifest")
    s.add_argument("--max-backup-age-hours", type=float, default=24)
    s.add_argument(
        "--confirm-database", help="typed database name, required with --apply"
    )
    s.add_argument("--apply", action="store_true")
    s = sub.add_parser("keycheck")
    s.add_argument("--db-env", required=True)
    s.add_argument("--key-env", required=True)
    s.add_argument("--product", choices=sorted(DEFAULT_KEY_COLUMNS))
    s.add_argument("--column", action="append", default=[])
    s.add_argument("--limit", type=int, default=200)
    s = sub.add_parser("fkcheck")
    s.add_argument("--db-env", required=True)
    s = sub.add_parser(
        "schema-dump", help="column list of the database, for the compatibility check"
    )
    s.add_argument("--db-env", required=True)
    s.add_argument("--out", required=True)
    s = sub.add_parser(
        "schema-compat", help="can code built for the old schema run on this database?"
    )
    s.add_argument("old_schema", help="schema-dump file taken at the old head")
    s.add_argument(
        "--db-env", required=True, help="database already migrated to the new head"
    )
    s = sub.add_parser("beatcheck")
    s.add_argument(
        "--from-file", help="read the listing from a file instead of running docker ps"
    )

    args = p.parse_args(argv)
    started = time.monotonic()

    if args.cmd == "compare":
        before = json.loads(Path(args.before).read_text(encoding="utf-8"))
        after = json.loads(Path(args.after).read_text(encoding="utf-8"))
        res = compare(
            before,
            after,
            {x for x in args.expect_changed.split(",") if x},
            {x for x in args.expect_new_tables.split(",") if x},
        )
        _emit(res, None)
        log_timing(args.timing_log, "compare", started, ok=res["ok"])
        return 0 if res["ok"] else 1

    if args.cmd == "beatcheck":
        if args.from_file:
            listing = Path(args.from_file).read_text(encoding="utf-8")
        else:
            listing = subprocess.run(
                ["docker", "ps", "--format", "{{.Names}} {{.Command}} {{.Status}}"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        beats = count_beats(listing)
        res = {"beat_processes": beats, "ok": len(beats) == 1}
        _emit(res, None)
        return 0 if res["ok"] else 1

    conn = connect(args.db_env)
    try:
        print(f"database: {db_name(conn)}", file=sys.stderr)
        if args.cmd == "inventory":
            res = inventory(conn)
            _emit(res, args.out)
            log_timing(
                args.timing_log,
                "inventory",
                started,
                database=res["database"],
                tables=len(res["tables"]),
            )
            return 0
        if args.cmd == "schema-dump":
            res = schema_dump(conn)
            _emit(res, args.out)
            return 0
        if args.cmd == "schema-compat":
            old = json.loads(Path(args.old_schema).read_text(encoding="utf-8"))
            res = schema_compat(old, schema_dump(conn))
            _emit(res, None)
            log_timing(args.timing_log, "schema-compat", started, ok=res["ok"])
            return 0 if res["ok"] else 1
        if args.cmd == "fkcheck":
            res = fkcheck(conn)
            _emit(res, None)
            log_timing(args.timing_log, "fkcheck", started, ok=res["ok"])
            return 0 if res["ok"] else 1
        if args.cmd == "keycheck":
            cols = args.column or (
                DEFAULT_KEY_COLUMNS[args.product] if args.product else []
            )
            if not cols:
                raise SystemExit("give --product or at least one --column")
            res = keycheck(conn, keyring(args.key_env), cols, args.limit)
            _emit(res, None)
            log_timing(args.timing_log, "keycheck", started, ok=res["ok"])
            return 0 if res["ok"] else 1
        # plan and migrate
        chain = read_chain(Path(args.versions_dir))
        head = current_head(conn)
        try:
            steps = plan_steps(chain, head)
        except LookupError:
            print(
                f"STOP: database head {head!r} is not in this repository's migration chain.",
                file=sys.stderr,
            )
            return 2
        plan = {
            "database": db_name(conn),
            "current_head": head,
            "target_head": chain[-1],
            "steps": steps,
        }
        if args.cmd == "plan" or not args.apply:
            _emit({**plan, "applied": False}, None)
            log_timing(args.timing_log, args.cmd, started, steps=len(steps))
            return 0
        if args.confirm_database != plan["database"]:
            print(
                "STOP: --confirm-database must equal the database name.",
                file=sys.stderr,
            )
            return 2
        if not args.backup_manifest:
            print("STOP: --backup-manifest is required with --apply.", file=sys.stderr)
            return 2
        ok, why = backup_ok(Path(args.backup_manifest), args.max_backup_age_hours)
        if not ok:
            print(f"STOP: {why}", file=sys.stderr)
            return 2
        locked = conn.execute(
            "SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)
        ).fetchone()[0]
        if not locked:
            print("STOP: another cutover run holds the lock.", file=sys.stderr)
            return 2
        try:
            run_started = time.monotonic()
            proc = subprocess.run(
                ["alembic", "upgrade", "head"], cwd=args.alembic_dir, check=False
            )
            elapsed = round(time.monotonic() - run_started, 3)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        _emit(
            {
                **plan,
                "applied": proc.returncode == 0,
                "alembic_exit": proc.returncode,
                "migrate_seconds": elapsed,
            },
            None,
        )
        log_timing(
            args.timing_log, "migrate", started, exit=proc.returncode, steps=len(steps)
        )
        return 0 if proc.returncode == 0 else 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
