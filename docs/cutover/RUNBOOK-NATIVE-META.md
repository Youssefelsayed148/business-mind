# Runbook: move a channel from Many to native Business Mind (Phase D, D6) - DRAFT, NOT RUN

Status: tooling built and tested on a branch with throwaway databases only (`tests/test_meta_cutover.py`). Nothing here has been run on staging or live. Every step on a real system needs the owner. The older Phase 7 sheets (`RUNBOOK-COMMON.md`, `RUNBOOK-WHATSAPP.md`, `RUNBOOK-FACEBOOK.md`, `RUNBOOK-INSTAGRAM.md`) still apply for the window, the people present (Q8), the notice (Q5) and the watch periods (Q4: WhatsApp 72 h, Facebook 72 h, Instagram 7 days).

## 1. What moves, and how it rolls back
- One `channel_connections` row is either `delegated` (Many does the Meta work, today) or `native` (Business Mind does it). The switch is per connection: `scripts/meta_cutover.py` (service in `app/meta/cutover.py`).
- Order: every WhatsApp number, then Facebook Pages, then Instagram last (`cutover_status` lists connections in this order).
- Rollback: `meta_cutover rollback` sets the mode back to `delegated`. It works only for connections that still hold their Many delegation fields (`many_base_url`, signing secret); the switch never clears them. A connection created natively in Business Mind has no Many side and cannot roll back.
- Every switch and rollback writes an audit event (`meta_cutover.switched_native`, `meta_cutover.rolled_back`) with the operator name and, for a rollback, the reason.

## 2. Before the window (per connection)
1. The D7 import has run for this account (dry run, then real run, report checked): a `meta_channel_accounts` row is linked to the connection and its token is stored in `channel_credentials` (Many's key is in `META_TOKEN_ENCRYPTION_KEYS`, D0 decision 2).
2. `META_NATIVE_ENABLED=true` on the Business Mind API and worker (owner change on the server).
3. A fresh database backup is taken and verified (`docs/backup-and-restore.md`).
4. Run the read-only checklist and keep the output with the window notes:
   `python -m scripts.meta_cutover check --connection <id> --backup-confirmed`
   Every line must be `OK`: flag, backup, mode (delegated), status (active), health (not unhealthy), sender (native sender registered), account (connected Meta account of the right platform), token (present, decrypts, not expired), rollback (Many fields kept).

## 3. In the window (per channel)
1. Meta app dashboard (owner): point the webhook object for this channel at `https://<API host>/api/meta/webhook` (verify token = `META_WEBHOOK_VERIFY_TOKEN`), and the OAuth redirect and compliance callbacks at the Business Mind URLs (`/api/meta/...`). If Meta cannot split the objects of one app, the per-connection mode is the switch and the callback moves once for the whole app (see `docs/CUTOVER-DESIGN.md` section 2a).
2. Many (owner): turn delegation off for the account (`docs/saas-delegation/CANARY.md`), so Many stops replying for it.
3. Switch: `python -m scripts.meta_cutover switch --connection <id> --backup-confirmed --operator <name>` (dry run, prints the checklist), then the same with `--confirm`.
4. Many may still forward events it received before step 1 (its forward sweep runs every minute). Business Mind keeps accepting those Many-signed events for the connection: they are messages Meta delivered to Many, not duplicates of native deliveries, and dropping them would lose messages (Q3). Replies to them leave through the native sender because the connection is now native.

## 4. Watch (Q4 periods)
- Webhook deliveries: `meta_webhook_deliveries` with status failed or unrouted (an unrouted event for the moved asset means the connection is not native or not active).
- Outbound: failed native sends (messages with a failed delivery state), WhatsApp quality rating and messaging limit in the Meta dashboard before and after.
- Scheduler: `scheduled_tasks` rows run once (health poll, template sync, reaper, roll-up, token refresh); no lag.
- Inbox: new conversations arrive and the bot answers; an agent reply is delivered.

## 5. Rollback rungs
1. `python -m scripts.meta_cutover rollback --connection <id> --operator <name> --reason "<why>" --confirm`, then turn Many's delegation back on for the account.
2. Point the Meta webhook object back at Many's `/webhooks/meta`. Meta redelivers failed webhooks only inside its retry window.

## 6. Not covered by the tool
Meta dashboard changes, Many delegation changes, DNS, and the server flag are manual owner steps. The tool never calls Meta or Many.
