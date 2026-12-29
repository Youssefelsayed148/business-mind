> Written before ManyOsirisChat was removed. Steps and names that refer to it no longer apply.

# Meta test app for staging (Business Mind)

Status: created 2026-12-05 through the Meta developer tools connector, with the owner's approval of each step.
The live apps (ManyOsirisChat and the others) were only read, never changed. The app ID is not recorded in this
public repository; it is in the owner's Meta dashboard and the session chat.

## Done (observed through the connector)
| Step | Result |
|---|---|
| Create app "Business Mind Test" (development mode) | created |
| Link to the owner's business portfolio (the same one that owns the live app) | linked, access CONFIRMED |
| Use cases: Messenger, Instagram, WhatsApp | all three added, no warnings |

Layout decision (owner): ONE app for all three channels, to keep testing simple.

## One app, two ID/secret pairs (updated 2026-12-05)
The live setup also sits in one Meta app (ManyOsirisChat) with the Instagram use case: its `META_APP_ID` in the owner's old env file
is NOT the app's own ID, which points to the separate Instagram app ID that the Instagram use case carries (inferred, not verified in the dashboard).
So the new single app maps the same way:
- `META_APP_ID` / `META_APP_SECRET`: the Instagram app ID and secret, from the Instagram use case settings of the staging app.
- `FACEBOOK_APP_ID` / `FACEBOOK_APP_SECRET`: the staging app's own ID and its secret from Settings, Basic.
- `FACEBOOK_LOGIN_CONFIG_ID`: a new Facebook Login for Business configuration created in the staging app.
First test is still an Instagram message: a 403 on `/webhooks/meta` means the wrong secret was used.

## Owner steps for Many (the connector cannot do these)
D8: Many is switched off. This section, the read-only check and checklist A below are kept as history; the
steps to follow are in "Native Meta on the SaaS API".
These steps set up Many (`.env.many`, `MANY_HOST`). They are valid only until D8 switches Many off; the native
steps in the next section replace them.
1. App Dashboard, Settings: copy the app secret (needs re-authentication). Put it only in `.env.many` on the server, never in git or chat.
2. Settings, Basic: privacy policy and terms URLs on the new host, data deletion URL, app domain.
3. OAuth redirect: `https://<MANY_HOST>/meta/connect/callback`. Deauthorize and data-deletion callbacks: `https://<MANY_HOST>/meta/compliance/facebook/...` and `.../instagram/...` (paths in `docs/meta-app-review-submission.md`).
4. Add test people (roles), a test Facebook Page, a test Instagram professional account, and the WhatsApp test number.
5. Webhooks, only AFTER staging answers over HTTPS: callback `https://<MANY_HOST>/webhooks/meta`, a NEW verify token (the same value as `META_WEBHOOK_VERIFY_TOKEN` in `.env.many`).
   Fields: Page `messages`, `messaging_postbacks`, `feed`; Instagram `comments`, `messages`, `messaging_postbacks`; WhatsApp account `messages` and the template and account fields the live app uses. Compare with the live subscriptions (read-only) before copying.
6. Keep the app in development mode. Do not submit for App Review from staging.

## Native Meta on the SaaS API (replaces the Many steps at cutover)
Since Phase D the SaaS API talks to Meta itself. Every value below goes in `.env.saas` (names are in
`.env.saas.staging.example`), never in git or chat. `<API_HOST>` is the SaaS API host, `<WEB_HOST>` the web host.

