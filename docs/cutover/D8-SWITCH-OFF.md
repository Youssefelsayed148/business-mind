# D8: switching Many off (runbook draft)

Status: **DRAFT, PARTLY BUILT. Branch `claude/d8-switch-off-2026-12-10` only. Do not merge or deploy
before D6 (cutover) and D7 (data migration) have run for real and the owner says go.**

## Order (each step needs the owner)

1. D6 cutover done for every channel; every connection is `native`; no `delegated` rows left active.
2. D7 migration done on a restored copy, then live; reconciliation counts signed off.
3. Deploy this branch (Business Mind without the Many bridge).
4. Remove the Many services from compose (step not yet built, see below).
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

## Not built yet (remaining D8 work)

- Web (`modules/saas/apps/web`): `lib/many.ts`, `lib/use-many.ts`, `lib/many-channels`, `lib/many-facebook`,
  `lib/many-instagram`, `lib/many-staff`, the `platform/many` page, the platform Instagram pages and the
  Many fallbacks in the tenant WhatsApp, Facebook, channels and automations pages. Until this is done
  the web still calls the removed bridge routes on this branch.
- Compose: the `many-*` services and `x-many-*` anchors in `docker-compose.unified*.yml`.
- Many side (`backend/`): delegation, SaaS-message and SSO routes, `saas_*` services. Some sit next
  to the frozen Instagram files; any edit there needs the owner first (CLAUDE.md rule 3).

## Rollback

Before step 4: redeploy the previous Business Mind image (bridge back) and flip connections back to
`delegated` with the D6 tool. After step 6 there is no rollback to Many.
