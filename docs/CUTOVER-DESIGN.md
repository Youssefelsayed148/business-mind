# Phase 7, step 7.0: cutover design

Status: **DRAFT for the owner's sign-off. Nothing here is built or run.** Written 2026-11-29 from the code and docs in this repository, after the owner approved `docs/PHASE-7-PLAN.md` "as recommended" (decisions Q1 to Q8 as recommended). The owner has **not yet sent F1 to F8**, so every live fact below is marked `OPEN` and the design is a template that must be re-checked once they arrive. "Read" means read in a file here; nothing was observed on a live system.

## 1. Decisions on record (Phase 7 plan, approved as recommended)

| # | Decision |
|---|---|
| Q1 | Working assumption is **option A, expand in place**; never option C. Final choice after the rehearsal (7A.4 and 7B). |
| Q2 | Production runs on a **new server shaped like staging**. Live servers stay untouched until Phase 8. |
| Q3 | Never drop messages silently. Option A: none lost. Option B: copy back, or the owner accepts a stated loss in writing. |
| Q4 | Watch periods: WhatsApp 72 hours, Facebook 72 hours, Instagram 7 days. |
| Q5 | Quietest hours; 48 hours' notice to organizations; drafts have placeholders. |
| Q6 | Restored copies allowed on staging only with disk encryption, access limited to the owner, deletion within 7 days of the last rehearsal. |
| Q7 | Identity moves staff first, then one pilot organization, then everyone, by flag. |
| Q8 | A second person is present in each window. |

## 2. What the code shows that shapes the design (read)

1. **Many owns the Meta webhook.** One route, `GET/POST /webhooks/meta` (`backend/app/api/routes_webhooks.py`), takes WhatsApp, Messenger and Instagram events, verifies the signature against either app secret and stores the event idempotently (`store_webhook_event` returns "duplicate" for a repeat). The SaaS never receives Meta traffic directly; Many forwards delegated channels to it (`saas_forward_tasks`, sweep every minute). So "switching a channel" means two independent switches:
   - **S1, Meta side:** which host Meta calls. Meta lets each webhook object (Page, Instagram, WhatsApp Business Account) carry its own callback URL in the app dashboard. Whether this deployment uses one Meta app or several, and whether the three objects can be pointed separately, is `OPEN` (F5). If they cannot be split, "one channel at a time" must be done with S2 instead.
   - **S2, Many side:** per-account **delegation on or off** (`docs/saas-delegation/CANARY.md`). Turning delegation off is the existing rollback for the SaaS bot: queued unsent forwards are dropped (A13), already sent ones cannot be recalled, and outbound sends re-check delegation.
2. **Scheduled jobs exist on both sides** (read):
   - Many Celery beat: `sweep_saas_forwards` every minute; `sweep_saas_sends` every 2 min; `sweep_saas_health` every 2 min; `purge_saas_data` 03:30; `sweep_webhook_events` every 5 min; WhatsApp account health every 15 min, template sync hourly, reap sending messages every 5 min, campaign rollup every 5 min; `refresh_expiring_instagram_tokens` 03:30 (Instagram, frozen code).
   - SaaS worker loop (`app/worker/__main__.py`): retention purge and channel health poll scheduling.
   - Two Many stacks (old and new) against **one** database would run every beat job twice. That is the central risk of option A and drives section 5.
3. **Migrations are additive.** Merged heads: Many `0031_sso_link`, SaaS `0038_grant_location_scope`. Live heads are `OPEN` (F2); the chain from them to the merged heads must be proven up, down, up on a restored copy before anything touches a live database.
4. **Encryption keys** must come across unchanged (`TOKEN_ENCRYPTION_KEY` for Many; `CHANNEL_SECRET_ENCRYPTION_KEYS` for the SaaS). Where they live and who can move them is `OPEN` (F7). Loss of a key makes every stored Meta token unreadable and is not recoverable from the database.
5. **Phase 5 link tables and identity flags are off by default.** Cutover does not enable them. They follow section 8.

## 2a. Meta settings read from the ManyOsirisChat docs (not verified live)

Read in `docs/deployment-vps.md`, `README.md`, `docs/meta-app-review-submission.md` and `docs/data-deletion-runbook.md` of the old repository (cloned read-only on 2026-11-29):