| Meta dashboard field | Value |
|---|---|
| Webhook callback URL (Page, Instagram, WhatsApp) | `https://<API_HOST>/api/meta/webhook` |
| Webhook verify token | a NEW random value, the same as `META_WEBHOOK_VERIFY_TOKEN` |
| Deauthorize callback | `https://<API_HOST>/api/meta/compliance/deauthorize` |
| Data deletion callback | `https://<API_HOST>/api/meta/compliance/data-deletion` (status page: `/api/meta/compliance/status/{code}`) |
| Instagram OAuth redirect URI | `https://<WEB_HOST>/connect/instagram`, the same as `INSTAGRAM_OAUTH_REDIRECT_URI` |
| Allowed domains for the JavaScript SDK (Facebook Login and WhatsApp Embedded Signup) | `<WEB_HOST>` |
| Facebook Login for Business configuration | its id in `FACEBOOK_LOGIN_CONFIG_ID` |
| WhatsApp Embedded Signup configuration | its id in `WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID` |
| Instagram "API setup with Unified login" configuration | its id in `INSTAGRAM_UNIFIED_CONFIG_ID` |

Other `.env.saas` names: `META_APP_ID`, `META_APP_SECRETS` (comma list, newest first, for rotation),
`META_TOKEN_ENCRYPTION_KEYS` (Fernet keys, newest first), `META_PUBLIC_BASE_URL` (`https://<API_HOST>`),
and only for Instagram Login (not Unified) `INSTAGRAM_APP_ID` and `INSTAGRAM_APP_SECRET`.
With `META_NATIVE_ENABLED=true` in production the API refuses to start unless the app id, secrets, verify token and an
https public base URL are set.

Subscriptions are made by the API when an account connects (`subscribed_apps`): Page `messages`,
`messaging_postbacks`, `feed`; Instagram `comments`, `messages`, `messaging_postbacks`, `message_reactions`;
WhatsApp per WABA. In the dashboard, tick the same fields on the webhook product.

The Facebook Login configuration (`FACEBOOK_LOGIN_CONFIG_ID`) must issue a **user access token**: the
code rejects any other type, and Meta cannot change the token type of an existing configuration.

Permissions the native code uses (development mode needs no App Review; role holders only):
- WhatsApp: `whatsapp_business_messaging`, `whatsapp_business_management`, `business_management`.
- Facebook Page: `pages_show_list`, `pages_messaging`, `pages_manage_metadata`, `pages_read_engagement`,
  `pages_manage_engagement`, `pages_read_user_content` (Meta requires it for the previous one; the
  "Manage everything on your Page" use case provides both).
- Instagram Unified (the only setup the staging app has): `instagram_basic`, `instagram_manage_messages`,
  `instagram_manage_comments`. The Instagram Login names `instagram_business_*` apply only if that setup is added later.
  For direct messages the same configuration also needs `pages_show_list`, `pages_manage_metadata`,
  `pages_messaging`, `pages_read_engagement` and the **Pages** asset: connect subscribes the account's linked
  Facebook Page with `messages`, and Meta sent no Instagram DM webhook until the Page was subscribed with a
  token that carried these (seen 2026-12-13). Accounts connected earlier must be reconnected.

Order:
1. Deploy main with every flag off (`scripts/staging/preflight.sh`, then `scripts/staging/deploy.sh`).
2. Fill the dashboard fields above except the webhook; put the values in `.env.saas`.
3. Register the webhook only once `https://<API_HOST>/api/meta/webhook` answers over HTTPS.
4. Turn `META_NATIVE_ENABLED` on, connect one test account per channel, send one test message each.
5. Cutover (D7, D6, D8) follows `docs/cutover/CUTOVER-DAY.md` once that PR is merged. Until D8, the webhook may stay on
   Many's `/webhooks/meta`; after D8 the retired Many host forwards that path to the API as a safety net.

## Server side
Follow `docs/staging/6B-shared-vm-caddy.md`. Since D8 every Meta value goes in `.env.saas`; there is no `.env.many`. Staging must never receive live customer traffic.

