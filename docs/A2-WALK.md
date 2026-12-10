# A2: walk of every client screen (post-Phase D, on mocks)

Report only: nothing in the app was fixed in this lane. Date: 2026-12-10.
Branch `claude/pa-a2-walk-exit-demo-2026-12-10` (from d1a, then merged with d1a `8ab46e6`
so the D5b/D5c Instagram work is included).

## Setup

- API: `modules/saas/apps/api`, uvicorn on `127.0.0.1:8118`, plus the job worker, both
  started by an uncommitted launcher in the session scratchpad. Settings were passed only
  as environment variables (no .env read; `ENVIRONMENT=test` makes `get_settings` skip it):
  `DATABASE_URL` -> host `127.0.0.1:55480`, database `a2_walk_test` (throwaway),
  `META_NATIVE_ENABLED=true`, `SELF_SERVE_SIGNUP=true`, `SIGNUP_CREATOR_OWNER=true`,
  `IDENTITY_V2_ENABLED=true`, chat and embedding stubs, `MAILER_BACKEND=console`,
  `COOKIE_SECURE=false`. The Meta token key, app secret and verify token were generated
  in-process for the run and never written anywhere.
- Graph was blocked: `HttpxGraphTransport.__init__` was patched to log and raise. The log
  file stayed empty for the whole walk (no screen tried to call Meta on load; the worker's
  scheduled jobs did not either).
- `alembic upgrade head` on `a2_walk_test`: first `0049_plans_entitlements`, after the d1a
  merge `0048_meta_instagram_messaging`.
- Web: `modules/saas/apps/web`, `next dev` on `127.0.0.1:3118` with
  `API_PROXY_TARGET=http://127.0.0.1:8118`. Playwright (temporary uncommitted config,
  Chromium at `/opt/pw-browsers/chromium`, 1280x800, deviceScaleFactor 1) signed up a new
  user through the real `/register` form, then opened every route and recorded the final
  URL, the API statuses, console errors and the page text.
- Pass 1 ("before"): flags above only, no channel account.
- Pass 2 ("after"): also `ONBOARDING_WIZARD_ENABLED=true` and
  `CLIENT_OWNED_BOTS_ENABLED=true`, and fake native accounts seeded with
  `scripts/dev_seed_native_meta.py --tenant <id>` (WhatsApp number +1 555-010-0199,
  Facebook Page "Walk test Page", Instagram `@walk_test_ig`; no tokens stored; the script
  refuses any database whose name does not end in `_test`).
- `ENTITLEMENTS_ENFORCED`, data unification and the assistant stayed off in both passes.

## Results

State: works / empty (renders, nothing to show) / broken / missing. "Pass 2" unless stated.

