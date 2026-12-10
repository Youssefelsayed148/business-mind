# Next session prompt (cloud, written 2026-12-10)

Paste everything below the line as the first message of a cloud Claude Code session on
repo `Youssefelsayed148/business-mind`, branch `claude/d1a-foundations-2026-12-09`.

---

Continue the Business Mind merge in this cloud session. Reply in English. The owner is away:
the whole plan is ALREADY APPROVED, so do not wait for approvals at any point. Work through
every remaining wave of Phase D and then the post-D phases until the plan is finished.

## Read first
`CLAUDE.md`, `docs/MERGE-PLAN.md`, `docs/MERGE-PROGRESS.md` (start at "Last session", 2026-12-10),
`docs/PHASE-D-PLAN.md` (updated 2026-12-10: no approval waits, Instagram native),
`docs/POST-D-PLAN.md`, `docs/BUSINESS-MIND-STANDALONE-PLAN.md`, `docs/D0-INVENTORY.md`,
`docs/A6-SIGNUP-HARDENING.md`.

## Goal
Business Mind becomes the only app for every user: sign-up users, org Owners and Admins, and
platform staff in /platform. Everything Many does is ported into Business Mind with a clean,
professional UI, and Many is switched off at the end. Build ONLY what the plans list. Add no extra
features, add-ons, dependencies or "nice to haves".

## Where things stand (all on GitHub as draft PRs)
- #76 `claude/d1a-foundations-2026-12-09`, stacked on #75. Contains D1a foundations, Graph clients,
  D-web shell, D1b webhooks, D2a WhatsApp, D4c compliance and D3a Facebook. Migrations 0041 to 0044.
  Route matrix count 123.
- #77 `claude/a4-owner-signup-2026-12-09` (base main): A4, done.
- #78 `claude/a6-signup-hardening-2026-12-09` (base main): A6, done. It overlaps #77 in
  `app/core/config.py` and `app/tenants/router.py`.
- #79 `claude/d2b-whatsapp-outreach-wip-2026-12-10` (base d1a): D2b WhatsApp outreach, UNFINISHED.
  Code is written; tests are not. d1a is already merged in: migration 0045 follows 0044, route count 142.
- #80 `claude/d2c-whatsapp-campaigns-wip-2026-12-10` (base d1a): D2c WhatsApp campaigns and health,
  UNFINISHED. API and tests are written; web pages are not started. d1a is already merged in:
  migration 0046 follows 0044, route count 136.

## Order of work
1. Finish D2b on its branch, then D2c on its branch (one helper each, in parallel). Then merge both into
   d1a with `--no-ff`:
   - re-chain 0046 onto 0045 (0041 to 0046 is one line);
   - the route count becomes 123 + 19 + 13 = 155; verify it;
   - keep both sides in `main.py` (`meta_tenant_routers`), `app/meta/registry.py` (`_MODULES`),
     `app/core/permissions.py` (BOTH `TENANT_ROUTE_ROLES` and `TENANT_ROUTE_PERMISSIONS`), and in
     `tests/test_tenant_route_matrix.py` (`FLAG_ON_ONLY_ROUTES`).
2. Integration chores:
   - WhatsApp connect calls `save_grant` (`subject_namespace="unresolved"`);
   - channel erasure deletes `whatsapp_consent` rows;
   - the Facebook pages list applies `location_filter` (as `app/meta/accounts.py` does).
3. Wave 4: D4a comment-to-DM automations (Facebook and unified, including ASID-to-PSID linking), and
   D4b leads, overview, logs, messages and the /platform staff pages.
4. Wave 5, Instagram D5a, then D5b, then D5c, with NO wait. Instagram goes under the SAME native Meta code
   as WhatsApp and Facebook. It uses:
   - the package `app/meta/instagram/`;
   - the shared `MetaChannelAccount`, credentials, OAuth state, webhook receiver, event router,
     scheduler and sender registry;
   - the existing inbox/bot pipeline;
   - the same Channels UI.
   The 5 frozen Instagram files under `backend/` are READ ONLY; carry their logic into new files. If a step
   would truly need a frozen-file edit, do not make it: record it in MERGE-PROGRESS and build around it.
5. D6 to D8: cutover tooling, data migration tool and switch-off, built and tested on branches only.
   Do not run them against staging or live. Then write the final Phase D report.
6. Post-D: `docs/POST-D-PLAN.md` waves P1 to P5 in order:
   - phase A: A2, A3, exit demo on mocks; A5 mailer stays deferred;
   - phase B: B1 to B5, flags OFF;
   - phase C: parity;
   - phase E: hardening.
   Stack these branches on the Phase D branch chain (draft PRs based on the latest Phase D branch).
   Where the plan lists an open owner decision, use the plan's recommended default, keep it behind a flag
   that defaults OFF, and record the choice in MERGE-PROGRESS.

## How to work
- Use helpers (subagents in git worktrees) as the plan recommends, with independent lanes in parallel:
  - each lane gets its own migration number with the down_revision named;
  - each lane gets its own test DB name;
  - each lane may touch shared files only additively, and you list which ones.
  - You review each diff, merge it with `--no-ff`, re-chain its migration, and resolve the shared files.
- Route signatures: `context: TenantContextDep` comes before `_csrf: CsrfOk` (anonymous callers get 401).
  Every tenant route goes in both permission tables and in the `tenant_routers` tuple.
- Tenant filter on every tenant-owned query; other tenants' resources return 404. Add tenant A/B tests.
- After each wave:
  - update MERGE-PROGRESS (exact commands and results);
  - push the branch;
  - open or refresh the draft PR;
  - continue straight on.
- If something fails: fix it within the lane's scope, or record the exact error in MERGE-PROGRESS and
  move on. Never stop the whole run, never invent results, never work around a security control.
- Let helpers that are close to finishing commit; do not stop them.

## Cloud environment
- No local Docker database exists here. Set up a throwaway Postgres 17 with pgvector inside this container
  (earlier cloud sessions used Postgres 16 with pgvector), on 127.0.0.1. Use database names ending in
  `_test` or one per lane.
- Install API deps into a venv and web deps with `npm ci`. If pip or npm cannot reach the registries
  because of no-proxy variables, run them with `env -u NO_PROXY -u no_proxy -u npm_config_noproxy`.
- Tests: APP_ENV=test and TEST_DATABASE_URL set explicitly; print host and DB name before every run.

## Hard rules (unchanged)
- Never open, print, cat or commit .env files, tokens, keys or "popeye access token.txt". Check variables
  by NAME only.
- Do NOT run full suites. Run each new or changed test file once; rerun only after a fix. Never rerun
  tests that already passed. This applies to helpers too.
- No real Meta, OpenAI or mail calls; mocks only. No staging or server access.
- No push to main, no force-push, no tags, no merging PRs. Draft PRs only.
- After every merge, run `python scripts/check_instagram_frozen.py` and `mypy app`.