## Read-only check 2026-12-09 (developer tools connector, nothing changed)
App "Business Mind Test" (ID in the owner's dashboard, not recorded here), compared with the live ManyOsirisChat app.

| Setting | Business Mind Test | Live ManyOsirisChat (reference) |
|---|---|---|
| Mode | development, not live | live |
| Use cases | Messenger, Instagram, WhatsApp | (not read) |
| Privacy policy / terms URL | **not set** | set (`/privacy`, `/terms` on the live host) |
| Data deletion URL | **not set** | not set |
| App domains | **not set** | the live host |
| OAuth redirect URIs | **none** | `https://<live host>/meta/connect/callback` |
| Deauthorize callback | **not set** | `https://<live host>/meta/compliance/facebook/deauthorize` |
| JS SDK host domains | **none** | the live host |
| Webhook subscriptions | **none** | `page`: `messages`, `messaging_postbacks`, `feed`; `whatsapp_business_account`: `account_alerts`, `account_review_update`, `account_update`, `calls`, `message_template_quality_update`, `message_template_status_update`, `messages`, `phone_number_name_update`, `phone_number_quality_update`, `security` |
| Require app secret / 2FA | off / off | not read |
| Contact email verified | no | no |
| Compliance | compliant, 0 violations, 0 required actions | not read |
| App Review | UNSUBMITTED; every requested permission (`pages_show_list`, `pages_manage_metadata`, `pages_messaging`, `business_management`, `whatsapp_business_messaging`, `whatsapp_business_management`, `public_profile`) still has steps open; business verification passes | not read |

Not exposed by the connector (owner reads them in the dashboard): the app secret, the Instagram app ID and secret from the Instagram use case, `FACEBOOK_LOGIN_CONFIG_ID`, and the Instagram webhook fields (the live app has no `instagram` subscription listed; add one for `comments`, `messages`, `messaging_postbacks` on the staging app only after HTTPS answers).
The review status call reported both "UNSUBMITTED" and "cannot submit while a previous submission is in review"; unexplained, not acted on.

### Exact values still to set (owner)
On the server (`.env.many`, `.env.saas`, never in chat or git):
1. `META_APP_ID` and `META_APP_SECRET`: the **Instagram** app ID and secret (Instagram use case, API setup). On the VM `META_APP_ID` currently equals the Facebook app ID, which is wrong.
2. `FACEBOOK_APP_SECRET`: Settings, Basic, "App secret" (`FACEBOOK_APP_ID` already matches the staging app).
3. `FACEBOOK_LOGIN_CONFIG_ID`: a Facebook Login for Business configuration in the staging app (new variable, add the line).
4. `OPENAI_API_KEY` (`.env.many`), `CHAT_OPENAI_API_KEY` and `CHAT_OPENAI_MODEL` (`.env.saas`): a key with a spend limit.
At Meta (staging app, names from `docs/staging/6B-shared-vm-caddy.md`; `MANY_HOST` is `many.business-mind.theosirislabs.com`):
5. Privacy policy `https://<MANY_HOST>/privacy`, terms `https://<MANY_HOST>/terms`, data deletion `https://<SAAS_WEB_HOST>/data-deletion` (that page lives in the SaaS web app; `/privacy` and `/terms` exist on both hosts, the live app uses the Many ones), app domains `<MANY_HOST>` and `<SAAS_WEB_HOST>`, contact email verified.
6. OAuth redirect `https://<MANY_HOST>/meta/connect/callback`; deauthorize `https://<MANY_HOST>/meta/compliance/facebook/deauthorize` (Instagram: `/meta/compliance/instagram/deauthorize` and `/data-deletion`); JS SDK host `https://<MANY_HOST>/`.
7. Webhooks only after Phase 3 answers over HTTPS: `https://<MANY_HOST>/webhooks/meta` with the new `META_WEBHOOK_VERIFY_TOKEN`; same fields as the live app's `page` and `whatsapp_business_account` rows above, plus Instagram `comments`, `messages`, `messaging_postbacks`.

### How the live app is set up (read-only, same day)
- Settings pattern to copy: privacy and terms on the Many host, base domain and JS SDK domain the Many host, one OAuth redirect `/meta/connect/callback`, Facebook deauthorize `/meta/compliance/facebook/deauthorize`, no data deletion URL set (the staging app should set one: `<SAAS_WEB_HOST>/data-deletion`). The routes exist in `backend/app/api/routes_meta_compliance.py` (POST, signed request) and `routes_meta.py`.
- Live app permissions: only `openid` and `instagram_basic` are live with advanced access; every other requested permission (messaging, WhatsApp, Instagram business) shows REJECTED with no reason text. Staging does not need review: development mode with role holders as testers works without advanced access.
- Webhooks on the live app: `page` and `whatsapp_business_account` only, both to `https://<live host>/webhooks/meta`. No Instagram subscription is listed through the connector.
- The connector has no tool that writes app settings (privacy, redirect, domains, deauthorize); only webhooks, use cases, business link and App Review items can be changed. Those settings are dashboard steps for the owner.

## Launch checklist (from the connector, 2026-12-09)
### A. Staging works (development mode, role holders only, no App Review)
| # | Item | Who | State |
|---|---|---|---|
| 1 | Server secrets: `.env.many` (`META_APP_SECRET`, `FACEBOOK_APP_SECRET`, `OPENAI_API_KEY`, new `FACEBOOK_LOGIN_CONFIG_ID`, new `WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID`), `.env.saas` (`CHAT_OPENAI_API_KEY`, `CHAT_OPENAI_MODEL`) | owner | open |
| 2 | Instagram: the staging app only has "API setup with Unified login" (no Instagram app ID exists). Needs the flagged Unified path in code (`INSTAGRAM_UNIFIED_LOGIN`, branch `claude/instagram-unified-login-2026-12-09`), then `META_APP_ID`/`META_APP_SECRET` = the Meta app's own ID and secret | Claude (code), owner (dashboard) | in progress |
| 3 | Dashboard, Instagram use case, Unified login: Create new configuration, Use this configuration, redirect URL `https://many.business-mind.theosirislabs.com/meta/connect/callback`, add the test Instagram professional account as Instagram Tester | owner | open |
| 4 | Dashboard, Facebook Login for Business: configuration with the Page permissions (gives `FACEBOOK_LOGIN_CONFIG_ID`) | owner | open |
| 5 | Dashboard, WhatsApp: test number and Embedded Signup configuration (gives `WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID`) | owner | open |
| 6 | Dashboard, Messenger use case: customise, test Page with the owner as role holder | owner | open |
| 7 | Settings, Basic: privacy, terms, data deletion, app domains, verified contact email (values above) | owner | open |
| 8 | Phase 2 rebuild so `/data-deletion` exists and the new env is read | Claude, after 1 | blocked on 1 |
| 9 | Webhooks through the connector: `page` (`messages`, `messaging_postbacks`, `feed`), `whatsapp_business_account` (the live app's 10 fields), `instagram` (`comments`, `messages`, `messaging_postbacks`, `message_reactions`). Meta calls `/webhooks/meta` with the verify token, so the new stack must already be running with that token | Claude, after 8 | blocked on 8 |
| 10 | Staging smoke test (docs/LOCAL-UI-TEST.md rows) and the test messages of docs/staging/6E | both | after 9 |

### B. Going live later (not for staging)
Read from the connector for "Business Mind Test": App Review is UNSUBMITTED and `can_submit` is false; the privacy policy is missing; business verification passes; compliance is clean. Requested permissions and their open steps (all still open): `pages_show_list` (use case, screencast, data use checkup), `pages_manage_metadata`, `pages_messaging` (also a test Page), `business_management`, `whatsapp_business_messaging`, `whatsapp_business_management` (each also an API pre-check) and `public_profile` (data use checkup).
Not yet in the request: Unified Instagram uses `instagram_basic`, `instagram_manage_messages`, `instagram_manage_comments` (not the `instagram_business_*` names the old flow used) and the Human Agent feature for replies after 24 hours. Add them with the connector's `add_to_app_review` (a draft, never submits) only when the owner decides to go for review.
Then: screencasts per permission, data use checkup, app icon and category, live mode. The live ManyOsirisChat app shows the same REJECTED labels with no reasons, so those labels look like the default for permissions that were never granted, not a verdict.
