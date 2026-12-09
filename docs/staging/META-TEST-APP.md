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

## Owner steps (the connector cannot do these)
1. App Dashboard, Settings: copy the app secret (needs re-authentication). Put it only in `.env.many` on the server, never in git or chat.
2. Settings, Basic: privacy policy and terms URLs on the new host, data deletion URL, app domain.
3. OAuth redirect: `https://<MANY_HOST>/meta/connect/callback`. Deauthorize and data-deletion callbacks: `https://<MANY_HOST>/meta/compliance/facebook/...` and `.../instagram/...` (paths in `docs/meta-app-review-submission.md`).
4. Add test people (roles), a test Facebook Page, a test Instagram professional account, and the WhatsApp test number.
5. Webhooks, only AFTER staging answers over HTTPS: callback `https://<MANY_HOST>/webhooks/meta`, a NEW verify token (the same value as `META_WEBHOOK_VERIFY_TOKEN` in `.env.many`).
   Fields: Page `messages`, `messaging_postbacks`, `feed`; Instagram `comments`, `messages`, `messaging_postbacks`; WhatsApp account `messages` and the template and account fields the live app uses. Compare with the live subscriptions (read-only) before copying.
6. Keep the app in development mode. Do not submit for App Review from staging.

## Server side
Follow `docs/staging/6B-shared-vm-caddy.md`. The Meta values go in `.env.many` (see `.env.many.staging.example`). Staging must never receive live customer traffic.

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
