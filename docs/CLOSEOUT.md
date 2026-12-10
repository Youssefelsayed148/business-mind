# Close-out checklist: phases 6 and 7, the G and H items, and the road to Phase 8

Status as of 2026-11-30 (single-app frontend work, PRs 1 to 7 of 2026-12-09: see `docs/MERGE-PROGRESS.md`; repeat the flags-on walk with `docs/FLAGS-ON-WALK.md`). One page on purpose: every open item, who owns it, and what "done" means.
Nothing here has been run against a live system, a container engine or Meta unless it says so.
Keep this file current; `docs/MERGE-PROGRESS.md` holds the history.

## 1. Closed in code (merged or in a draft PR)

| Item | State | Evidence |
|---|---|---|
| 6A to 6G build, 7A tooling, 7C runbooks | Written and statically checked | `docs/PHASE-6-REPORT.md`, `docs/PHASE-7-REHEARSAL.md`, `docs/cutover/` |
| G-01 to G-04, G-08 to G-12 | Fixed (G-04 partly, G-09 partly: see `docs/PHASE-6G-SECURITY-REVIEW.md`) | tests in the repository |
| G-06 proxy token drop and per-user rate limit | Fixed | `test_many_proxy.py` |
| G-13 image digests | Fixed (not built here) | `scripts/test_image_pins.py` |
| G-04 channel reference and proxy path | Fixed 2026-11-30: validated on write and in `forward()` | `test_channels.py`, `test_many_proxy.py` |
| G-05 stuck erasure cases | Fixed in the draft PR of 2026-11-30: the raw id is removed after `ERASURE_STUCK_CASE_DAYS` (default 30) | `test_customer_erasure.py` |
| H2 deletion-page contact | Nothing to port | `docs/PHASE-7-CATCHUP.md` |
| H3 dashboard WhatsApp QR panel | Ported (not run in a browser) | `docs/PHASE-7-CATCHUP.md` |
| S1 SaaS connection id and `start_paused` | Ported | `test_channels.py`, Playwright |

## 2. Decisions waiting for the owner

| Item | Options and my recommendation | Done when |
|---|---|---|
| G-07 MFA claim | **Decided 2026-11-30: option A**, wording only. Re-checked: sessions made by identity-v2 login always passed MFA; the only gap is sessions older than the flag, closed by revoking all sessions when the identity flags go live (`docs/PHASE-8-PREP.md`, section 2). Option B optional | Done |
| H1 and S2 AI disclosure | **Decided 2026-11-30: skipped by the owner.** Not built; `ai_service.generate_reply` (shared with Instagram) is untouched. Reopen only if Meta or a customer requires a disclosure line | Closed (skipped) |
| G-09 headers | **Closed in code 2026-11-30** (no edge X-Frame-Options or CSP on SaaS hosts, so the widget keeps working; HSTS without `includeSubDomains`). One live check in staging: `curl -sI https://<SAAS_WEB_HOST>/widget/frame?...` shows the per-bot `frame-ancestors`, and the dashboard shows `frame-ancestors 'none'` | Staging check recorded |
| Q10 public hostname | Same hostname kept (recommended) | Owner confirms |
| Opt-out for Facebook and Instagram | Needs a design note first | Owner asks for it |
| Phase 3 items 1 to 10, Phase 5 design confirmations | Items 1, 3 and 7 are already fixed (Phase 4A, re-verified 2026-11-30). Remaining: 2, 4, 5, 6 and 8 to 11: fix or accept in writing before any identity flag is live | Signed list |

## 3. Owner-side work (needs a server, DNS, Meta or the live databases)

| # | Item | Done when |
|---|---|---|
| 1 | Where the live Many and SaaS run; live Alembic heads (F2) | Heads written in `docs/PHASE-7-REHEARSAL.md` section 5. Expected Many `0032_whatsapp_opt_in_welcome` (unconfirmed) |
| 2 | Real Meta webhook hostname; two Meta apps confirmed | Hostname in the runbooks |
| 3 | Staging server and DNS (D6); then the 6.0 gates A1 to A9 | `docs/PHASE-6-0-READINESS.md` table filled |
| 4 | 6B stack up on the shared VM behind Caddy (`docs/staging/6B-shared-vm-caddy.md`); image digests accepted | `check_outside.py` exit 0 |
| 4a | VM facts (second readiness pass, no changes made): one public IP on this VM, Caddy listens on all addresses so a separate IP cannot take ports 80 and 443; our site goes in as one new file in `/etc/caddy/sites/`; 25 Docker networks with room for 2 or 3 more; clock +46 s with no NTP (record weekly); `osiris-watch` failed, not ours, left alone. Hostnames confirmed and backup folder decided (2026-11-30). Still open: offsite destination (owner: after setup and deployment; required before any live cutover) | Hostnames and backup target given |
| 5 | 6C backup and restore drill on a clean machine; offsite backup destination chosen | `restore_drill.sh` exit 0 |
| 6 | 6D alerts live; 6E cases on the Meta test number; 6F load check at real peak (D3) | tables filled |
| 7 | Repo made private (D10) | Visibility private |
| 8 | 6H soak | No incident for the agreed period |
| 9 | 7B rehearsal on restored copies, twice with equal counts | Rehearsal record signed |
| 10 | Monthly refresh of the image digests | Recipe in `docs/staging/6B-staging-stack.md` |
| 11 | The shared, unencrypted host found in the inventory: decide its purpose; a dedicated encrypted VM is recommended | Owner decides (no details in this repo) |

## 4. Then Phase 7 live and Phase 8

Order: 7D WhatsApp, 7E Facebook, 7F Instagram (one at a time), 7G report, then Phase 8.
`docs/PHASE-8-PREP.md` has the entry checklist, the retirement order and the rollback points.

## 5. Critical path

Staging server → live heads → Meta hostname → 6B → 6C to 6F → 7B → 7D to 7F → Phase 8.
Everything in section 2 can be decided in parallel and does not block the path, except the
Phase 3 and 5 confirmations, which block the identity flags being turned on live.
