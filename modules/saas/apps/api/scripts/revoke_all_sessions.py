"""Revoke every live SaaS session once (Phase 8 prep, G-07).

Run when IDENTITY_V2_ENABLED goes live: sessions created by the old login never checked a second
factor, so everyone signs in again and is asked for it. Reads DATABASE_URL, prints counts only
(never tokens). Without --confirm it only counts; nothing is changed. Uses the same database guard
as create_platform_staff (ENVIRONMENT=production accepts any PostgreSQL database).

    python -m scripts.revoke_all_sessions            # dry run: how many live sessions
    python -m scripts.revoke_all_sessions --confirm  # revoke them
"""

import argparse
import os
from datetime import UTC, datetime

from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings
from app.db.models import Session
from app.db.session import create_db_engine, session_factory
from scripts.create_platform_staff import guard_staff_database


def count_unexpired(db: OrmSession) -> int:
    """Sessions that are not revoked and have not expired: the ones that can still sign in."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(Session)
            .where(Session.revoked_at.is_(None), Session.expires_at > datetime.now(UTC))
        )
        or 0
    )


def count_live(db: OrmSession) -> int:
    """Sessions that are not revoked yet (expired ones included; revoking them is harmless)."""
    return int(
        db.scalar(select(func.count()).select_from(Session).where(Session.revoked_at.is_(None)))
        or 0
    )


def revoke_all(db: OrmSession) -> int:
    """Revoke every session that is not revoked yet; return how many were changed."""
    result = db.execute(
        update(Session).where(Session.revoked_at.is_(None)).values(revoked_at=datetime.now(UTC))
    )
    db.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm", action="store_true", help="really revoke (default: count only)"
    )
    args = parser.parse_args(argv)
    try:
        database_url = os.environ.get("DATABASE_URL", "")
        host, name = guard_staff_database(
            database_url, os.environ.get("ENVIRONMENT", "development")
        )
        settings = Settings.model_construct(database_url=SecretStr(database_url))
        engine = create_db_engine(settings)
        try:
            with session_factory(engine)() as db:
                live = count_live(db)
                print(
                    f"Database {host}/{name}: {live} not-yet-revoked session(s), "
                    f"{count_unexpired(db)} of them unexpired."
                )
                if not args.confirm:
                    print("Dry run: nothing changed. Add --confirm to revoke them.")
                    return 0
                print(f"Revoked {revoke_all(db)} session(s).")
        finally:
            engine.dispose()
        return 0
    except ValueError as error:
        print(str(error))
    except SQLAlchemyError:
        print("Revocation failed; check connectivity and that migrations are applied.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
