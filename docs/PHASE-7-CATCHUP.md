# Phase 7: catch-up with the old repositories

Status: **Many backend catch-up done and tested; three parts held for owner decisions; SaaS catch-up not started.** Written 2026-11-29. Source: the old repositories attached read-only (ManyOsirisChat `main` at `1e9ea01`, Saas-Chatbot `main` at `1cd5d5c`, both 2026-11-22), compared with the imported tips (`docs/IMPORT-NOTES.md`). Why it matters: the live systems very likely run the latest old `main`, so the merged repository must contain it before the rehearsal (7B) and any cutover (`docs/CUTOVER-DESIGN.md` section 2b).

## 1. Many: ported in this change (backend only)

32 commits after the imported tip `da3ed28`; the backend part that touches WhatsApp and Facebook only was applied as one patch (it applied cleanly: none of these files had changed here).

| Part | Files |
|---|---|
| Migrations `0031_whatsapp_qr_codes`, `0032_whatsapp_opt_in_welcome` | `backend/alembic/versions/` |
| WhatsApp QR codes | model, service, management client, routes in `routes_whatsapp_outreach.py` |
| Opt-in welcome message | consent service, webhook service, `send_whatsapp_opt_in_welcome` task |
| Facebook comment-reply removal (a second private reply Meta does not allow) | `workers/tasks.py` |
| Test-number connect script | `app/scripts/connect_whatsapp_test_number.py` |
| Tests | 6 test files (QR codes, welcome, connect script, PSID identity, e2e, invariants) |

Chain: `0030_meta_account_erasure` → `0031_whatsapp_qr_codes` → `0032_whatsapp_opt_in_welcome` → **`0033_sso_link`**. Our SSO migration (previously `0031_sso_link`) was renamed and re-chained behind the old two, so a database at the old live head `0032_whatsapp_opt_in_welcome` is now a known head and only `0033_sso_link` is left to apply. The rename is safe because no live database ever ran `0031_sso_link`; a throwaway database that did must be recreated (the old revision id is unknown to the new chain). The migration test (`tests/test_migration_0033.py`) runs up, down, up and `alembic check` (no drift).

Not touched: the five frozen Instagram files (the old repository did not change them either).

## 2. Held for the owner (nothing of these is in the repository yet)

| # | Held | Why | Decision needed |
|---|---|---|---|
| H1 | **AI disclosure line on the first AI reply** (`ai_service.py`, `core/config.py`: `AI_DISCLOSURE_ENABLED` defaults to **true**, text in English and Arabic) | `ai_service.generate_reply` is shared by Instagram (`workers/tasks.py` line 2738 in the old repository), WhatsApp and Facebook. Repo rule 3: Instagram reply code is frozen and needs the owner's confirmation. The old live system sends this line today, so leaving it out changes customer-visible behaviour at cutover | Approve porting it (small, behind a flag; I would test it with the flag off and on and keep the default as upstream), or port it with the default off |
| H2 | **Deletion status page contact**: DECIDED, nothing to port. Our page keeps the company address; upstream's only change was a personal email. | decided |
| H3 | **Many dashboard UI update**: DECIDED, only the WhatsApp QR panel is ported (`QrCodesPanel.tsx`, shell, health page, two types). The rest of the visual redesign is skipped. The date-format helper was left out; dates keep the old format. Dashboard typecheck clean, lint shows no WhatsApp findings; no dashboard tests exist, and the panel was not run in a browser. | done |

## 3. SaaS drift (S1 ported; S2 held with H1; S3 and S4 skipped)

8 commits after the imported tip. No new migration (head stays `0031_contact_erasure`). API: 10 files (AI disclosure on the first answer, connection ID shown and connections created paused, small chat changes, tests). Web: 56 files (UI/UX update). The merged `modules/saas` has changed a lot since the import (identity, proxy, Next 16, new shell), so the web part cannot be applied as a patch. The API part is small and shares H1's decision (AI disclosure on the SaaS bot's first channel answer).

## 4. Next

Owner answers H1 to H3 and the SaaS question; then the SaaS API part is ported, the cutover tool and rehearsal docs are updated with the new Many head, and 7B can use `0032_whatsapp_opt_in_welcome` as the expected live Many head (still unconfirmed against the live database).

### SaaS decisions (2026-11-29)

| Part | Status |
|---|---|
| S1 connection ID shown, connections can start paused | **Ported by hand** (our `channels/router.py` had diverged): `start_paused` on create, default false; staff UI Copy ID and Start paused (ticked by default). SaaS API tests 69 passed (channels, Many proxy, channel health). Web: lint clean, typecheck clean, 100 unit tests, full Playwright 309 passed, 0 failed, 3 skipped. |
| S2 AI disclosure on the first SaaS answer | **Held with H1.** Recommended form: flag default off, tested off and on, one decision for both products. |
| S3 docs cleanup | Skipped; our docs live in this repository. |
| S4 web redesign (56 files) | Skipped; our web app has diverged. A single piece can be ported on request. |

H1 and S2 are not done: the tool permission check blocked the edit to the shared AI reply code (used by Instagram) twice, and the owner has not named H1 or S2 explicitly. They are unchanged in the repo.

## Owner decision 2026-11-30
H1 and S2 (AI disclosure) are **skipped**. Nothing was built; the shared AI reply code that Instagram uses is untouched. Reopen only if Meta or a customer asks for a disclosure line.
