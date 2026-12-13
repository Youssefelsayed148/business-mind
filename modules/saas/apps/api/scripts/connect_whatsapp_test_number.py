"""Connect Meta's WhatsApp test number to one organization.

Embedded Signup cannot onboard a test number, so this takes the temporary access token
from the app's "WhatsApp > API Setup" page. The token is typed at a hidden prompt; it is
never accepted as an argument or printed, and is stored encrypted like any other. The same
checks as the normal connect apply: the token must belong to this app, the number must be
on that WhatsApp account, and the plan's channel limit holds.

    python -m scripts.connect_whatsapp_test_number \\
        --tenant <organization id> --actor <your sign-in email> \\
        --waba-id <WhatsApp Business Account ID> --phone-number-id <Phone number ID>

Run it again with a new token when the old one expires.
"""

import argparse
import getpass
import sys
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.tenancy import TenantContext
from app.db.models import Tenant, User
from app.db.session import create_db_engine, session_factory
from app.meta.graph import GraphError
from app.meta.whatsapp.router import AccountOut, save_connection, verify_assets

TEMPORARY_TOKEN_HOURS = 24


def connect(
    db: Session,
    settings: Settings,
    *,
    tenant_id: UUID,
    actor_email: str,
    waba_id: str,
    phone_number_id: str,
    token: str,
) -> AccountOut:
    if not settings.meta_native_enabled:
        raise ValueError("META_NATIVE_ENABLED is off.")
    if not (waba_id.isdigit() and phone_number_id.isdigit()):
        raise ValueError("The account ID and the phone number ID are digits only.")
    if not token:
        raise ValueError("No token was entered.")
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ValueError("No organization has that ID.")
    actor = db.scalar(select(User).where(User.email == actor_email.strip().lower()))
    if actor is None:
        raise ValueError("No user has that email.")
    debug, metadata = verify_assets(settings, token, waba_id, phone_number_id)
    # Meta answers 0 for a token that never expires (a permanent system-user token).
    expires = debug.get("expires_at")
    if expires == 0:
        expires_at = None
    elif isinstance(expires, int) and expires > 0:
        expires_at = datetime.fromtimestamp(expires, UTC)
    else:
        expires_at = datetime.now(UTC) + timedelta(hours=TEMPORARY_TOKEN_HOURS)
    context = TenantContext(db=db, user=actor, tenant=tenant, membership=None, settings=settings)
    return save_connection(
        context,
        settings,
        phone_number_id=phone_number_id,
        waba_id=waba_id,
        bot_id=None,
        token=token,
        expires_at=expires_at,
        debug=debug,
        metadata=metadata,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--tenant", required=True, type=UUID)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--waba-id", required=True)
    parser.add_argument("--phone-number-id", required=True)
    args = parser.parse_args(argv)
    if not sys.stdin.isatty():
        print("Run from an interactive terminal (docker exec -it), so the token stays hidden.")
        return 1
    token = getpass.getpass("Temporary access token (hidden): ").strip()
    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        with session_factory(engine)() as db:
            account = connect(
                db,
                settings,
                tenant_id=args.tenant,
                actor_email=args.actor,
                waba_id=args.waba_id,
                phone_number_id=args.phone_number_id,
                token=token,
            )
        print(f"Connected: {account.display_name}")
        return 0
    except ValueError as error:
        print(f"Not connected: {error}")
    except ApiError as error:
        print(f"Not connected: {error.message}")
    except GraphError as exc:
        print(f"Not connected: Meta refused (HTTP {exc.status_code}, code {exc.meta_code}).")
    finally:
        engine.dispose()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