| Screen | Route | State | Notes |
|---|---|---|---|
| Sign-up | `/register` | works | Creates the user, then the organization through `POST /provisioning/self-service`; the new user is Owner (sidebar shows "FREE · Owner"). |
| Org selector (after sign-up) | `/app` | **broken** | Blank page for every non-staff user. `/register` pushes to `/app`; `app/app/layout.tsx` returns `null` while capabilities load, and `useCapabilities(undefined)` stays `loading` forever without a tenant segment. Opening `/app/<tenant>` directly works. Screenshot `02-after-signup.png`. |
| Overview | `/app/<t>` | works | KPIs at 0. Pass 2 shows the "Set up your workspace, 2 of 5 steps done" card. |
| Setup checklist | `/app/<t>/setup` | works (pass 2) | Pass 1: "The setup guide is not available." (onboarding flag off, `/onboarding/<t>` 404). Pass 2: 5 steps, name and channels done. Breadcrumb wrongly says "Conversations". |
| Channels | `/app/<t>/channels` | partial | Native Instagram and Facebook panels work (connected accounts, bot switch, Disconnect, Delete). No native WhatsApp section at all. Bottom section (Many proxy) shows "This page is not available yet." after three 404s on `/many/orgs/<t>/{whatsapp,facebook,org-channels}/accounts`. |
| Channels (native shell) | `/app/<t>/channels/native` | works | Not in the menu (its own comment says it is to be removed). |
| WhatsApp | `/app/<t>/whatsapp` | works | Redirects to Contacts. Pass 1: "No WhatsApp number is connected. Connect a number from Channels", but Channels has no WhatsApp connect (see findings). |
| WhatsApp contacts | `/app/<t>/whatsapp/contacts` | empty | Shows the number +1 555-010-0199; no contacts. |
| WhatsApp templates | `/app/<t>/whatsapp/templates` | empty | "Sync Meta" button would call Meta: not clicked. |
| WhatsApp QR codes | `/app/<t>/whatsapp/qr-codes` | empty | Renders with the number. |
| WhatsApp campaigns | `/app/<t>/whatsapp/campaigns` | empty | List renders. |
| WhatsApp new campaign | `/app/<t>/whatsapp/campaigns/new` | works | Form renders. |
| WhatsApp health | `/app/<t>/whatsapp/health` | works | "Campaigns blocked: Number health not checked yet". "Refresh from Meta" would call Meta: not clicked. |
| Facebook | `/app/<t>/facebook` | works | Redirects to `/facebook/campaigns`, which points to Automations. |
| Facebook Pages | `/app/<t>/facebook/pages` | works | Seeded Page listed as Connected. "Connect Facebook" would go to Meta: not clicked. |
| Instagram | `/app/<t>/instagram` | works | Pass 1 (before the d1a merge): 404, pending D5c. Pass 2: redirects to Accounts. |
| Instagram accounts | `/app/<t>/instagram/accounts` | works | `@walk_test_ig` Connected, login choice, bot switch. "Connect Instagram" would go to Meta: not clicked. |
| Instagram account detail | `/app/<t>/instagram/accounts/<id>` | works | Renders the detail (the posts list was not checked). |
| Instagram automations | `/app/<t>/instagram/automations` | empty | No automations. |
| Instagram callback | `/connect/instagram` | works | Without a code: "Instagram was not connected ... Start the connection again from Channels". |
| Bots | `/app/<t>/bots` | works (pass 2) | Pass 1: redirects to Overview (client-owned bots off). Pass 2: list with 1 of 1 bots (free plan). |
| Bot overview / conversations | `/app/<t>/bots/<b>/overview`, `/conversations` | works | Both passes. |
| Bot knowledge, settings, playground, install | `/app/<t>/bots/<b>/{knowledge,settings,playground,install}` | works (pass 2) | Pass 1: redirect to Overview. Knowledge upload was not exercised. |
| Contacts | `/app/<t>/contacts` | empty | `customer-links` 404 (data unification off), the page still renders. |
| People across channels | `/app/<t>/contacts/links` | empty | "This view is not turned on for your workspace yet." (data unification off). |
| Inbox | `/app/<t>/inbox` | empty | No conversations in the walk. The API path is covered by the exit-demo test. |
| Conversations | `/app/<t>/conversations` | empty | |
| Automations | `/app/<t>/automations` | works | "No comment automations yet" plus the new automation form with the seeded Page and account. |
| Insights | `/app/<t>/analytics` | empty | Zeros. |
| Assistant | `/app/<t>/assistant` | empty | Assistant off: `/assistant/<t>/status` 404, nothing to use. |
| Team | `/app/<t>/settings/members` | works | Invite form renders. |
| Tenant data and audit | `/app/<t>/settings/data` | works | |
| Request a change | `/app/<t>/settings/requests` | works | |
| Billing, Upgrade, Payment needed | `/app/<t>/settings/{billing,upgrade,payment-needed}` | hidden (as expected) | "Plans and billing are not turned on for this organization." No menu entry while `ENTITLEMENTS_ENFORCED` is off. |
| Account | `/account` | works | |

## Findings (not fixed here)

1. **`/app` is blank after sign-up** (broken): see the table. A new customer's first screen
   after `/register` is empty.
2. **No native WhatsApp connect UI** (missing): no web page calls
   `GET /tenants/<t>/meta/whatsapp/connect/start` or `POST .../connect/callback`. The
   WhatsApp pages send the user to Channels, which has no WhatsApp section. The API
   flow itself works (see `docs/PA-EXIT-DEMO.md`).
3. **Many-proxy section on Channels** (broken with the Many proxy off): three 404s and
   "This page is not available yet." under the native panels.
4. **WhatsApp inbound messages from the webhook are dropped** (bug, found by the exit
   demo, see `docs/PA-EXIT-DEMO.md`): the receiver stores `{sender_wa_id, text, ..., raw}`
   while `app/meta/whatsapp/processors.parse_message` reads `payload["message"]` or the raw
   object and logs "invalid WA ID".
5. Every tenant page logs a React "Encountered two children with the same key" warning
   (shell). The setup page breadcrumb says "Conversations".
6. Expected 404s with the flags off: `/tenants/<t>/entitlements` and
   `/assistant/<t>/status` on every page; `/onboarding/<t>` before the wizard flag;
   `customer-links`, `customer-overview`, `erasure-cases` (data unification).

Buttons that would call Meta and were not clicked: Sync Meta (templates), Refresh from Meta
(health), Connect Facebook, Connect Instagram.

## Screenshots

`docs/ui-screenshots/a2/`: `01-register.png`, `02-after-signup.png` (blank `/app`), and
pass 2 `after-overview`, `after-setup`, `after-channels`, `after-whatsapp-health`,
`after-facebook-pages`, `after-instagram-accounts`, `after-connect-instagram`,
`after-bots`, `after-automations`, `after-settings-billing`.
