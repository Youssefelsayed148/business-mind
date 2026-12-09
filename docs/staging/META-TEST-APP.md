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
