# W5: automation safeguards (result note)

Branch `claude/w5-automation-safeguards` (base `claude/w4-automations`). Same flag as W3/W4 (`INSTAGRAM_WORKSPACE_SCOPING`, off = 404). Scope chosen on the owner's "what do you recommend" (2026-12-09): the owner relies on comment-to-DM and it works, so W5 adds only protections around it, nothing that changes how a comment is matched or sent.

## Not in W5 (and why)
- New triggers (story reply, no-reply timer) and conditions (time, new vs returning): they need the Instagram receive/dispatch path, which is frozen (CLAUDE.md rule 3). Stop-and-ask item if ever wanted.
- Tag/assign actions, saved replies, flows, multi-step sequences: parked in `WATI-PARITY-PLAN.md` section 7, no demand shown yet; saved replies would need a new table.

## What was built (no migration, matcher and frozen files untouched; `check_instagram_frozen.py` OK)
- `GET /org-channels/automations/conflicts` (any member): pairs of Instagram or Facebook comment-to-DM automations on the same account/Page, at least one active, whose target post overlaps (any-post vs any/same post; two different specific posts never overlap) and whose keywords are related (equal or one contains the other, honouring `exact` / `starts_with` / `contains`). `live` = both on, else one is a draft that would overlap once turned on. Reason: the matcher returns every matching campaign, so one comment can send two DMs.
- `POST /org-channels/automations/{instagram|facebook}/{id}/clone` (`manage_campaigns`): copies every column except id, status, counters and timestamps; name `<name> (copy)`; same keywords; always a draft; audit entry `campaign_cloned`. Other workspace's id answers 404; WhatsApp answers 422.
- SaaS proxy allowlist: 2 entries (`campaigns.read`, `campaigns.manage`).
- Web Automations page: "Overlapping automations" panel (advisory; a failure to load it never hides the list) and a Duplicate button for admins on Instagram and Facebook rows.

## Tests
- `backend/tests/test_org_automations.py`: +4 (overlap, scope, live flag, different posts; no other-workspace data; clone zeroed draft with keywords for both platforms and 422 for WhatsApp; cross-workspace 404 and viewer 403).
- SaaS `test_many_proxy.py` iterates the allowlist.
- Playwright `tests/w4-automations.spec.ts`: +2 (7 total).

## Known limits
- Keyword overlap is an approximation by design (substring relation); it can warn on a pair that never collides on real comments, never the reverse for the same match types.
- Facebook per-campaign log still shows the Page's entries (W4 limit).
- Not exercised live (no Meta test app).
