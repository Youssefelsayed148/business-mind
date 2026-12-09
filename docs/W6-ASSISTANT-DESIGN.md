# W6: AI assistant over the customer's own data (design, security review, result)

Branch `claude/w6-assistant` (base `claude/w5-automation-safeguards`). Flag `ASSISTANT_ENABLED` (default off = every route 404) and `ASSISTANT_SIGNING_KEY` (>= 32 chars, required while on, startup refuses otherwise). Lives in the SaaS API only (`app/assistant/`); no migration, no Many change, no frozen file touched.

## What it does
- `GET /api/v1/assistant/{tenant}/status`, `POST .../ask`, `POST .../confirm`. Mounted outside `/tenants` (like onboarding) so the reviewed role matrix is unchanged.
- Read-only. Fixed tool list: `analytics_summary`, `top_questions`, `unanswered_questions` (days 1 to 90, this organization's first non-archived bot, playground excluded by the analytics code) and `list_automations` (Many `GET org-channels/automations`, as the signed-in person).
- It can only *propose* turning one automation on or off. The change is applied by `confirm`, after the person clicks Confirm.
- Stateless: the browser sends the last <= 10 messages (<= 2000 chars each); nothing is stored. Audit rows keep tool names and the applied change only, never question or answer text.

## Security review (threat -> control -> test)
| Threat | Control | Test |
|---|---|---|
| Feature reachable when off / without a key | gate answers 404; config refuses start without a >= 32 char key | `test_off_is_404_and_on_needs_a_key` |
| Other organization's data | tenant and bot ids come from the server (path tenant + membership), never from the model; org-wide access only (location-limited people get 404); `analytics.read` required | `test_cross_tenant_is_404` |
| Prompt injection (text in questions or automation names) | tool output is wrapped `<data>` and labelled not-instructions; the model cannot call anything outside the fixed list; round cap 3; output caps | `test_answer_tools_and_data_are_labelled`, `test_round_cap` |
| Model invents or swaps an automation id | automations reach the model as refs A1.. issued this turn; a proposal needs a ref from this turn's listing; a raw id is rejected; "already in that state" is rejected | `test_injection_cannot_name_an_id_or_state_already_true` |
| Proposal text spoofing | summary is built by the server from the Many row, not from model text; shown as plain text in the UI | UI spec |
| Write without confirmation | `ask` has no write path; only `confirm` writes, with an HMAC-SHA256 token over tenant, user, action, platform, id, name, expiry (10 min); fails closed without key | `test_proposal_confirm_applies_once_as_the_person` (no non-GET call before confirm) |
| Token tampering, expiry, other user, other organization, replay | signature, tenant, user and expiry checked, one generic 422; replay inside 10 min re-sets the same state (idempotent) | `test_tokens_are_bound` |
| Privilege escalation | proposals only if the person holds the permission of the Many route applying would call (`campaigns.manage` IG/FB, `campaigns.run` WA); checked again at confirm; Many applies its own check too | `test_permissions_limit_proposals_and_confirm` |
| Many identity | the person's own Many token (never a service identity); path built from a fixed table with UUID-validated ids; the proxy's path guard still applies | proxy tests |
| Cost abuse | per-user hourly limit (`ASSISTANT_ASKS_PER_HOUR`, 30), plan quota through `MeteredChatModel` (429 `QUOTA_EXCEEDED`), max 700 output tokens, 4 model calls | `test_input_validation_and_rate_limit` |
| Secret leakage to the model | prompts hold only the system text, the person's messages and tool data; no key, token, tenant id | asserted in the labelled-data test |
| Real provider in tests | tests replace `get_chat_model` with a scripted fake and use a fake Many | all |

Residual risks, accepted: the model can still give a wrong or incomplete answer (UI says it only reads your data; numbers come from tools); a confirmed token can be re-used for 10 minutes (idempotent); automation names written by the customer are shown back to the same customer.

## UI (web)
`/app/{tenant}/assistant`: empty state with example questions, thread, "Suggested change" card with Confirm and Dismiss, states for quota reached, rate limit, busy, not set up, generic error, and "not available" when the API answers 404. No sidebar entry yet: the feature is off by default, so a menu item would point at a 404. Add it when the owner turns the flag on.

## Tests run
- SaaS `tests/test_assistant.py` 11 passed; with `test_many_proxy.py` and `test_role_matrix.py` 71 passed (throwaway `w1_scratch_test`).
- ruff (I, F, E9) and mypy clean on `app/assistant`; web tsc, eslint (max-warnings 0), logical-css clean; web unit 101 passed; Playwright `w6-assistant.spec.ts` 4 passed.
- `check_instagram_frozen.py` OK; `check_policy_copies.py` OK.
- Not exercised: a real model (no key used) and a live Many.

## Open items for the owner
1. Plan quota numbers are placeholders (assistant questions count as messages of the first bot).
2. Which model to use in production (uses the bot's configured provider).
3. Sidebar entry and rollout.


## Update (W7, 2026-12-09): guide and setup help
The assistant also guides and advises. Access for plain guidance is now any active member; data tools, automations and proposals keep the W6 gate (org-wide plus the same permissions) and confirm is still org-wide only. Details, tests and what was not built: `docs/W7-ADMIN-CONSOLE-DESIGN.md`, section "What was built".
