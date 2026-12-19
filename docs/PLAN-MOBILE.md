# Plan: the whole web app on a phone

Status: **approved by the owner 2026-12-19; phases run in order, see `docs/MERGE-PROGRESS.md`.** Written 2026-12-19 on `main` `6e2f8ae`.
Goal: every page and feature of `modules/saas/apps/web` can be opened and used on a phone as on desktop.

## 1. Scope

In scope: the Next.js app (client workspace, staff console, account, public pages, website chat widget).

Many dashboard (`modules/many`, many.business-mind.theosirislabs.com): **proposed out of scope.** The web app
has no link to it; its old addresses redirect to pages inside the web app (`lib/old-urls.ts`), and the app has
its own Instagram, leads, messages and logs pages. Owner to confirm.

Not touched: Instagram receive, dispatch and send code (frozen). This plan changes web layout only, plus
nothing in the API.

## 2. How it was checked

Production build of the web app and a local API on a throwaway pgvector database, `ENVIRONMENT=test`, with
native Meta, client-owned bots, identity v2, entitlements, onboarding, assistant and MCP turned on locally and
fake data (long names, Arabic text, three seeded channel accounts). Production flag values were not read.
81 routes rendered in Chromium touch emulation at 390 px and measured again at 360 px; screenshots at 390 px.
Scripts, screenshots and raw measurements are in the session notes folder `mobile-audit/`, outside the repo.

## 3. What already works

Sidebar becomes a drawer; command palette opens from the top bar; most pages stack into one column; record
lists (contacts, campaigns, QR codes) hide secondary columns; login, register, reset, privacy, terms,
opt-in (bad-token state) and the widget frame fit.

## 4. What is broken or missing

### A. Blocks use (fix first)
| # | Where | Problem |
|---|---|---|
| 1 | Inbox, open conversation | Header collapses: Take over / Resolve sit on top of the Back link, title and badges. The thread does not use the full width |
| 2 | Inbox, open conversation | **Missing on phone:** the details pane (assign, tags, contact info and its actions) is `display:none` at 900 px and below, although its show/hide button still appears |
| 3 | Contact profile | Name, Email and Phone inputs are about 7 px wide (form grid gets four columns) |
| 4 | Conversation history, bot conversations, Team | The whole page scrolls sideways (909, 653 and 676 px wide on a 390 px screen). On history and Team the cause is a screen-reader-only label escaping the table's scroll box |
| 5 | Staff: Bots "Create bot", Members "Create user" | Form fields run off the card and screen |
| 6 | Data deletion (public) | Long status URL makes the page 422 px wide |

### B. Usable but poor
- **Wide tables, actions off screen** with no visible cue: Team (role, remove), Account signed-in devices,
  Tenant data and audit, History, staff Organizations, Operations (3 tables), Plans, Signups, Members, Bots,
  client detail, Channels overview.
- **iOS zoom on focus:** inputs and selects under 16 px (bot settings 15, members 8, inbox 7, contact 7,
  account 6, history 6, most other forms 1 to 4).
- **Small tap targets** (under 32 px high): account 14, overview 10, new automation 10, inbox 7, bot settings 7.
- **Assistant button** floats over content (status badges, cards, list counters, text fields).
- **Bot settings** is about 8,200 px tall; its section menu scrolls sideways with no cue.
- **Setup checklist** repeats at the top of the overview, bot and automation pages and pushes the page's own
  content below the first screen.
- Channel and bot tab rows wrap to two or three lines.

### C. Found on the way, not a mobile issue
Staff **Channels** (`/platform/channels`) shows "Unexpected server error": `StaffConnectionOut.many_base_url`
is a required string, but native connections store it as null (`api/app/channels/router.py`). Very likely the
same in production. Proposed as a separate fix.

## 5. Page inventory

OK = fits and usable apart from the shared items in 4B. Numbers refer to 4A.

