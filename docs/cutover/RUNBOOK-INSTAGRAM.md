# Cutover sheet: Instagram (last channel) - DRAFT, NOT RUN

Read `RUNBOOK-COMMON.md` first. Starts only after Facebook's watch period ended with `CONTINUE`. Watch period: 7 days (Q4). Test account first (Phase 0 policy).

**Frozen code.** Instagram receive, dispatch and send code is frozen (`CLAUDE.md` rule 3). This runbook uses only documented switches and edits nothing. Before the window run `python scripts/check_instagram_frozen.py` on the commit that is deployed; it must print OK. If any step here would need an edit, work stops and the owner is asked.

**Switch used.** S1 (Instagram object callback in the Meta app dashboard, F5 OPEN) or S2 (delegation). Instagram channels are owned through staff claims in the SaaS (Phase 5 design change, owner confirmation still open).

**Instagram-specific checks.**
- Token refresh runs daily at 03:30 on the active beat (`refresh_expiring_instagram_tokens`). Do not open the window across 03:30. Whether refreshing the same token from two hosts invalidates the other is OPEN; the single-beat rule makes it moot, so keep exactly one beat (`beatcheck`).
- Instagram tokens decrypt on the new host (A7; `meta_tokens.access_token` and the account delegation secret columns).
- Opt-out: none for Instagram (open finding). Same rule as Facebook: the owner states acceptance first.
- Send a test DM from the test account and confirm one reply, then repeat from a second test account.

**Rollback specifics.** Own ladder, same rungs. Do not touch Instagram code during a rollback; switch the callback and the beat only.

**Sign-off.** `OPEN`