1. **Two Meta apps.** The Instagram-Login app (`META_APP_ID`, `META_APP_SECRET`) and the main app (`FACEBOOK_APP_ID`, `FACEBOOK_APP_SECRET`) for Pages and WhatsApp. Webhooks from both land on one route and are accepted if signed by either secret. So Instagram has its own callback, independent of Facebook and WhatsApp: **S1 can be done for Instagram alone.** Facebook and WhatsApp share the main app; whether their two webhook objects can carry different callbacks must still be confirmed in the dashboard.
2. **The public hostname is the key.** Meta also holds, per app, the OAuth redirect (`/meta/connect/callback`), the deauthorize and data-deletion callbacks (`/meta/compliance/...` for both apps), and the privacy and terms URLs, all on the public base (the review docs name `manyosirischat.theosirislabs.com`; unverified live). **If the new platform keeps the same hostname (a DNS change), none of these need editing, but every channel moves at once.** If it uses a new hostname, every one of those URLs must be changed too, or OAuth reconnects and data-deletion callbacks break.
3. **Consequence for "one channel at a time".** With one hostname, per-channel switching must use per-account delegation (S2) while DNS moves once; with new hostnames, S1 per app or object works but the full URL list above must move with it. The owner chooses in the rehearsal sign-off (new question Q10).
4. Webhook fields subscribed in the old setup: `comments`, `messaging_postbacks`, `messages` (Instagram); the new host must have the same subscriptions.

## 2b. The old Many repository has moved on since the import (found 2026-11-29)

Read from a shallow-then-deepened clone of the old ManyOsirisChat `main` (head `1e9ea01`, 2026-11-22), compared with the imported tip `da3ed28` (`docs/IMPORT-NOTES.md`): **32 newer commits**, 90 files in `backend/` and `dashboard/`, +3885 / -787 lines. What they add:
- Two Many migrations: `0031_whatsapp_qr_codes` and `0032_whatsapp_opt_in_welcome`. This repository's Many chain is `0030_meta_account_erasure` then `0031_sso_link`, so a database at the old head `0032_whatsapp_opt_in_welcome` is an **unknown head** for the merged code (the `plan` step of `scripts/cutover/cutover_tool.py` stops on exactly this).
- WhatsApp QR codes and an opt-in welcome message (backend, routes, models, dashboard panel, tests).
- "Tell customers they are talking to AI on the first AI reply" (changes `backend/app/services/ai_service.py` and `backend/app/workers/tasks.py`, shared with the Instagram reply path; the five frozen Instagram files are not changed upstream).
- Meta App Review preparation (policy and legal text, Facebook comment-reply removal), a connect-test-number script, a Facebook PSID identity test, and a large dashboard UI update.

Consequence: whichever Many the owner runs live (very likely the latest `main`), the merged repository does not yet contain it. A catch-up import is needed **before** 7B and any cutover. Not done; plan waiting for the owner's approval. The SaaS repository has not been checked for the same drift (it is not attached to this session).

## 3. Facts still needed (F1 to F8) and what each changes

| # | Fact | Status | Changes in the design if different |
|---|---|---|---|
| F1 | Hosting today (provider, one VPS or two, OS, Docker) | PARTLY ANSWERED 2026-11-29: the new platform runs on the company server, a healthy VM, as Docker containers; specs, OS, ports 80 and 443 reachability, disk encryption and access still OPEN; where old Many and SaaS run today OPEN | Server shape for Q2; whether old and new can share a network |
| F2 | Live Alembic heads | DEFERRED by the owner 2026-11-29; **expected** from the old repository (read 2026-11-29, not the live database): Many `0032_whatsapp_opt_in_welcome`, which is NOT in this repository's chain (see section 2b) ("skip F2 and note it for later"). Still required before 7B and before any live migration; nothing in 7A, 7C or the leads export depends on it | Number of migrations to run; a head not in this repository stops the plan |
| F3 | Database sizes, top row counts | OPEN | Migration time, whether option A's migrations lock tables long enough to matter |
| F4 | SaaS storage volume path and size | OPEN | Whether files are copied (option B) or shared (option A) |
| F5 | Meta objects and their callback URLs | PARTLY ANSWERED 2026-11-29 from the ManyOsirisChat docs (owner said use the same): two Meta apps, one Instagram-Login app (`META_APP_ID`) and one main app (`FACEBOOK_APP_ID`, Page and WhatsApp); every webhook goes to `<public base>/webhooks/meta`; see section 2a. The live dashboard values are still unverified | Whether S1 can be done per channel |
| F6 | Delegated channels, organizations | OPEN | Which accounts get delegation toggled; pilot organization choice |
| F7 | Where keys live, who moves them | PARTLY ANSWERED 2026-11-29: the owner can read the keys for now; carrying them to the new host and the offline copy are still to confirm | Key transport step; a blocker if nobody can move them |
| F8 | Acceptable downtime per channel, quiet hours | OPEN | Window length; whether option A's "no downtime" claim is needed |

