# Cutover runbook: steps common to every channel (Phase 7C)

Status: **DRAFT for the owner's approval. NOT RUN.** Every command below is written from the scripts in this repository and has never been run against a live system. `OPEN` marks a value only the owner can supply. Design: `docs/CUTOVER-DESIGN.md`. Channel sheets: `RUNBOOK-WHATSAPP.md`, `RUNBOOK-FACEBOOK.md`, `RUNBOOK-INSTAGRAM.md`.

Rules for every window: the owner decides and signs; a second person is present (Q8); one channel at a time and no channel starts while another channel's watch period is open; a rollback is never automatic; no secret is pasted into chat or git.

Target host: the company server (a healthy VM, Docker containers, owner's answer 2026-11-29). Values still `OPEN`: CPU, RAM, free disk, OS and Docker versions, whether ports 80 and 443 are reachable from the internet, whether the disk is encrypted, who else has access (docs/CUTOVER-DESIGN.md section 3).

## A. Days before (T minus 7 to T minus 2)

| # | Action | Evidence to keep |
|---|---|---|
| A1 | 7B signed: two identical rehearsal runs on restored copies, counts equal, timings known (`docs/PHASE-7-REHEARSAL.md` section 4) | the record |
| A2 | 6C restore drill passed on a clean machine: `scripts/ops/restore_drill.sh --backup <folder>` exit 0 | its output |
| A3 | Staging stack healthy and edge checks pass from outside: `python scripts/staging/check_outside.py --many OPEN --saas-web OPEN --saas-api OPEN` exit 0 | its output |
| A4 | 6E cases passed on the Meta test number for this channel (`docs/staging/6E-e2e-test-number.md`) | the table |
| A5 | Lower DNS TTL to 60 s at least 48 hours ahead (OPEN: DNS provider) | provider screenshot |
| A6 | Send the notice (`docs/CUTOVER-DESIGN.md` section 10) 48 hours ahead | sent copy |
| A7 | Encryption keys present on the new host and the key check passes: `python scripts/cutover/cutover_tool.py keycheck --product many --db-env <ENV> --key-env TOKEN_ENCRYPTION_KEY` (and `--product saas --key-env CHANNEL_SECRET_ENCRYPTION_KEYS`) shows `failed: 0` | counts only |
| A8 | Alerts live: `scripts/ops/alert_check.py` runs from cron and a test alert was fired on purpose (6D) | the test mail |
| A9 | Meta webhook retry window read from Meta's current documentation and written here: OPEN (not stated by me) | the number and its source |

## B. Window (T)

| # | Action | Pass means |
|---|---|---|
| B1 | Start message to the internal channel (placeholder text) | sent |
| B2 | Beat ownership: stop the old beat container (pause, not remove). Run `python scripts/cutover/cutover_tool.py beatcheck`; start the new beat only after it shows zero beats, then run it again | exactly one beat afterwards |
| B3 | Stop intake for this channel only on the old side (the sheet says which switch) | no new event reaches the old Many for this channel |
| B4 | Drain: no row in a sending or processing state, forward and send backlog zero (counts from the 6C count query on the live database, read-only) | all zero |
| B5 | Fresh backup: `scripts/ops/backup_all.sh --target <dir>`; then restore it on the clean machine: `scripts/ops/restore_drill.sh --backup <folder>` | exit 0, counts and heads match |
| B6 | Run the migration only if option A is chosen and the heads differ: `cutover_tool.py plan`, then `migrate --apply --backup-manifest <file> --confirm-database <typed name>`; time recorded | applied, then `inventory`, `compare`, `fkcheck` ok |
| B7 | Apply the switch from the channel sheet | Meta shows the new callback verified |
| B8 | One test message through the real channel; confirm it arrives once and the bot or human reply leaves | seen by both people |

## C. Watch (first hour, then at least every 4 hours until the period ends)

Check, from the thresholds in the design (section 7; starting values, tuned from the rehearsal):

- inbound events arriving once and only once (no duplicates, no gaps compared with the old side's last event time)
- send failures and webhook verification failures under 1% over 10 minutes
- queue depth and sweep lag not growing
- `scripts/ops/alert_check.py` quiet; `check_outside.py` exit 0 each day
- disk, backup age, certificate days left (>= 14)

## D. Decision

Owner signs one line: `CONTINUE` or `ROLLBACK`, with the time and the evidence. The watch period (Q4: WhatsApp 72 h, Facebook 72 h, Instagram 7 days) starts at `CONTINUE`.

## E. Rollback ladder (owner orders every rung)

1. **Pause the bot:** delegation off for the account in Many (the existing canary rollback, `docs/saas-delegation/CANARY.md` Rollback); queued unsent forwards are dropped by design.
2. **Switch the Meta callback back** to the old host; stop the new beat, start the old beat (check with `beatcheck`). Option A: no data is lost. Option B: events stored only on the new side must be copied back, or the loss is signed off in writing (Q3).
3. **Restore the pre-window backup** using the restore procedure in `docs/staging/6C-backup-restore-drill.md` (on staging, `scripts/staging/rollback.sh --restore <backup>` is the scripted form): loses everything written after the backup; only on the owner's written order.

After any rollback: record the time and the evidence, do not retry the same window, and rerun 7B before a new attempt.

## F. Sign-off lines (owner fills in)

- Approve window start: `OPEN name / date / time`
- Continue or rollback: `OPEN`
- Watch period passed with no regression: `OPEN`
