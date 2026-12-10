# Phase D and post-D: final report (2026-12-10)

Integration branch: `claude/d1a-foundations-2026-12-09` (draft PR #76, stacked on #75 -> #74 -> `main`).
Everything new is behind flags that default OFF (`META_NATIVE_ENABLED`, `ENTITLEMENTS_ENFORCED`,
`BILLING_WEBHOOK_ENABLED`, identity v2, client-owned bots). No real Meta, OpenAI or mail call was made;
no staging or live server was touched. Test databases were throwaway `_test` databases on
127.0.0.1:55480 with `APP_ENV=test`. Tests were run per changed file, never as a full suite, so
**a full-suite run on the merged result has not happened yet**. Per-wave commands and results are
in `docs/MERGE-PROGRESS.md` ("Last session").

## Status by item

| Item | State | Where |
|---|---|---|
| D0 inventory, UI map, jobs ADR | done (docs) | PR #75 |
| D1a/D1b foundations, webhooks, jobs | merged in d1a | #76 |
| D2a/D2b/D2c WhatsApp (messaging, outreach, campaigns) | merged in d1a | #76 |
| D3a Facebook connect and Messenger | merged in d1a | #76 |
| D4a automations, D4b leads/overview/staff | merged in d1a | #76 |
| D5a/D5b/D5c Instagram (connect, messaging + comment-to-DM, web UI) | merged in d1a | #76 |
| D6 cutover tooling | merged in d1a (tool only, never run live) | #76 |
| D7 data migration tooling | merged in d1a (tool only, throwaway DBs) | #76, `docs/cutover/D7-DATA-MIGRATION.md` |
| D8 switch-off | **partial**, separate branch, not merged | #84, `docs/cutover/D8-SWITCH-OFF.md` |
| Post-D A2 walk, A3, exit demo on mocks | merged in d1a | #76, `docs/A2-WALK.md`, `docs/PA-EXIT-DEMO.md` |
| A4 owner at sign-up, A6 sign-up hardening | own PRs to main | #77, #78 |
| A5 mailer | deferred (needs decision D4) | none |
| Phase B plans/entitlements (B1 to B5) | merged in d1a, flags off | #76 |
| Phase C parity fixes | merged in d1a | #76 |
| Phase E hardening | merged in d1a | #76, `docs/PHASE-E-HARDENING.md` |

Bug found by the exit demo and fixed: native WhatsApp inbound messages were dropped because the
processor read a different payload shape than the webhook receiver stores (`7e48e7f`).

Final d1a checks after the last merge (`cc1c3af`): frozen Instagram check OK; `mypy app` clean
(271 files); single Alembic head `0048_meta_instagram_messaging`; route matrix 178; web `tsc` clean.

## D8: what is built and what is not

Built on `claude/d8-switch-off-2026-12-10`: the Many bridge removed from the API (proxy, SSO,
signed delivery, health pull, delegation routes, claims fetch, Many settings and jobs); tests for
removed code deleted; 21 test files rewritten to native fixtures. Web: `lib/many*`, `use-many`,
`NativeOrMany` and `/platform/many` removed; every page renders native only (flag off shows "not
available"); the staff Channels overview moved to `/platform/channels-overview`. Compose: Many
services and env removed from `docker-compose.unified*.yml` (`pg15` kept for backups and the
read-only window). Not built: `nginx/unified.conf` still has the Many vhost and upstreams (it also
carries `/webhooks/meta`), so nginx will not start on the D8 compose yet; `scripts/test_secret_split.py`
and `scripts/test_proxied_mode.py` fail on the missing Many services; `scripts/dev-up.sh`,
`scripts/staging/*`, `scripts/tls/*`, `scripts/ops/*` still name Many; the Many-side (`backend/`)
removal sits next to frozen Instagram files. D8 must not merge before D6 and D7 have run for real.

## Blocked on the owner (not done, by rule)

- Real Meta: exit demo with a real number, Embedded Signup, Instagram login; Meta test assets;
  set `INSTAGRAM_OAUTH_REDIRECT_URI` to `https://<web host>/connect/instagram`.
- Live D6 cutover, D7 run on a restored copy then live, D8 deploy.
- Staging: NTP, offsite backup, restore drill, edge rules, soak, load test.
- Decisions D1, D2, D4 (D4 blocks the A5 mailer).
- Revoke/rotate the old Meta token and webhook secrets (open since Phase 1).

## Follow-ups (small, not blocking)

- Done 2026-12-10 (`claude/pd-followups-2026-12-10`, merged into d1a): Instagram DM username
  lookup; `campaign_skipped_inactive` log (Instagram and Facebook); Facebook public comment reply
  is sent when the automation turns it on (needs `pages_manage_engagement` on the Page token,
  otherwise logged as `comment_reply_failed`; the web Facebook form has no switch for it yet);
  `META_COPY.shell` and `useMetaAccounts` removed.
- Helper commit `341f25a` (D5b) lacks the session trailers; left as is (fixing would rewrite history).
- CI: GitHub Actions is paused for billing, so no PR has CI results.

## Ready to merge into main?

Not yet. Recommended order once the owner has reviewed:
1. Run the full API test suite, the web unit tests and the Playwright specs once on the merged
   d1a tip (never done; only per-file runs so far).
2. Merge #74 -> #75 -> #76 in stack order (or retarget #76 to `main` after #74 and #75 merge);
   #77 and #78 independently; check #65 separately.
3. Keep every flag off in production; enable on staging first.
4. #84 (D8) stays open until D6 and D7 are done for real.