| Area | Pages | State |
|---|---|---|
| Public | `/` , login, register, forgot, reset, verify email, accept invite, privacy, terms, opt-in, moved | OK |
| Public | data deletion | #6 |
| Widget | frame | OK; sample page only checked signed in (redirects) |
| Account | account, AI approvals (empty), accounts, connect assistant / Instagram (error states only) | account: tables, targets, zoom; others OK |
| Workspace | organizations, overview, setup, insights, assistant | OK; checklist and floating button |
| Bots | list, overview, knowledge (all tabs reachable), playground, install | OK; checklist pushes content |
| Bots | settings | long page, zoom |
| Bots | conversations, one conversation | list #4; thread OK |
| Conversations | inbox list | OK; zoom |
| Conversations | open conversation | #1, #2 |
| Conversations | history | #4 |
| Contacts | list, add dialog, people across channels | OK |
| Contacts | profile | #3 |
| Channels | channels, WhatsApp (contacts, import dialog, templates, campaigns, new campaign, QR, health), Facebook (campaigns, Pages), Instagram (accounts, one account, automations) | OK with empty data; tabs wrap |
| Automations | list, new | OK; long, small targets |
| Settings | billing, plans, payment needed, request a change | OK |
| Settings | data and audit, members | tables; members #4 |
| Staff | organizations, operations, audit, plans, signups, change requests, leads, messages, logs, many, member detail, client detail, Instagram pages | tables scroll sideways |
| Staff | bots, members | #5 |
| Staff | channels | server error (4C) |

**Not verified** (no data or token locally): automation detail, WhatsApp campaign detail, staff Instagram
campaign detail and stats, valid invite / reset / opt-in / consent links, MFA screens, filled Facebook and
Instagram lists, most confirm dialogs, on-screen keyboard behaviour, landscape, iOS Safari, a real device.
Phase 0 adds data for the first group.

## 6. Shared fixes

1. **Navigation:** keep the drawer. Larger rows and close button; channel and bot tabs become one
   swipeable row with an edge fade and the active tab scrolled into view; assistant button respects the safe
   area and moves out of the way in the inbox, editors and playground (entry stays in the top bar and drawer).
2. **Tables:** one change in the shared components (`DataTable` in `lib/ui.tsx`, `RecordTable`,
   `components/ui/table.tsx`): below 640 px each row is a card with label, value and its actions visible.
   Plain comparison tables (quota limits) may keep sideways scroll with a fade. Contain screen-reader labels
   so the page itself never scrolls sideways.
3. **Forms:** single column below 640 px; `min-width: 0` on fields; 16 px text in inputs on touch devices;
   44 px controls on touch devices (desktop unchanged); Save bar pinned above the keyboard and safe area.
4. **Dialogs:** full-width bottom sheets on phones, scrolling body, actions always visible.
5. **Inbox:** list, then full-screen thread; one-line header (Back, name, main action, "more" menu); details
   as a sheet with everything the desktop pane has; composer fixed to the bottom using dynamic viewport height.
6. **Editors** (bot settings, knowledge, automation, campaign): section picker instead of the long menu,
   collapsible sections, preview reachable by a toggle, checklist collapsed to one line on phones.
7. **Rules:** logical CSS only (keeps RTL), one breakpoint set (640 and 900 px) for new rules, no
   device-specific pages or duplicate components.

## 7. Phases (one branch and draft PR each, in this order)

| Phase | Content | Done when |
|---|---|---|
| 0 | Phone test harness: `playwright.mobile.config.ts` (360 and 430 px, touch) over every route with seeded data: no sideways page scroll, no input under 16 px, no control off screen, screenshots | Fails today exactly on the items above |
| 1 | Shared foundations: 4A #3 to #6, table containment, input size, tap targets, assistant button, tab rows | Harness overflow and input checks pass on all routes |
| 2 | Inbox and conversation: 4A #1, #2, sheet, composer | Phone spec does reply, internal note, take over, return to AI, resolve, assign, tag, open contact |
| 3 | Tables as cards with all actions | Phone spec does role change, remove member, sign out device, job retry |
| 4 | Forms, dialogs, editors, checklist | Phone spec saves bot settings, uploads knowledge, creates contact, automation and campaign draft |
| 5 | Remaining client pages: channels with filled data, insights, account, approvals | Harness with filled fixtures, screenshots reviewed |
| 6 | Staff console | Phone spec covers create organization, bot and user; change a plan |
| 7 | Widget on a real host page, public pages, final sweep | Full harness, then the owner walks a checklist on a real iPhone and Android |

Every phase also runs: typecheck, lint, `check:logical-css`, unit tests, and the existing specs for the files
it touched (desktop, no full suite), with before/after screenshots at 360, 430 and 1280 px. Deploy only when
the owner approves; Phases 1 and 2 are worth deploying on their own.

## 8. Questions for the owner
1. Is the Many dashboard out of scope, as proposed?
2. Staff console on phones: full card layouts (proposed, Phase 6) or only "nothing broken, tables scroll"?
3. Which phone will you test on (iPhone, Android, both)?
