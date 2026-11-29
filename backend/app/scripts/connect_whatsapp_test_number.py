"""Connect a Meta-provided WhatsApp TEST number to a workspace (operator tool).

Embedded Signup cannot onboard the free test number that Meta creates for an
app (it lives in a Meta-created test WABA and comes with a System User token,
not a signup code). This script runs the same verification the dashboard
connect callback does, but starting from that token:

  debug_token (token must belong to OUR app) -> WABA + phone grant check ->
  subscribe app to the WABA -> read the number's metadata -> upsert the
  WhatsappAccount, store the encrypted token, save the verified grant.

The token is read from the environment variable WHATSAPP_TEST_TOKEN, never from
argv, and is never printed. Nothing is written without --apply.

    WHATSAPP_TEST_TOKEN=... python -m app.scripts.connect_whatsapp_test_number \
        --workspace-id <uuid> --waba-id <id> --phone-number-id <id> [--apply]
"""

import argparse
import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone

from app.db.session import SessionLocal
from app.integrations.meta.errors import MetaAPIError
from app.integrations.meta.facebook_oauth import verify_user_access_token
from app.integrations.meta.whatsapp_oauth import (
    fetch_phone_number_metadata,
    fetch_waba_grant,
    subscribe_app_to_waba,
)
from app.models.whatsapp_account import WhatsappAccount
from app.models.workspace import Workspace
from app.services.audit_service import write_audit_log
from app.services.meta_grant_identity import MetaGrantIdentity, save_grant
from app.services.whatsapp_token_service import store_encrypted_token

TOKEN_ENV = "WHATSAPP_TEST_TOKEN"


class ConnectError(Exception):
    pass


async def verify_with_meta(token: str, waba_id: str, phone_number_id: str, *, subscribe: bool):
    """Provider-side checks. Raises ConnectError with a safe message."""
    try:
        debug = await verify_user_access_token(token)
        waba, numbers = await fetch_waba_grant(token, waba_id)
        identity = MetaGrantIdentity.whatsapp(debug, waba, numbers, phone_number_id)
        if dict(identity.provider_context)["waba_id"] != waba_id:
            raise ValueError("WABA grant mismatch")
        metadata = await fetch_phone_number_metadata(token, phone_number_id)
        if str(metadata.get("id")) != phone_number_id:
            raise ValueError("phone grant mismatch")
        if subscribe:
            await subscribe_app_to_waba(token, waba_id)
    except ValueError as exc:
        raise ConnectError(f"Provider grant could not be verified: {exc}") from None
    except MetaAPIError as exc:
        raise ConnectError(f"Meta rejected the request: {exc}") from None
    return debug, identity, metadata


def _expiry(debug: dict) -> datetime | None:
    raw = debug.get("expires_at")
    # System User tokens report 0 (never expires); store that as no expiry.
    return datetime.fromtimestamp(raw, tz=timezone.utc) if isinstance(raw, int) and raw > 0 else None


def upsert_account(db, workspace_id: uuid.UUID, token: str, waba_id: str, phone_number_id: str,
                   debug: dict, identity, metadata: dict) -> tuple[WhatsappAccount, bool]:
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise ConnectError("Workspace not found")
    account = (
        db.query(WhatsappAccount)
        .filter(WhatsappAccount.phone_number_id == phone_number_id)
        .with_for_update()
        .first()
    )
    if account is not None and account.workspace_id != workspace_id:
        raise ConnectError("This WhatsApp number is already connected to a different workspace.")
    if account is not None and account.status == "erasure_pending":
        raise ConnectError("Account erasure pending")
    is_new = account is None
    if is_new:
        account = WhatsappAccount(id=uuid.uuid4(), workspace_id=workspace_id, phone_number_id=phone_number_id)
        db.add(account)
    account.whatsapp_business_account_id = waba_id
    account.display_phone_number = metadata.get("display_phone_number")
    account.status = "connected"
    db.flush()
    store_encrypted_token(db, account.id, token, expires_at=_expiry(debug), commit=False)
    save_grant(db, identity, account, phone_number_id)
    write_audit_log(
        db,
        "whatsapp_account_connected" if is_new else "whatsapp_account_reconnected",
        f"WhatsApp test number connected by operator script: {account.display_phone_number or phone_number_id}",
        entity_type="whatsapp_account",
        entity_id=account.id,
        entity_name=account.display_phone_number or phone_number_id,
        metadata={"phone_number_id": phone_number_id, "waba_id": waba_id, "source": "connect_whatsapp_test_number"},
        commit=False,
    )
    db.commit()
    return account, is_new


def run(workspace_id: uuid.UUID, waba_id: str, phone_number_id: str, apply: bool) -> int:
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        print(f"Set {TOKEN_ENV} in the environment (not on the command line).", file=sys.stderr)
        return 2
    try:
        debug, identity, metadata = asyncio.run(verify_with_meta(token, waba_id, phone_number_id, subscribe=apply))
    except ConnectError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    shown = metadata.get("display_phone_number") or "(no display number)"
    print(f"Verified with Meta: number {shown}, token valid for this app.")
    if not apply:
        print("Dry run: nothing written, app NOT subscribed to the WABA. Re-run with --apply.")
        return 0
    db = SessionLocal()
    try:
        account, is_new = upsert_account(db, workspace_id, token, waba_id, phone_number_id, debug, identity, metadata)
        print(f"{'Connected' if is_new else 'Reconnected'}: whatsapp_account id={account.id}")
    except ConnectError as exc:
        db.rollback()
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace-id", required=True, type=uuid.UUID)
    parser.add_argument("--waba-id", required=True)
    parser.add_argument("--phone-number-id", required=True)
    parser.add_argument("--apply", action="store_true", help="write to the database and subscribe the app")
    args = parser.parse_args(argv)
    return run(args.workspace_id, args.waba_id, args.phone_number_id, args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
