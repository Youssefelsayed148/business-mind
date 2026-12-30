> Written before ManyOsirisChat was removed. Steps and names that refer to it no longer apply.

# Handover for whoever works on the staging VM

Read first: `docs/staging/6B-shared-vm-caddy.md` (the steps), `docs/staging/META-TEST-APP.md` (the Meta side).
Rules: never print or commit secrets; the live ManyOsirisChat stack and every other service on the VM stay untouched; staging gets NEW values only.

## Order
1. Clock: the VM clock was about 46 s off with no time sync. Do not change the host (owner's rule); adapt the app (`TOTP_PAST_STEPS`, see `6B-shared-vm-caddy.md` step 1).
2. DNS: A records for the three names under `business-mind.theosirislabs.com` (`business-mind`, `api.business-mind`, `many.business-mind`), pointing at the VM.
3. Checkout in `/opt/business-mind`; backups go in `/opt/business-mind/backups` (git-ignored).
4. Env files from the staging examples, modes 600, `.env.saas` and `.env.unified` (D8: no `.env.many`). Generate every secret fresh:
   - Fernet keys (`TOKEN_ENCRYPTION_KEY`, each `CHANNEL_SECRET_ENCRYPTION_KEYS` entry): `openssl rand -base64 32 | tr '+/' '-_'`
   - other secrets, database and Redis passwords (letters and digits for Redis): `openssl rand -hex 32`
   - Meta values come from the owner (secrets typed on the server, not sent in chat).
5. Caddy: one new site file in `/etc/caddy/sites/` from `deploy/caddy/business-mind.caddy`; nginx listens on `127.0.0.1:18080` only.
6. `EDGE_MODE=proxied`; run `scripts/staging/preflight.sh`, then `scripts/staging/deploy.sh`.
7. Verify: SaaS Alembic head `0048_meta_instagram_messaging`, `check_outside.py` exit 0, `https://<MANY_HOST>/health` 200 (answered by nginx on the retired host).
8. Report outputs back (no secrets). Only then does the owner register the Meta webhook
   (native: `https://<API_HOST>/api/meta/webhook`, see `META-TEST-APP.md`, "Native Meta on the SaaS API").

## Check before running anything
- Ports 80 and 443 belong to the existing Caddy; do not start another web server on them.
- Do not change firewall rules, other sites or other containers.
- All identity and data flags stay OFF.
