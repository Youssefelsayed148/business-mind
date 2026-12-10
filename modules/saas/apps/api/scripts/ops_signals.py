"""Print the Phase E alert signals and exit 1 when any is over its limit.

Read-only; prints counts only (no ids, no content, no secrets). Wire it into the mail alert as
`ALERT_SIGNALS_CMD="python -m scripts.ops_signals"` (run inside the API container, which has
DATABASE_URL); see docs/staging/6D-alerts.md.

    python -m scripts.ops_signals [--max-jobs_pending 1000] [--json]

Exit codes: 0 all within limits, 1 at least one over, 2 configuration or database error.
"""

import argparse
import json
import os

from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.session import create_db_engine, session_factory
from app.meta.ops_signals import DEFAULT_LIMITS, Signal, collect


def render(signals: list[Signal], *, as_json: bool) -> str:
    if as_json:
        return json.dumps(
            {s.name: {"value": s.value, "limit": s.limit, "ok": s.ok} for s in signals},
            sort_keys=True,
        )
    return "\n".join(
        f"[{'OK  ' if s.ok else 'FAIL'}] {s.name}: {s.value:g} (limit {s.limit:g})" for s in signals
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name, value in DEFAULT_LIMITS.items():
        parser.add_argument(f"--max-{name}", type=float, default=value, dest=name)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL is not set.")
        return 2
    limits = {name: getattr(args, name) for name in DEFAULT_LIMITS}
    engine = create_db_engine(Settings.model_construct(database_url=SecretStr(database_url)))
    try:
        with session_factory(engine)() as db:
            signals = collect(db, limits=limits)
    except SQLAlchemyError:
        print("Signals unavailable: database error.")
        return 2
    finally:
        engine.dispose()
    print(render(signals, as_json=args.json))
    return 0 if all(s.ok for s in signals) else 1


if __name__ == "__main__":
    raise SystemExit(main())
