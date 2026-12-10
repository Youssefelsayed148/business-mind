"""D6 cutover tool: move one channel connection between Many delegation and native Business Mind.

Run by the operator during a cutover window (docs/cutover/RUNBOOK-NATIVE-META.md). Reads
DATABASE_URL and the META_* settings from the environment; prints ids, modes and check results,
never tokens. `check` and `status` change nothing; `switch` and `rollback` need --confirm.

    python -m scripts.meta_cutover status [--tenant UUID]
    python -m scripts.meta_cutover check --connection UUID --backup-confirmed
    python -m scripts.meta_cutover switch --connection UUID --backup-confirmed \
        --operator NAME --confirm
    python -m scripts.meta_cutover rollback --connection UUID --operator NAME \
        --reason TEXT --confirm

It never calls Meta or Many. The Meta app changes (webhook URL, OAuth redirect) and turning
Many's delegation off for the account are manual steps of the runbook.
"""

import argparse
import os
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings, get_settings
from app.db.session import create_db_engine, session_factory
from app.meta.cutover import (
    Checklist,
    CutoverRefused,
    cutover_status,
    native_checklist,
    rollback_to_delegated,
    switch_to_native,
)
from scripts.create_platform_staff import guard_staff_database


def _print_checklist(checklist: Checklist) -> None:
    print(f"Connection {checklist.connection_id} channel={checklist.channel} mode={checklist.mode}")
    for check in checklist.checks:
        print(f"  [{'OK ' if check.ok else 'NO '}] {check.name}: {check.detail}")
    print("Ready to switch." if checklist.ok else "NOT ready: fix every NO line first.")


def run(db: OrmSession, settings: Settings, args: argparse.Namespace) -> int:
    if args.command == "status":
        tenant = UUID(args.tenant) if args.tenant else None
        rows = cutover_status(db, tenant)
        for row in rows:
            print(
                f"{row.channel:<10} {row.mode:<9} status={row.status:<7} "
                f"health={row.health_status:<9} meta_account={'yes' if row.has_account else 'no '} "
                f"tenant={row.tenant_id} connection={row.connection_id}"
            )
        print(f"{len(rows)} connection(s).")
        return 0
    connection = UUID(args.connection)
    if args.command == "check":
        checklist = native_checklist(
            db, settings, connection, backup_confirmed=args.backup_confirmed
        )
        _print_checklist(checklist)
        return 0 if checklist.ok else 2
    if args.command == "switch":
        checklist = native_checklist(
            db, settings, connection, backup_confirmed=args.backup_confirmed
        )
        _print_checklist(checklist)
        if not args.confirm:
            print("Dry run: nothing changed. Add --confirm to switch.")
            return 0 if checklist.ok else 2
        try:
            switch_to_native(
                db,
                settings,
                connection,
                operator=args.operator,
                backup_confirmed=args.backup_confirmed,
            )
        except CutoverRefused as exc:
            db.rollback()
            print(f"Refused: {exc}")
            return 2
        db.commit()
        print("Switched to native. Watch the metrics listed in the runbook.")
        return 0
    # rollback
    if not args.confirm:
        print("Dry run: nothing changed. Add --confirm to roll back.")
        return 0
    try:
        rollback_to_delegated(db, connection, operator=args.operator, reason=args.reason)
    except CutoverRefused as exc:
        db.rollback()
        print(f"Refused: {exc}")
        return 2
    db.commit()
    print("Rolled back to delegated. Turn Many's delegation back on for this account.")
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="list connections and their mode")
    status.add_argument("--tenant")
    check = commands.add_parser("check", help="run the pre-switch checklist (read-only)")
    check.add_argument("--connection", required=True)
    check.add_argument("--backup-confirmed", action="store_true")
    switch = commands.add_parser("switch", help="delegated -> native")
    switch.add_argument("--connection", required=True)
    switch.add_argument("--backup-confirmed", action="store_true")
    switch.add_argument("--operator", required=True)
    switch.add_argument("--confirm", action="store_true")
    rollback = commands.add_parser("rollback", help="native -> delegated")
    rollback.add_argument("--connection", required=True)
    rollback.add_argument("--operator", required=True)
    rollback.add_argument("--reason", required=True)
    rollback.add_argument("--confirm", action="store_true")
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        database_url = os.environ.get("DATABASE_URL", "")
        host, name = guard_staff_database(
            database_url, os.environ.get("ENVIRONMENT", "development")
        )
        print(f"Database {host}/{name}")
        settings = get_settings()
        engine = create_db_engine(settings)
        try:
            with session_factory(engine)() as db:
                return run(db, settings, args)
        finally:
            engine.dispose()
    except ValueError as error:
        print(str(error))
    except SQLAlchemyError:
        print("Cutover tool failed; check connectivity and that migrations are applied.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
