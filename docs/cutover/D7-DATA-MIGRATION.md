# D7: Many data migration (rehearsal runbook)

Status: **DRAFT. Built and tested on throwaway databases only. NEVER run against a live system.**
Running it for real (or on any database whose name does not end in `_test`) needs the owner, a
restored copy and the flag `--i-have-owner-approval`. Code: `modules/saas/apps/api/app/meta/migration/`,
CLI `modules/saas/apps/api/scripts/meta_data_migration.py`, tests
`modules/saas/apps/api/tests/test_meta_data_migration.py`.

## What it does

Reads Many's database (read only, one `REPEATABLE READ, READ ONLY` snapshot) and writes Business
Mind's native Meta tables for the workspaces in the tenant map. Never calls Meta, Many's API or
any network service.

| Many | Business Mind |
|---|---|
| `whatsapp_accounts`, `facebook_pages`, `instagram_accounts` | `channel_connections` (reused when the delegated bridge already has one; else new `native` + `paused`, `revoked` when Many says disconnected) and `meta_channel_accounts` (Many settings in `settings`, plus `many_account_id`) |
| `whatsapp_tokens`, `facebook_tokens`, `meta_tokens` | `channel_credentials`: Many's Fernet ciphertext copied as is (D0 decision 2), best token per account (active first, newest) |
| `leads` | `contacts` + `contact_identities` (bridge identities reused) |
| `whatsapp_contacts`, `whatsapp_consent_events` | `whatsapp_consent`, `whatsapp_consent_events` (append only) |
| `whatsapp_templates`, `whatsapp_qr_codes` | same names |
| `whatsapp_campaigns`, `whatsapp_campaign_recipients` | same names; running/scheduled campaigns arrive `paused` (`paused_reason = migration`), `sending` recipients arrive `failed` with `migrated_in_flight` so nothing is sent twice |
| `campaigns` (+keywords), `facebook_campaigns` (+keywords) | `comment_campaigns`, `comment_campaign_keywords` |
| `conversations`, `messages` | `conversations`, `messages` (bridge conversations reused; messages the bridge already stored are matched by provider id) |
| `audit_logs` | `audit_events` (`many.<action>`, append only; rows not tied to a mapped workspace are skipped) |

Not migrated (reported or by design): `channel_comments`, cooldowns, automation logs, webhook
events, Meta authorizations and data-deletion requests, erasure jobs, messages without a
conversation (counted `no_conversation`), Many campaign AI fields. Users and memberships come from
`scripts/identity_migrate.py` first (actors map through `users.legacy_many_user_id`).

Ids are deterministic (`uuid5` of the Many id), every write is an upsert, so a re-run is safe and
writes 0 rows when nothing changed. The whole target run is one transaction under an advisory
lock: a dry run rolls back, `--apply` commits.

Safety rules: a connection that is already `native`, or an own connection that was activated
(not `paused`/`revoked`), is never touched (`connection_already_native`, `connection_live`); an
asset that another live account already claims is skipped (`asset_claimed_elsewhere`, D0
decision 3); the tenant map must agree with `tenants.many_workspace_id`.

## Rehearsal on restored copies

1. Restore Many's and Business Mind's backups into two databases whose names end in `_test`
   (for example `many_rehearsal_test`, `bm_rehearsal_test`). Business Mind must be at the D1a
   migration head; run `scripts/identity_migrate.py` first.
2. Put the URLs in environment variables (never on the command line, never in chat):
   `MANY_DATABASE_URL`, `DATABASE_URL`.
3. Tenant map (the same format as `identity_migrate.py map-apply`):
   `[{"workspace_id": "<many workspace uuid>", "tenant_id": "<bm tenant uuid>"}]`. One line per
   workspace; a workspace not listed is not read.
4. Token key (D0 decision 2): add Many's `TOKEN_ENCRYPTION_KEY` to
   `META_TOKEN_ENCRYPTION_KEYS` in the target's environment (key list, newest first).
5. From `modules/saas/apps/api`:

```
python -m scripts.meta_data_migration --tenant-map map.json --verify-token-keys            # dry run
python -m scripts.meta_data_migration --tenant-map map.json --verify-token-keys --apply \
    --report-json d7-report.json
python -m scripts.meta_data_migration --tenant-map map.json --apply                         # must say Written: 0
```

Exit codes: 0 ok, 2 refused (guard, map, lock), 1 database error (nothing committed; only the
error class is printed), 3 checksum mismatch.

## Reading the report

One line per source -> target pair: `src` all source rows, `scope` rows in mapped workspaces,
`plan` rows the tool wants in the target, `ins`/`upd`/`same` what happened, `link` rows reused
from the bridge, `target` rows found afterwards, then `OK`/`MISMATCH` and the first 16 hex digits
of the order-independent checksum. `skipped <reason>: n` explains every row not written.
`Credentials decryptable ...: n/m` must be `m/m`. Pass = every line `OK`, a second `--apply`
writes 0 rows, unmapped workspace count as expected. Keep the JSON report as evidence (counts
only, no tokens, no URLs).

## Running for real

Only the owner decides, on a restored copy first, then in the cutover window of
`RUNBOOK-COMMON.md` with the channel's intake stopped. `--i-have-owner-approval` lifts the `_test`
name check; nothing else changes. Native connections stay `paused` until D6
(`scripts/meta_cutover.py`) switches a channel.
