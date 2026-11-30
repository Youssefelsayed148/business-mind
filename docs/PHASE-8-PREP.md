# Phase 8 preparation: stabilise and retire

Status: **DRAFT, NOT RUN.** Written from `docs/MERGE-PLAN.md` (Phase 8), `docs/PHASE-7-PLAN.md` and
`docs/CUTOVER-DESIGN.md`. Phase 8 starts only after 7F (Instagram) has passed its watch period and
7G is signed. Every step is the owner's decision; nothing is automatic. Values marked OPEN are
unknown to me.

## 1. Entry checklist (all must be true)

| # | Condition | Evidence |
|---|---|---|
| 1 | All three channels run on the new platform, each past its watch period (WhatsApp 72 h, Facebook 72 h, Instagram 7 days) | `docs/PHASE-7-REPORT.md` |
| 2 | No open rollback or incident | the report |
| 3 | `scripts/check_instagram_frozen.py` unchanged on the deployed commit | its output |
| 4 | Backups run and one restore has passed since the last cutover | `restore_drill.sh` exit 0 |
| 5 | Alerts quiet for 7 days (`scripts/ops/alert_check.py`) | log |
| 6 | Old stacks still deployed and idle (rollback ladder rung 3 still possible) | host listing |

## 2. Stabilise (2 to 4 weeks, the idle period)

- Daily: `check_outside.py` exit 0; certificate days left at least 14; backup age; disk.
- Weekly: one `cutover_tool.py inventory` and `fkcheck` on the live database, compare with the last.
- Watch counts of duplicate and missing inbound events against the old side's last event time.
- Keep one Celery beat running against one Many database (`cutover_tool.py beatcheck`).
- Refresh image digests monthly and rebuild (recipe in `docs/staging/6B-staging-stack.md`).
- Close the identity items: Phase 3 items 1 to 10, Phase 5 confirmations and G-07 decided before
  any identity flag is switched on. Roll flags out by staff, one pilot organization, then the rest.
- When `IDENTITY_V2_ENABLED` goes live, revoke every existing SaaS session once (G-07: sessions created by the old login never checked MFA). People log in again and are asked for their second factor.
  Tool: in the SaaS API container, `python -m scripts.revoke_all_sessions` counts not-yet-revoked sessions and how many are unexpired (dry run, prints counts only); add `--confirm` to revoke them. Needs `DATABASE_URL`; with `ENVIRONMENT=production` it accepts the deployed database. Tested on a throwaway database only.

## 3. Retire (owner orders every step; one at a time; take a backup first)

| Step | Action | Reversible? |
|---|---|---|
| R1 | Final backup of both old databases and file volumes, restore-tested, stored offsite | n/a |
| R2 | Stop (do not delete) the old stacks; keep the data volumes | Yes, start them again |
| R3 | After a further quiet week: archive the old repositories (archive, not delete) | Yes |
| R4 | Revoke the old Meta access tokens; rotate every secret that lived on the old hosts | No for the revoked tokens: issue new ones first |
| R5 | Remove the old VPS stacks and DNS records; keep the backups for the retention period (OPEN: owner sets it) | No for the removal |
| R6 | Update `docs/MERGE-PROGRESS.md`, record the retirement date, close the Phase 8 report | n/a |

R4 and R5 are the only steps that cannot be undone. Do them last and not in the same sitting as R2.

## 4. Rollback points in Phase 8

- Before R2: the old stacks are live-but-idle; the ladder in `docs/cutover/RUNBOOK-COMMON.md`
  section E applies unchanged.
- After R2, before R5: start the stopped stacks, switch the Meta callback back, restore the pre-window
  backup if data is needed. Messages stored only on the new side need the reverse copy (Option B) or
  are accepted as lost, as decided in Q3.
- After R5: only the offsite backups remain. This is why R5 comes last.

## 5. After Phase 8

Phase 9 (single backend) needs its own plan and owner approval, especially for Instagram code. New
features wait until after Phase 8 (`docs/MERGE-PLAN.md`, risks).
