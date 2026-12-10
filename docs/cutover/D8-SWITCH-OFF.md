# D8: switching Many off (runbook draft)

Status: **DRAFT, PARTLY BUILT. Branch `claude/d8-switch-off-2026-12-10` only. Do not merge or deploy
before D6 (cutover) and D7 (data migration) have run for real and the owner says go.**

## Order (each step needs the owner)

1. D6 cutover done for every channel; every connection is `native`; no `delegated` rows left active.
2. D7 migration done on a restored copy, then live; reconciliation counts signed off.
3. Deploy this branch (Business Mind without the Many bridge).
4. Remove the Many services from compose (built on this branch for `docker-compose.unified*.yml`,
   `nginx/unified.conf` and the ops scripts; what is left is listed below).
5. Keep Many's database and containers idle, read only, for 2 to 4 weeks.
6. Archive Many's database dump; rotate every secret Many held (Meta app secret, tokens,
   `CHANNEL_*` signing secrets, Many DB password).

## Built on the branch (API, `modules/saas/apps/api`)

Removed (list from `docs/D0-INVENTORY.md` section 6):
- `app/identity/many_proxy.py`, `many_router.py`, `many_routes.py`, `identity/sso.py` and the Many SSO hooks in `identity/router.py` and `mfa.py`.
- `app/assistant/many.py` (its non-Many automation helpers moved to `assistant/automations.py`).
- `app/channels/signing.py`; Many signed delivery in `channels/outbound.py`; Many health pull in `channels/health.py`; Many delegation routes in `channels/router.py` (historic delegated rows stay readable).
- `app/linking/fetch.py` and the many-channel-claims routes; Many parts of `linking/erasure.py` and `linking/audit_view.py`.
- Many settings in `app/core/config.py`; Many jobs in `app/worker/__main__.py` and `jobs/runner.py`.
- `channels/events.py` keeps only the payload validators that `app/meta/delivery.py` reuses.
- Tests for removed code deleted: `test_channel_auto_delegate.py`, `test_many_proxy.py`, `test_many_public_optin.py`, `tests/fakes/fake_many.py`; 21 other test files rewritten to native fixtures (`tests/linking_helpers.py`).

Kept: `channels/inbound.py` storage, `contact_identities`, the inbox, customer erasure, and
`tests/meta_migration_many.py` (D7 needs Many's schema).

## Built on the branch (web, `modules/saas/apps/web`)

Removed: `lib/many.ts`, `lib/use-many.ts`, `lib/many-channels/`, `lib/many-facebook/`, `lib/many-instagram/`,
`lib/many-staff/`, `NativeOrMany` (and its export in `lib/meta/components/index.ts`), the
`app/platform/many` page, `app/channels-screen-many.css`, `app/instagram-screen.css`, and in
`lib/api.ts` the calls to the removed bridge routes (create connection, rotate secret, delegation,
check health). `lib/many-channels/meta-sdk.ts` moved unchanged to `lib/meta/meta-sdk.ts`. The page
loader and failure mapping that native pages still use moved to `lib/use-page-data.ts` and
`lib/page-failure.ts` (same behaviour, Many-free names).

Pages now native only (the Many branch is gone; with `META_NATIVE_ENABLED` off each shows the native
"not available" state, never Many):
- Staff: `/platform/leads`, `/platform/logs`, `/platform/messages`, `/platform/instagram/conversations`,
  `/platform/instagram/accounts`, `/platform/instagram/campaigns`, `.../campaigns/new` (shows the
  native automations list), `.../campaigns/[id]` and `.../[id]/stats`.
- Clients: `/app/{tenant}/channels`, `/facebook/pages`, `/facebook/campaigns` (always points to
  Automations), `/automations`, `/whatsapp/*` (frame, contacts, templates, QR codes, campaigns,
  campaign detail, new campaign, health), and the public `/opt-in/{token}` (native endpoint only).

Removed page and menu entries:
- `/platform/many` (menu "Channels overview" in group "Many (staff)"). The native Channels overview
  it showed moved to the new `/platform/channels-overview`; the menu group is now "Channels (staff)";
  the old `/overview` redirect points there.
- No other page was removed: every other Many page had a native counterpart.

Behaviour changes for staff or clients:
- Staff Channels (`/platform/channels`): no create connection, rotate secret, "Check now" or
  "Connect to SaaS" (their API routes are gone); pause, resume, revoke and the AI switch stay.
- WhatsApp: the paused banner links to native campaigns ("Open campaigns"); Many's "Resume with
  note" dialog is gone. The QR codes keyword link always opens Channels.
- Opt-in: an old Many opt-in link is no longer forwarded to Many; the native endpoint answers it as
  "not valid any more".
- Automations: no Many unified or legacy lists and no staff links on the client page.
- Facebook pages: the read-only Many list is gone. Facebook campaigns: always the pointer.
- Staff logs: Many's log grouping and the "Combined audit trail" link are gone (the audit trail stays in
  the header menu and the signups page).
- Flag off: pages show "not available" instead of the Many view.

Tests: Many-only specs and units deleted (`phase4c-whatsapp`, `phase4d-instagram` spec and unit,
`phase4d-staff` spec and unit, `phase4f-walk`, `w3-meta-channels` with `playwright.w3.config.ts`,
`w4-automations` with `playwright.w4.config.ts`, `channels`, `channel-insights`); the meta-* specs,
`phase4b-shell`, `phase4c-channels`, `phase4c-optin`, `phase5de-overview-audit` and the
`phase4b`/`phase4c-channels` units rewritten to native behaviour. `tests/meta-fixtures.ts` answers 404
on native routes when the flag is off, as the API does.

## Built on the branch (compose, `docker-compose.unified*.yml`)