## 4. Data inventory (what must exist on the new side)

| Item | Where | Moves how |
|---|---|---|
| Many Postgres 15 | live DB | Option A: stays, migrated in place. Option B: backup and restore on the new host |
| SaaS Postgres 17 with pgvector | live DB | Same |
| SaaS uploaded files | storage volume (F4) | Option A: same volume mounted. Option B: copied, then delta |
| Encryption keys | host env files (F7) | Carried unchanged by the owner; compared by a **round-trip check** (decrypt one stored token on the new side) without printing it |
| Meta app secrets and verify token | host env files | Carried unchanged; never in git |
| Redis | queues and rate-limit counters | Not migrated. Drain queues before a window (section 6) |
| nginx and TLS | new host | Built by 6A and 6B; certificate issued for the new DNS names before the window |
| DNS | provider | Lowered TTL (suggest 60 s) at least 48 hours before the first window |

## 5. Job ownership rule (option A)

At every moment each beat job has exactly one owner. Rules:

1. Only one Celery beat process runs against a given Many database at a time. Before the new Many stack starts, the old beat is stopped (its container paused, not removed) and the new beat starts afterwards. The order is written in each runbook.
2. Old and new **API** processes may run together (they are stateless apart from the database); only beat and workers are exclusive. The runbook states the commands and the check: a query on the Celery lock or a log line showing a single beat start.
3. The new stack's beat starts **only after** the first window opens for WhatsApp; until then the old stack owns all jobs and the new stack runs API only. This keeps every rehearsal and pre-window step free of duplicate jobs.
4. Rollback restarts the old beat and stops the new beat. Jobs are idempotent by design (the forward, send and webhook sweeps all work from stored state), but this is **proven only by the rehearsal**; until 7B it is an assumption.

## 6. Per-channel switch sequence (shape; exact commands come in 7C)

Common to all channels:

1. Pre-checks: both databases backed up and the restore tested (6C scripts); staging rehearsal record signed; second person present; notice sent 48 hours ahead; watch dashboards and alerts (6D) green.
2. Announce the window start (placeholder text).
3. Stop intake on the old side for **this channel only** (S2: delegation or the Meta callback), so new events queue at Meta.
4. Drain: forward and send sweeps empty (counts from `scripts/ops` queries), no row in a sending or processing state.
5. Fresh backup of both databases; record the size and checksum.
6. Apply the switch (S1, or S2 if S1 cannot be split). Send one test message through the real channel.
7. Watch: events arriving once and only once, sends succeed, error rate and queue depth inside the thresholds in section 7.
8. Owner signs "continue" or orders rollback. The watch period (Q4) starts. No other channel is touched while it runs.

Channel order: WhatsApp, then Facebook, then Instagram. Instagram uses only documented switches (S1 or S2, token refresh left as is); **no frozen file is edited**. If any step would need an edit there, work stops and the owner is asked. `check_instagram_frozen.py` is run on the deployed commit before the Instagram window.

## 7. Rollback ladder (per channel, to be made exact in 7C)

