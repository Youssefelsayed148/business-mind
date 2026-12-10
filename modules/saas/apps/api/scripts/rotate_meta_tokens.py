"""Re-encrypt every stored Meta token under the newest key (Phase E key-rotation drill).

Put the new key FIRST in META_TOKEN_ENCRYPTION_KEYS and keep the old key after it, then:

    python -m scripts.rotate_meta_tokens            # dry run: counts only, changes nothing
    python -m scripts.rotate_meta_tokens --confirm  # re-encrypts and commits

When the run reports rotated=N failed=0 and a second dry run reports to_rotate=0, the old key
can be removed from the list. Prints counts only: never a token, a key or a ciphertext.

Exit codes: 0 done (or nothing to do), 1 a token could not be decrypted, 2 configuration error.
"""

import argparse
from dataclasses import dataclass

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.core.config import get_settings
from app.db.models.meta import ChannelCredential
from app.db.session import create_db_engine, session_factory
from app.meta.credentials import rotate_credential, token_keys


@dataclass(frozen=True)
class RotationReport:
    total: int
    to_rotate: int
    rotated: int
    failed: int


def rotate_all(db: OrmSession, key_value: object | None, *, apply: bool) -> RotationReport:
    keys = token_keys(key_value)
    total = to_rotate = rotated = failed = 0
    for row in db.scalars(select(ChannelCredential).order_by(ChannelCredential.id)):
        total += 1
        try:
            keys[0].decrypt(row.ciphertext.encode("ascii"))
            continue  # already under the newest key
        except InvalidToken:
            to_rotate += 1
        if not apply:
            continue
        try:
            rotated += int(rotate_credential(row, key_value))
        except ValueError:
            failed += 1
    if apply:
        db.commit()
    return RotationReport(total=total, to_rotate=to_rotate, rotated=rotated, failed=failed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="write the re-encrypted tokens")
    args = parser.parse_args(argv)
    settings = get_settings()
    if settings.meta_token_encryption_keys is None:
        print("META_TOKEN_ENCRYPTION_KEYS is not set.")
        return 2
    try:
        token_keys(settings.meta_token_encryption_keys)
    except ValueError:
        print("META_TOKEN_ENCRYPTION_KEYS is not a valid key list.")
        return 2
    engine = create_db_engine(settings)
    try:
        with session_factory(engine)() as db:
            report = rotate_all(db, settings.meta_token_encryption_keys, apply=args.confirm)
    finally:
        engine.dispose()
    mode = "applied" if args.confirm else "dry run"
    print(
        f"{mode}: total={report.total} to_rotate={report.to_rotate} "
        f"rotated={report.rotated} failed={report.failed}"
    )
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