- Base: `x-many-image`, `x-many-env`, `many-migrate`, `many-api`, `many-worker`, `many-beat`,
  `many-dashboard` removed; `MANY_PROXY_ENABLED`, `MANY_API_BASE_URL` and
  `CHANNEL_INTERNAL_ALLOWED_HOSTS: many-api` removed from the SaaS env; nginx no longer waits for
  Many services.
- Prod overlay: the Many service overrides and `MANY_API_BASE_URL` removed.
- e2e overlay: `x-many-e2e-env`, the Many services, `many-seed` and the Many webhook `driver` removed;
  `pki`, `mock-meta` and `nginx-checks` now run on the Business Mind API image.
- Kept on purpose: `pg15` (Many's database, with `MANY_DB_PASSWORD`) for the read-only window, D7 and
  `scripts/ops/backup_all.sh`; `redis` (now unused, remove after the window); `MANY_HOST` on nginx
  (the nginx template still needs it).

## Built on the branch (ops scripts, `scripts/`, `e2e/phase2/check_nginx.py`)

- `scripts/staging/preflight.sh` + `common.sh`: only `.env.saas` is required; a left-over `.env.many`
  is ignored with a NOTE (never read or printed). Many-only names (`JWT_SECRET`, `APP_SECRET_KEY`,
  `TOKEN_ENCRYPTION_KEY`, `META_APP_SECRET`, `FACEBOOK_APP_SECRET`, `OPENAI_API_KEY`,
  `SSO_PUBLIC_KEYS`; the SaaS config reads none of them) are still refused in `.env.saas` and
  `.env.unified`. Fixed: `META_WEBHOOK_VERIFY_TOKEN` was listed as Many-only, so preflight would have
  failed a correct `.env.saas` (the native engine reads it there). PKI check: no `many-api.pem/.key`.
  Flag loop: `MANY_PROXY_ENABLED` and `SSO_ASSERTION_ENABLED` dropped (nothing reads them);
  `SSO_ISSUER_ENABLED` kept because `docker-compose.unified.yml` still passes it (the API itself no
  longer reads it).
- `scripts/tls/make_internal_pki.sh` issues `saas-api` only; `check_internal_pki.sh` checks `saas-api`
  only. `nginx/upstream/tls/upstream-tls.conf` names no `many-api`.
- `scripts/staging/check_outside.py`: `--many` is the retired host: `/` must answer 301 to
  `https://<saas-web>/`, and `/webhooks/meta` must be forwarded (not 404, not 5xx, not the redirect).
  The Many SSO-exchange, `/api/saas`, `/saas` deny checks and Many `/health` are gone; the SaaS
  `/api/channels` denies and SaaS API `/ready` stay.
- `scripts/dev-up.sh`: the "Up." line names the retired host; `test` runs the nginx edge checks only
  and says that the Many/SaaS phase-2 webhook cases (the `driver`) were retired in D8.
- `e2e/phase2/check_nginx.py` (still the e2e `nginx-checks` service): Many-host checks replaced by the
  retired-host behaviour (old Many routes, in several spellings, answer 301 to the SaaS web root;
  `/webhooks/meta` reaches the SaaS API's JSON answer). Not run (needs Docker).
- Tests rewritten to D8: `scripts/test_secret_split.py`, `test_proxied_mode.py`, `test_image_pins.py`
  (Dockerfiles now read from the rendered config: only the two Business Mind images),
  `test_preflight_keys.py`, `test_edge_tls.py`, `staging/test_check_outside.py`.
  `scripts/test_many_proxy_allowlist.py` deleted: the SaaS module it loaded (`identity/many_routes.py`)
  no longer exists.
- Left on purpose (they read Many's data for migration, backup, restore and cutover):
  `scripts/identity_migrate.py`, `scripts/ops/backup_all.sh`, `scripts/ops/restore_drill.sh`,
  `scripts/cutover/*`, `scripts/rehearse_*`, `scripts/canary_preflight.py`.

## Not built yet (remaining D8 work)

- nginx healthcheck (to check): compose probes `http://127.0.0.1/health`; that Host matches no
  `server_name`, so it lands on the default server, which is now the retired Many host and answers 301
  to the SaaS web host. In dev and proxied mode the probe then follows the redirect, so nginx may never
  turn healthy (and `dev-up.sh` and `nginx-checks` wait for it). Direct TLS mode is not affected
  (`redirect.conf.template` answers `/health` on port 80). Not changed here; needs a decision on
  nginx (for example a `location = /health` on the retired host).
- Docs and examples still describe `.env.many`: `.env.many.staging.example`,
  `docs/staging/6B-staging-stack.md`, `docs/staging/META-TEST-APP.md`, `docs/staging/VPS-HANDOVER.md`.
  `.env.saas.staging.example` names none of the native Meta settings (`META_WEBHOOK_VERIFY_TOKEN`,
  `META_APP_SECRETS`, `META_TOKEN_ENCRYPTION_KEYS`, ...) and still names `CHANNEL_AUTO_DELEGATE_ENABLED`
  and `CHANNEL_SAAS_PUBLIC_URL`; `.env.staging.example` still names `MANY_API_BASE_URL`,
  `MANY_PROXY_ENABLED`, `SSO_ASSERTION_ENABLED`.
- Compose: `SSO_ISSUER_ENABLED` is still passed to the SaaS services but no longer read; `redis` is
  unused (remove after the read-only window).
- Many side (`backend/`): delegation, SaaS-message and SSO routes, `saas_*` services. Some sit next
  to the frozen Instagram files; any edit there needs the owner first (CLAUDE.md rule 3).

## Rollback

Before step 4: redeploy the previous Business Mind image (bridge back) and flip connections back to
`delegated` with the D6 tool. After step 6 there is no rollback to Many.
