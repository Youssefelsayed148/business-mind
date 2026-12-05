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

## Open risk: one app instead of two
Live uses two apps: an Instagram-login app (`META_APP_ID`/`META_APP_SECRET`) and a main app (`FACEBOOK_APP_ID`/`FACEBOOK_APP_SECRET`).
It is NOT verified whether Instagram webhooks and Instagram login in a combined app are signed or authorised with the same
secret as Facebook and WhatsApp. In the Instagram use case settings the dashboard may show a separate Instagram app ID and secret.
If it does, put THAT pair in `META_APP_ID`/`META_APP_SECRET` and the main app pair in `FACEBOOK_APP_ID`/`FACEBOOK_APP_SECRET`.
First test: an Instagram test message; a 403 on `/webhooks/meta` means the wrong secret.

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
