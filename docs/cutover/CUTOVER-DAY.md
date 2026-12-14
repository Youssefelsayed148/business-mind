# Cutover day: D7 -> D6 -> D8 in one checklist (owner runs it on the server)

Status: **DRAFT. NOT RUN.** Written from the runbooks and tools in this repository; nothing here has
been run against a live system. Every step is the owner's (CLAUDE.md rule 2: no live databases,
Meta tokens or webhooks from a Claude session). `OPEN` marks a value only the owner can supply.
Never paste a secret, URL with a password, or token into chat, git or this file.

Detail lives in the source runbooks; this page fixes the order and the pass line of each step:
`RUNBOOK-COMMON.md` (window, people, rollback ladder), `D7-DATA-MIGRATION.md`,
`RUNBOOK-NATIVE-META.md` (D6), `D8-SWITCH-OFF.md`, and the channel sheets
`RUNBOOK-WHATSAPP.md`, `RUNBOOK-FACEBOOK.md`, `RUNBOOK-INSTAGRAM.md`.

Commands marked `api$` run from `modules/saas/apps/api` with `DATABASE_URL` (and for D7
`MANY_DATABASE_URL`) set in the environment, never on the command line.

## 0. Gate: before any window

| # | Step | Pass |
|---|---|---|
| 0.1 | `main` deployed to the server with **every flag off**; manual test and the one full suite run done on that commit | suite green; commit id written down: OPEN |
| 0.2 | Meta app ready: business verification, App Review for the permissions in `docs/PHASE-D-FINAL-REPORT.md`, Embedded Signup / Facebook Login for Business config ids, Instagram redirect URI registered | Meta dashboard screenshots |
| 0.3 | Server env (by name only, in `.env.saas`): `META_APP_ID`, `META_APP_SECRETS`, `META_WEBHOOK_VERIFY_TOKEN`, `META_PUBLIC_BASE_URL` (https), `META_TOKEN_ENCRYPTION_KEYS` = new key **plus Many's `TOKEN_ENCRYPTION_KEY`** (D0 decision 2), the config ids, `INSTAGRAM_OAUTH_REDIRECT_URI` | `scripts/staging/preflight.sh` prints `PREFLIGHT PASSED` |
| 0.4 | Backups: `scripts/ops/backup_all.sh --target <dir>`, then `scripts/ops/restore_drill.sh --backup <folder>` on a clean machine | both exit 0 |
| 0.5 | Rehearsal on restored copies (names end in `_test`): identity, then D7 (section 1 with the copies) | every D7 line `OK`; second `--apply` writes 0; credentials `m/m` |
| 0.6 | Notice sent 48 h ahead; DNS TTL lowered; second person named (RUNBOOK-COMMON A5, A6, Q8) | sent copy |

## 1. D7: copy Many's data into Business Mind (once, before the first channel)

| # | Step | Pass |
|---|---|---|
| 1.1 | Fresh backup of both databases (0.4 commands) | exit 0 |
| 1.2 | Users and workspaces: `python scripts/identity_migrate.py report` -> owner reviews -> `apply` with the report hash, typed database names and `--yes`; then `map-report` -> `map-apply` with the tenant map; `verify` and `verify-mapping` | verify commands report no problem |
| 1.3 | `api$ python -m scripts.meta_data_migration --tenant-map map.json --verify-token-keys --i-have-owner-approval` (dry run) | every line `OK`, credentials `m/m` |
| 1.4 | Same with `--apply --report-json d7-report.json` | exit 0; keep the JSON (counts only) |
| 1.5 | Same with `--apply` again | `Written: 0` |

After D7 every Many account has a Business Mind connection. Connections Many delegated keep mode
`delegated`; the others arrive `native` + `paused`. Nothing is live yet.

## 2. D6: move each channel (one at a time: WhatsApp numbers, then Facebook Pages, Instagram last)

Turn on `META_NATIVE_ENABLED=true` on the API and worker first (owner change; restart both).
Then, per connection (`api$ python -m scripts.meta_cutover status` lists them in order):

| # | Step | Pass |
|---|---|---|
| 2.1 | `api$ python -m scripts.meta_cutover check --connection <id> --backup-confirmed` | every line `OK` |
| 2.2 | Meta dashboard: webhook for this object -> `https://<SAAS_API_HOST>/api/meta/webhook`, verify token = `META_WEBHOOK_VERIFY_TOKEN`; OAuth redirect and compliance callbacks -> the `/api/meta/...` URLs | Meta shows the callback verified |
| 2.3 | Many: delegation off for the account (`docs/saas-delegation/CANARY.md`) | Many stops replying for it |
| 2.4 | `delegated` connection: `api$ python -m scripts.meta_cutover switch --connection <id> --backup-confirmed --operator <name>` (dry run), then add `--confirm`. `native` + `paused` connection from D7: staff resumes it (Platform -> Channels, or `POST /api/v1/platform/channel-connections/{id}/resume`) | connection `native` + `active`; audit event written |
| 2.5 | One real test message in and one reply out on this channel | seen once by both people |
| 2.6 | Watch for the channel's period (WhatsApp 72 h, Facebook 72 h, Instagram 7 days): failed/unrouted rows in `meta_webhook_deliveries`, failed sends, quality rating, scheduler lag, inbox | owner signs `CONTINUE` or `ROLLBACK` |

Rollback for a channel (owner orders it): `api$ python -m scripts.meta_cutover rollback --connection
<id> --operator <name> --reason "<why>" --confirm`, Many delegation back on, Meta webhook back to
Many's `/webhooks/meta`. Only possible while Many still runs, i.e. before section 3.

## 3. D8: switch Many off (after every channel has signed `CONTINUE`)

| # | Step | Pass |
|---|---|---|
| 3.1 | `api$ python -m scripts.meta_cutover status`: no connection left `delegated` and active | empty list |
| 3.2 | Many's forward sweep has drained (D6 note: Business Mind accepts Many-forwarded events only until D8): stop Many's worker and beat, wait 5 minutes, check Many's forward backlog is 0 (RUNBOOK-COMMON B4 query) | backlog 0 |
| 3.3 | Fresh backup (0.4) | exit 0 |
| 3.4 | Merge PR #84 (D8) into `main`, deploy it: Business Mind without the Many bridge, compose without Many services, nginx with the retired Many host (only `/webhooks/meta` forwarded to the native webhook; every other path redirects to the dashboard) | `scripts/staging/check_outside.py` exit 0; nginx healthy; test message per channel |
| 3.5 | Keep Many's database (`pg15`) idle and read only for 2 to 4 weeks (decision: OPEN length) | backups still include it |
| 3.6 | After that window: archive Many's dump; rotate every secret Many held (old Meta token, Many's Meta app secret if separate, `CHANNEL_*` signing secrets, Many DB password); remove `pg15` and `backend/` in a separate PR with the owner's OK (frozen Instagram files, CLAUDE.md rule 3) | owner signs |

Rollback after 3.4: redeploy the previous `main` commit (with the bridge) and start Many's services
again; the per-channel rollback above then works again. After 3.6 there is no rollback to Many.

## Sign-off (owner fills in)

- D7 applied: OPEN name / date / report file
- Each channel CONTINUE: OPEN channel / name / date
- D8 deployed: OPEN name / date / commit
- Many archived and secrets rotated: OPEN name / date
