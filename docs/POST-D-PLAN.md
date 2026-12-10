# Business Mind: plan for the phases after Phase D

Status: DRAFT for the owner's review (2026-12-09). Source: `docs/BUSINESS-MIND-STANDALONE-PLAN.md` sections 2, 4 and 6 (phases A, B, C, E), adjusted for Phase D (D7, D8, D9). No code until the owner approves this plan.

## 1. Where the work is
Phase D is the largest part. It moves about 130 Many handlers, 37 tables, 21 Celery tasks and the staff dashboards into Business Mind. After D, what is left is smaller and mostly Business Mind-only:

| Phase | Size | Why |
|---|---|---|
| A (sign-up end to end) | Small | Sign-up, the `/register` page and rate limits already exist. A1 is dropped. What is left: Owner at sign-up, a walk of every screen, a true checklist, hardening, and the exit demo. |
| B (plans and payment structure, OFF) | Medium | New tables and one helper; everything stays behind a flag that is off by default. |
| C (client parity) | Medium | Close the gaps the A2 walk finds. Most channel screens arrive with D. |
| E (hardening before launch) | Medium | Operations work: backups, alerting, a load check, a soak test and a security review. |
| A5 (real mailer) | Small | Deferred (D4). Needed before real customers. |

## 2. Order
1. **A4 and A6.** They are independent of channels and can start any time, even beside D if the owner wants.
2. **A2, A3 and the Phase A exit.** They need D1 and D2 (WhatsApp native), so they run near the end of D, or right after it.
3. **C.** It starts from the A2 walk table.
4. **B.** It can run beside C because it touches different files (entitlements, lifecycle, billing shells).
5. **E.** Its non-channel items can start any time; the load check and soak need D finished.
6. **A5.** It runs when the owner has the mailbox (decision D4), before the first real customer.
7. **Public launch gate:** the Phase A exit, C, B (structure only), E and A5 are done, and Many is off (D8).

| Wave | Lanes in parallel | Needs |
|---|---|---|
| P1 | A4, A6, E-ops (NTP, offsite backup, alerting design) | Plan approval |
| P2 | A2 walk, then A3 | D2 merged, staging rebuilt with the flag on for a test org |
| P3 | C fixes (one small PR each), B1 to B5 | The A2 table |
| P4 | E load check, soak, security review, restore drill | D8 done, C done |
| P5 | A5 mailer, launch checklist | Owner mailbox (D4) |

## 3. Steps

### Phase A
- **A4 Owner at sign-up (D3 decided).** Turn `signup_creator_owner` on by default, or make provisioning assign Owner directly. Tests: the creator is Owner; Owner-only actions (hard delete a channel, delete the organization) work only for the Owner; the last Owner cannot leave or be demoted; tenant A/B.
- **A6 Sign-up hardening review.** Rate limits per IP and per email, a disposable-email list, a global sign-up breaker, the abuse path (staff suspend), and a review of what an anonymous caller can reach. Output: a short review note plus small fixes, each with a test.
- **A2 Walk every client screen as a new Owner** (channels, WhatsApp, Facebook, Instagram, bots, knowledge, contacts, inbox, automations, analytics, settings, setup). Run with `META_NATIVE_ENABLED` on in a test organization and the Meta mock or the test number. Output: a table of works / empty / broken / missing for each screen.
- **A3 Checklist shows true state.** Replace `CLIENT_CHANNELS_AVAILABLE` and `CLIENT_KNOWLEDGE_AVAILABLE` with real checks (a native account connected, a document indexed). Remove `workspace_pending`, which comes from the Many mapping and is gone after D.
- **Exit demo:** in a private window a stranger signs up, lands as Owner, connects the Meta test WhatsApp number natively, and receives and answers a message inside Business Mind. The first real Meta call needs the owner's OK.

### Phase B (built, switched OFF)
- **B1** Entitlement keys per plan and one server-side helper `require_entitlement(tenant, key)`, separate from quotas and from the subscription state.
- **B2** Tenant lifecycle states (trial, payment_required, active, past_due, suspended) with their transitions, staff override and audit.
- **B3** One flag, `ENTITLEMENTS_ENFORCED`, default off. A test runs every gated route with the flag off and proves nothing changed.
- **B4** Hidden UI states: a locked badge, a "payment needed" screen, an upgrade page shell, and an Owner-only billing page shell. The placement follows section 5b of the standalone plan.
- **B5** Provider-neutral billing event tables and an idempotent webhook receiver skeleton. No provider and no charges.
- **Exit:** a demo with the flag on in a test organization (locked screens show, staff unlocks), then the flag goes back off.
- **Open decisions (stay deferred):** D1, the payment provider; D2, the free-plan contents and the lock rules.

### Phase C (client parity)
- Start with a read-only trace of contacts, automations and analytics on native data (after D4).
- Turn every "broken" or "missing" row from A2 into one small PR with a Playwright smoke test and screenshots.
- Unify the navigation: one Channels page for all platforms, Automations for all platforms, Contacts with channel leads, and an Overview with channel KPIs. Remove the D-web shell page and any leftover `lib/many*`.
- **Exit:** every item on the owner's list works as a client page, with smoke tests passing.

### Phase E (before public launch)
- **Operations:** NTP on the VM, an offsite backup copy, a restore drill on a clean machine, and alerting (health, queue depth, failed sends, scheduler lag, webhook errors).
- **Load check:** Postgres jobs-queue throughput for broadcasts (an open risk from Phase D), webhook burst handling, and inbox polling. Run on staging with mocks; real Meta volume only with the owner's OK.
- **Security review:** auth and sessions, tenant isolation sweep, token encryption and key rotation drill, webhook signatures, edge rules, dependency audit.
- **One-week soak** with test traffic, then a written test report.

### A5 Mailer (deferred, D4)
An SMTP backend configured only through environment variable names. Test it against a local fake SMTP server. Turn on email verification at staging after one real send works; the owner types the app password.

## 4. Owner decisions these phases need
| ID | Question | When |
|---|---|---|
| D1 | Payment provider and currencies | Only at activation; B builds the structure without it |
| D2 | Free-plan contents and lock rules | Only at activation |
| D4 | Mailbox for A5 (`no-reply@theosirislabs.com`, app password, SPF, DKIM, DMARC) | Before real customers |
| New | Whether A4 and A6 may start beside Phase D now | Now (recommended: yes; no file overlap with the Meta lanes) |
| New | Which real Meta assets are used for the Phase A exit and A2 (test number, test Page, test Instagram account) | Before P2 |

## 5. Rules (unchanged)
Plan first. Feature branches, draft PRs, no push to main. Throwaway test databases; run each test file once. Frozen Instagram files are never edited. No real Meta, OpenAI or mail calls without the owner's OK for that exact call. Update `docs/MERGE-PROGRESS.md` every session.
