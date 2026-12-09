"""D7 data migration: copy Many's Meta data into Business Mind's native tables.

Rehearse on restored copies only (docs/cutover/D7-DATA-MIGRATION.md). A dry run is the default
and writes nothing (the whole run happens in one transaction that is rolled back). `--apply`
commits; a second `--apply` writes 0 rows.

    python -m scripts.meta_data_migration --tenant-map map.json            # dry run
    python -m scripts.meta_data_migration --tenant-map map.json --apply
    python -m scripts.meta_data_migration --many-url MANY_DATABASE_URL \
        --target-url DATABASE_URL --tenant-map map.json --verify-token-keys --report-json out.json

`--many-url` and `--target-url` take the NAME of an environment variable (defaults
MANY_DATABASE_URL and DATABASE_URL). A literal URL is accepted but discouraged (it shows in the
process list). Only host and database names are printed, never a URL, password or token.
Both database names must end in `_test` unless `--i-have-owner-approval` is given, which the
runbook allows only on a restored copy. Never calls Meta or Many's API.
"""

import argparse
import json
import os
from pathlib import Path

from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import sqlalchemy_url
from app.meta.migration import (
    MigrationRefused,
    MigrationResult,
    guard_database,
    load_tenant_map,
    migrate,
)

TOKEN_KEYS_ENV = "META_TOKEN_ENCRYPTION_KEYS"


def resolve_url(value: str, role: str) -> str:
    if "://" in value:
        print(f"Warning: the {role} URL was given on the command line; prefer an env var name.")
        return value
    url = os.environ.get(value, "")
    if not url:
        raise ValueError(f"Environment variable {value} (the {role} database URL) is not set.")
    return url


def print_report(result: MigrationResult) -> None:
    print(f"Source Many head: {result.source_head or 'unknown'}")
    print(f"Many workspaces not in the tenant map (not read): {result.unmapped_workspaces}")
    header = (
        f"{'source -> target':<62} {'src':>7} {'scope':>7} {'plan':>7} {'ins':>6} {'upd':>6} "
        f"{'same':>6} {'link':>6} {'target':>7}  checksum"
    )
    print(header)
    for t in result.tables:
        digest = f"{t.target_checksum:064x}"[:16]
        print(
            f"{t.label[:62]:<62} {t.source_total:>7} {t.source_in_scope:>7} {t.planned:>7} "
            f"{t.inserted:>6} {t.updated:>6} {t.unchanged:>6} {t.linked_existing:>6} "
            f"{t.target_present:>7}  {'OK' if t.checksum_ok else 'MISMATCH'} {digest}"
        )
        for reason, count in sorted(t.skipped.items()):
            print(f"    skipped {reason}: {count}")
    if result.credentials_checked is not None:
        print(
            f"Credentials decryptable with {TOKEN_KEYS_ENV}: "
            f"{result.credentials_decryptable}/{result.credentials_checked}"
        )
    for note in result.notes:
        print(f"Note: {note}")
    verb = "Written" if result.applied else "Would write (dry run, rolled back)"
    print(f"{verb}: {result.written} row(s). Checksums: {'OK' if result.ok else 'MISMATCH'}.")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--many-url", default="MANY_DATABASE_URL", help="env var NAME (default)")
    root.add_argument("--target-url", default="DATABASE_URL", help="env var NAME (default)")
    root.add_argument("--tenant-map", required=True, help="JSON: Many workspace -> BM tenant")
    mode = root.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="default")
    mode.add_argument("--apply", action="store_true")
    root.add_argument(
        "--verify-token-keys",
        action="store_true",
        help=f"count copied tokens that decrypt with {TOKEN_KEYS_ENV}",
    )
    root.add_argument("--report-json", help="write the counts/checksums report here")
    root.add_argument(
        "--i-have-owner-approval",
        action="store_true",
        help="allow database names without _test (restored copy only)",
    )
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        many_url = resolve_url(args.many_url, "Many")
        target_url = resolve_url(args.target_url, "target")
        approval = bool(args.i_have_owner_approval)
        many_host, many_name = guard_database(many_url, owner_approval=approval, role="Many")
        host, name = guard_database(target_url, owner_approval=approval, role="target")
        if (many_host, many_name) == (host, name):
            raise ValueError("The Many and target databases are the same database.")
        tenant_map = load_tenant_map(json.loads(Path(args.tenant_map).read_text("utf-8")))
    except (ValueError, OSError, MigrationRefused) as error:
        print(f"Refused: {error}")
        return 2
    if approval:
        print("Owner approval given: run only on a restored copy (D7 runbook).")
    print(f"Many database {many_host}/{many_name} (read only)")
    print(f"Target database {host}/{name} ({'APPLY' if args.apply else 'dry run'})")
    keys_raw = os.environ.get(TOKEN_KEYS_ENV) if args.verify_token_keys else None
    if args.verify_token_keys and not keys_raw:
        print(f"Refused: --verify-token-keys needs {TOKEN_KEYS_ENV} to be set.")
        return 2
    source_engine = create_engine(sqlalchemy_url(many_url))
    target_engine = create_engine(sqlalchemy_url(target_url))
    try:
        with source_engine.connect() as source, target_engine.connect() as target:
            result = migrate(
                source,
                target,
                tenant_map,
                apply=bool(args.apply),
                verify_token_keys=bool(args.verify_token_keys),
                token_keys=SecretStr(keys_raw) if keys_raw else None,
            )
    except MigrationRefused as error:
        print(f"Refused: {error}")
        return 2
    except SQLAlchemyError as error:
        # Only the error class: driver messages can echo connection details.
        print(f"Migration failed ({type(error).__name__}); nothing was committed.")
        return 1
    finally:
        source_engine.dispose()
        target_engine.dispose()
    print_report(result)
    if args.report_json:
        Path(args.report_json).write_text(json.dumps(result.as_dict(), indent=2), "utf-8")
        print(f"Report written to {args.report_json}")
    return 0 if result.ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
