# W2 plan note: client-owned bots and knowledge

Status: BUILT 2026-12-08 (W2.2 to W2.5), behind `CLIENT_OWNED_BOTS_ENABLED` (default off), waiting for the owner's review and "continue". Owner answered "Yes go for w until finishing it"; D1 to D8 taken as recommended. See section 11.
Part of `docs/WATI-PARITY-PLAN.md` (W2), ADR-026. Follows W1 (draft PR #48, not merged).
Paths are relative to `modules/saas/apps/api/app` (API) or `modules/saas/apps/web` (web).
"OBSERVED" = read in code on 2026-12-08. "UNVERIFIED" = not read or not run.

## 1. Goal in one sentence

A client Owner or Admin creates and edits their own bot, uploads their own files, tests the bot in the playground and puts it live, without a platform staff member. Staff keep supervision and the settings that can cost money or reach other organizations.

## 2. What the code does today (OBSERVED)

1. **Two permission systems guard the same routes.**
   - Legacy: `core/permissions.py` marks routes `platform_staff_only`; `core/tenancy.py:163-164` calls `require_operator()` for them, and handlers call it again (`bots/router.py:30,49,57,67,79`).
   - Identity v2 (flag `identity_v2_enabled`, default off): `core/permissions.py:215-221` maps bot routes to `bots.configure`, which sits in `STAFF_ONLY_PERMISSIONS` (`identity/roles.py:77-79`) together with `rag.settings` and `org.delete`. No client role holds it.
   - W2 must change both, or the change works in one mode only.
2. **Knowledge writes already have a client path under identity v2.** `TenantContext.require_knowledge_editor` (`core/tenancy.py:111-121`) uses `knowledge.write`, which Manager, Admin and Owner hold (`roles.py` `_MANAGER`). With v2 off it is staff only. 10 call sites in `knowledge/router.py`. The route table in `core/permissions.py:55-70` still lists them `platform_staff_only` in the legacy map.
3. **Bot output is trimmed for clients.** `bots/router.py:18-24` (`_client_bot_out`) blanks `widget_locator`, `config` and `tone_and_rules` for non-staff. `get_tone_and_rules` and `get_readiness` are staff only (`:46-60`).
4. **`BotConfig` holds no secret field** (`bots/schemas.py:104-131`): names, messages, email, phone, colour, avatar, position, handoff settings, allowed domains, theme, always-include source ids. UNVERIFIED: whether older rows store extra keys in the JSON `config`; W2.3 checks the database shape before the trimming is removed.
5. **Bot lifecycle** is `draft -> active -> paused -> active`; archive is DELETE only (`bots/schemas.py:195-199`, `bots/service.py:27-38,255`).
6. **Playground is staff only** (`chat/router.py:79,143,192`; message feedback `:236`). A playground turn is not a billable message: it neither counts toward nor is blocked by the monthly message quota (`quotas/rag.py:54-60,218-223`). For staff that is fine; for clients it means unmetered use of the model, bounded only by the per-bot AI ledger (`monthly_tokens`).
7. **RAG settings** (`embeddings/router.py` GET/PATCH `/rag`, backfill, costs, traces) are staff only (5 call sites).
8. **Organization data export, deletion preview, data purge and scheduled deletion** are staff only (`tenants/data.py:460,473`, `tenants/deletion.py:45`).
9. **Website import** is not an in-app feature: ADR-006 says a staff-run skill produces Markdown and a Q&A CSV that are uploaded as files.
10. **Web gates mirror the server.** `app/app/[tenant]/layout.tsx` redirects non-staff away from the bots list, settings, knowledge, playground and install pages (`operatorPage`). Five bot pages read `me.is_platform_staff`.
11. **A free organization is limited to 1 bot** (`quotas/plans.py`), and W1 provisioning already creates the first bot ("Assistant"). So on the free plan a client edits the bot; "create" matters from Starter up.
12. **W1 already gates costly actions on email verification** (knowledge writes, playground, invitations, widget replies). W2 reuses it; it adds no second mechanism.

## 3. Decisions for the owner (recommended answer first)

| # | Question | Recommended |
|---|---|---|
| W2-D1 | Who may create, edit and archive a bot? | Owner and Admin. Manager and Agent do not. (Knowledge upload stays Manager and above, as v2 already says.) |
| W2-D2 | May a client edit "tone and rules" (the instruction text)? | Yes, Owner and Admin, with the existing length cap. Show it only to them. |
| W2-D3 | May a client move the bot to live and pause it? | Yes, Owner and Admin, only when the readiness checklist has no "todo" and the email is verified. |
| W2-D4 | Who may use the playground? | Owner, Admin and Manager. Add a small per-bot daily cap and count playground turns against the free-plan token ceiling (W1.5 flag). Staff stay uncapped. |
| W2-D5 | Which settings stay staff only? | RAG settings, backfill, cost and trace views, organization deletion and data purge, platform quota overrides. Data export stays with the existing `data.export` permission. |
| W2-D6 | Website import? | Stays staff-run (ADR-006). Clients upload files. A guarded crawler is a later proposal. |
| W2-D7 | Message feedback (thumbs on playground replies)? | Anyone who may use the playground. |
| W2-D8 | One flag or two? | One flag `client_owned_bots` (default off). It works with identity v2 on or off: off keeps today's behaviour exactly. |

## 4. W2.1 call-site table (every `require_operator()` and the bot and knowledge route maps)

"Now" is what the code does. "W2 (flag on)" is the proposal if the recommended answers hold. Counts are OBSERVED by grep; line numbers are the ones read.

| Route (under `/api/v1/tenants/{tenant_id}`) | Now | W2 (flag on) |
|---|---|---|
| POST `/bots` | staff | Owner, Admin (`bots.configure`), quota still enforced |
| GET `/bots`, GET `/bots/{id}` | members, trimmed | Owner and Admin get full config, locator and tone; others stay trimmed |
| GET `/bots/{id}/tone-and-rules` | staff | Owner, Admin |
| GET `/bots/{id}/readiness` | staff | Owner, Admin, Manager (read only) |
| PATCH `/bots/{id}` (name, config, tone, status) | staff | Owner, Admin; `status` change to active needs readiness and verified email |
| DELETE `/bots/{id}` (archive) | staff | Owner, Admin, with the existing confirm in the web page |
| Knowledge: sources, files, replace, bulk-delete, delete, always-include, ingestion, jobs cancel and retry, revisions publish (10 sites, `require_knowledge_editor`) | staff (v2 off) or `knowledge.write` (v2 on) | with flag on: `knowledge.write` in both modes; Manager and above |
| Knowledge reads (sources, documents, chunks, jobs, revisions) | members | unchanged |
| `/sources/qa-template` (`knowledge/router.py:74`) | staff | Manager and above |
| Playground messages, stream, new conversation (`chat/router.py:79,143,192`) | staff | Owner, Admin, Manager; daily cap per bot (D4) |
| Message feedback (`chat/router.py:236`) | staff | same roles as the playground |
| `/rag`, `/rag/backfill`, `/rag/costs`, `/rag/traces` (5 sites in `embeddings/router.py`) | staff | staff only (unchanged) |
| Organization data export and deletion preview, data purge (`tenants/data.py:460,473`), scheduled deletion (`tenants/deletion.py:45`) | staff | staff only (unchanged) |

Owner confirms this table before any code (this is the W2.1 gate in the plan).

## 5. Design

**Server**
1. Add `TenantContext.require_bot_owner()` (Owner or Admin when the flag is on; staff always; otherwise 403). Replace `require_operator()` at the bot sites in the table, behind the flag so flag off is byte-for-byte today's answer.
2. Legacy map: make the same decision in `core/permissions.py` by marking the bot routes with a new minimum value `bot_owner` handled next to `platform_staff_only` at `core/tenancy.py:163`. The route-contract tests (`test_tenant_route_matrix`) get the new value; they are not loosened.
3. Identity v2 map: grant `bots.configure` to Admin and Owner when the flag is on, by removing it from `STAFF_ONLY_PERMISSIONS` only through a flag-aware lookup. Agency people never get it (the forbidden-prefix rule covers `bots.`? UNVERIFIED: W2.2 must read `AGENCY_FORBIDDEN_PREFIXES` and add `bots.configure` explicitly if needed).
4. `_client_bot_out`: for Owner and Admin with the flag on, return the full payload; everyone else keeps the trimmed one. Check item 4 of section 2 first.
5. Playground: swap `require_operator()` for a `require_playground_user()` check; add a per-bot daily playground cap (setting, placeholder number) and count turns against the W1.5 free-plan token ceiling. Staff bypass the cap.
6. Publishing a bot (`status` to active): refuse unless `readiness_items` has no `todo` and the email gate passes (W1 already refuses widget replies for an unverified organization).
7. Audit: every client bot change is written to the audit log as today, with the actor role; add `bot.created`, `bot.updated`, `bot.archived`, `bot.published` if they are not already named so. UNVERIFIED: current action names.
8. Staff-only list stays as in the table. No change to Instagram or Many code.

**Flag:** `CLIENT_OWNED_BOTS_ENABLED` (default off). The onboarding service constant `CLIENT_KNOWLEDGE_AVAILABLE` (W1.4) flips to read this flag, so the wizard unlocks the documents, bot and test steps only when the flag is on.

**No migration** is expected. A daily playground counter can use the existing `rate_limit_counters` table (UNVERIFIED: confirm that its key length suits `playground:{bot_id}:{date}`).

## 6. UI requirements (follows plan sections 4a and 5a)

Screens, all reusing `lib/ui.tsx` and `tokens.css`, logical CSS only, text in one copy file like `lib/onboarding-copy.ts`:
1. **Bots list** (`app/app/[tenant]/bots/page.tsx`): shown to Owner and Admin; "Create bot" button disabled with a reason when the quota is reached; empty state with one action.
2. **Create bot**: name, business name, language; on success go to the bot's settings.
3. **Bot settings**: persona, welcome message, opening questions, handoff, allowed domains, tone and rules (Owner and Admin only), colour and avatar with the existing preview; save bar with unsaved-changes guard.
4. **Knowledge**: upload files (type and size limit shown, error per file), list with status, delete with confirm, publish. A note that website import is done by our team (D6).
5. **Playground**: chat panel, "new conversation", feedback buttons, visible daily-cap message when reached.
6. **Go live**: readiness checklist with links to what to fix, then "Make live" and "Pause".
7. **Role-hidden states**: a Manager sees knowledge and playground but not bot settings; a Viewer sees read-only text; each locked control says why.
8. Remove the `operatorPage` redirect in `app/app/[tenant]/layout.tsx` for Owner and Admin when the flag is on (the API reports it through `auth/config`, like W1 did), and update the wizard steps 3 to 5 links.
9. Checks per screen: loading, empty, error, quota-reached and permission-denied states; wide, phone and right-to-left screenshots; Playwright smoke test with the API mocked, and at least one test against the real API in a throwaway database.

## 7. Tests (written before the code changes)

- Flag off: every route in section 4 answers exactly as today (a client Admin gets 403 on bot create, patch, delete, playground, tone; member trimming unchanged). The full existing suite must still show the known 10 pgvector failures and nothing else.
- Flag on: Owner and Admin can create (quota enforced), edit, publish, archive; Manager cannot edit bots but can upload and use the playground; Agent and Viewer cannot; an Admin of another organization gets 404; agency people get 403.
- Staff-only list: RAG, costs, traces, purge, deletion stay 403 for Owner.
- Publish gate: not ready or unverified email refuses.
- Playground cap and the free-plan ceiling.
- Route-matrix test updated for the new minimum value, v2 and legacy modes both run.
- Trimming: an Admin sees config and tone; a Viewer does not; no secret appears in any client payload (a test walks the payload keys against an allow-list).
- Cross-tenant: bot and source ids from another organization return 404 for every route in the table.

## 8. Steps and order

1. W2.1 owner confirms section 3 and the section 4 table (this note).
2. W2.2 permission changes and flag, with the tests above (server only). Run existing suites flag off first, then new tests flag on, throwaway database only.
3. W2.3 client bot view and trimming change, including the database check of stored `config` keys.
4. W2.4 web screens in section 6; flip the wizard constant.
5. W2.5 close: frozen check, progress record, report with exact commands and results, stop for "continue".

Helpers may split W2.4 screens (separate files) after W2.2 and W2.3 are merged; W2.2 and W2.3 touch the same files and run in one thread.

## 9. Risks

- **Cost:** clients can spend model tokens in the playground. Mitigation: cap and the free-plan ceiling (both off or placeholder until you decide numbers).
- **Prompt exposure:** tone and rules become visible to Owner and Admin. Mitigation: section 2 item 4 check; Viewers and Agents still see nothing.
- **Two permission systems:** a change in one but not the other. Mitigation: tests run in both modes.
- **Self-serve organization has no Many workspace** (W1 decision D5): bots and knowledge work without it; channels do not until W3.
- **Free plan allows 1 bot** and provisioning already uses it: a client cannot add a second bot on free. This is intended; say so in the UI.
- **Unreviewed base:** W1 (PR #48) is not merged; W2 builds on it.

## 10. Not in W2

Channels (W3), automations (W4), plan upgrades and billing (W5, ADR-008), AI assistant (W6), trimming the admin area (W7), an in-app website crawler.

## 11. Build result (2026-12-08)

Branch `claude/admiring-bell-4kpymy`, draft PR #48. No migration. Flag `CLIENT_OWNED_BOTS_ENABLED`; daily playground cap `CLIENT_PLAYGROUND_DAILY_LIMIT` (placeholder 50).

**Done**
- Permissions in both systems: legacy `platform_staff_only` routes and identity v2 `bots.configure`; `rag.settings` and `org.delete` stay staff only. No new permission name (playground, feedback, readiness reuse `knowledge.write`).
- Client bot view and trimming; publish gate (409 `BOT_NOT_READY`, verified email); playground daily cap counted in the rate limiter; wizard steps unlock with the flag.
- New `GET /api/v1/capabilities/{tenant_id}` (outside the tenant route matrix).
- Web: capabilities hook, role-gated layout, nav, settings, knowledge, playground (traces and inspection hidden for non-staff), install, create-bot form with quota-reached reason, website-import note (D6).

**Gates (APP_ENV=test, throwaway DB 127.0.0.1/w1_scratch_test)**
- Full API suite, flag off: 10 failed, 1693 passed (the 10 are the known pgvector 0.6.0 ones). That run started before the capabilities module and its tests were last edited.
- After the last edits: `test_client_owned_bots`, `test_role_matrix`, `test_tenant_route_matrix`, `test_onboarding`: 53 passed.
- ruff check and format clean; mypy 166 files clean.
- Web: eslint, tsc, `check:logical-css` clean; Playwright (mocked API, `playwright.w2.config.ts`): 6 passed.
- `scripts/check_instagram_frozen.py`: 5 files identical to origin/main.

**Not done / limits**
- Legacy mode has no Manager role: only Owner and Admin get client rights there; identity v2 gives the full role set.
- No Playwright test of playground or knowledge pages (needs large API mocks); no test against a real browser session with the real API; right-to-left screenshot not taken.
- Daily cap number is a placeholder; the owner sets it.