| Rung | Trigger (recommended thresholds, to be tuned from rehearsal numbers) | Action | What is lost |
|---|---|---|---|
| 1. Pause the bot | bot answers wrong or slow, no data problem | Delegation off for the account; humans reply in Many | Nothing; queued unsent forwards are dropped by design and logged |
| 2. Switch the Meta callback back | more than 1% of inbound events fail verification or storing over 10 minutes, or events arrive twice | S1 reverse; old Many stack takes events | Option A: nothing, the data is shared. Option B: events stored only on the new side must be copied back or the loss is signed off (Q3) |
| 3. Restore the pre-window backup | data corruption found, migration damage | Restore the fresh backup to the old host, then replay from Meta's retry window if still open | All data written after the backup. Only with the owner's written order |

A rollback is the owner's decision, never automatic. Meta redelivers failed webhooks for a limited time; the exact window must be read from Meta's documentation by the owner before 7C (not stated here to avoid inventing a number).

## 8. Identity and data flags (not part of channel cutover)

Order after all three channels are stable: staff, then one pilot organization, then everyone. Prerequisites before any identity or data flag is turned on live: the Phase 6G open items G-05, G-07, G-12 and Phase 3 items 4, 5, 8 to 11 are fixed or accepted in writing; the six Phase 5 design changes are confirmed; the restored-copy link check (6.0 B) has passed. Many's own `/auth/login` stays as the break-glass path.

## 9. What 7A must build to make this design testable

Taken from the plan, narrowed by the sections above:

1. Read-only inventory and row-count reporter for both databases (F3).
2. Before/after comparer and a timing log for the migration run.
3. Migration runner wrapper: backup check, advisory lock, dry run first, stops on an unknown head.
4. **Old-code-against-new-schema test** (decides option A versus B): start the old Many and old SaaS code against a database migrated to the new heads and run their suites or a representative subset.
5. **Single-beat check** and **idempotent replay test**: replay a recorded webhook batch twice and prove no duplicate event, message or send.
6. Duplicate and orphan checks (leads vs contacts, identities, tenant mapping).
7. Encryption round-trip check that never prints a secret.
8. The user migration steps already in `scripts/identity_migrate.py`, wired in order.

All with fakes and synthetic data in the cloud container; real runs are 7B on staging.

## 10. Communication drafts (placeholders only)

- Notice to organizations: "[ORG NAME], on [DATE] between [START] and [END] ([TIMEZONE]) we are moving [CHANNEL] to our new platform. Messages sent during this time are kept and delivered afterwards. Contact: [CONTACT]." Send 48 hours ahead.
- Start and end messages for the internal channel: "[CHANNEL] window opened/closed at [TIME]. Status: [OK/ROLLBACK]. Signed: [OWNER]."

## 11. Open questions for the owner at sign-off

1. Send F1 to F8 (any subset helps; F2, F5 and F7 decide the most).
2. Confirm the job-ownership rule in section 5 (old beat stopped before the new beat starts).
3. Confirm the rollback thresholds in section 7 as starting values, to be tuned from the rehearsal.
4. Read Meta's current webhook retry window and tell me the number; I will not state one.
5. Q10 (working decision 2026-11-29, owner said continue with recommendations: **keep the current public hostname**; the owner may reverse it): keep the public hostname the platform has today (DNS change, no Meta edits, all channels at once, per-channel control by delegation), or use a new hostname (every Meta URL in section 2a changes)?

## 12. Change log

- 2026-11-29 (host inventory), Claude Code: the owner sent a read-only inventory of a candidate server. Specifics (address, project names, file names, the incident history it mentions) are deliberately NOT written here because this repository is public (decision D10 is still open). Findings that matter to the design: the disk is not encrypted (Q6 needs encryption before restored customer data goes there); another web server already holds ports 80 and 443; it is a shared multi-project host with several shell logins and signs of a past security incident; its own scheduled backups were failing; Docker-published ports can bypass the host firewall. Recommendation recorded in the progress file and given to the owner: use a dedicated, encrypted VM for this platform.
- 2026-11-29 (later), Claude Code: F2 deferred by the owner; Q10 recorded as the working decision (same hostname).
- 2026-11-29 (F5), Claude Code: added section 2a from the ManyOsirisChat docs; new question Q10 (same hostname or new hostname).
- 2026-11-29 (later), Claude Code: recorded the owner's answers on F1 and F7; runbooks drafted in `docs/cutover/` (7C). F2 and F5 still not provided.
- 2026-11-29, Claude Code: draft written from code and docs. No code, no tests, no live access. F1 to F8 not yet provided.
