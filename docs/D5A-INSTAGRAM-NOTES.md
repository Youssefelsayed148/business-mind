# D5a Instagram connect and accounts: decisions

Package `modules/saas/apps/api/app/meta/instagram/` (router, graph, client, tokens). No migration:
`channel_connections` already allows channel `instagram`, and `meta_channel_accounts`,
`channel_credentials`, `oauth_states` and `meta_grants` already allow platform/provider `instagram`.

1. **Two login modes, chosen per connect.** `GET .../meta/instagram/connect/start?login=unified|instagram`
   (default: Unified Login when configured). The mode is stored on the account
   (`meta_channel_accounts.settings.login`) and decides the media host and whether the token is
   refreshed. Many had one global flag (`INSTAGRAM_UNIFIED_LOGIN`) for the whole deployment.
2. **Callback is a POST from the web, not a Meta redirect to the API.** Meta sends the browser to
   `INSTAGRAM_OAUTH_REDIRECT_URI` (a web page, built in D5c) with `code` and `state`; the page posts
   both to `POST .../connect/callback` (tenant-scoped, CSRF). The redirect URI used in the code
   exchange is taken from the stored state, never from the browser. Same shape as the Facebook and
   WhatsApp lanes. D5c built that page at `/connect/instagram` on the web host (so
   `INSTAGRAM_OAUTH_REDIRECT_URI=https://<web host>/connect/instagram`); the organization and
   the page to return to are kept in the tab's sessionStorage under the state by `connect/start`.
3. **New settings** (all optional, default blank): `INSTAGRAM_UNIFIED_CONFIG_ID`,
   `INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET` (Instagram Login app; blank falls back to `META_APP_ID`
   and the first `META_APP_SECRETS` entry), `INSTAGRAM_OAUTH_REDIRECT_URI`. Not added to any env file.
4. **Hosts.** Instagram Login needs `api.instagram.com` and `graph.instagram.com`; the shared
   `HttpxGraphTransport` is pinned to `graph.facebook.com`. `instagram/client.py` adds a subclass pinned
   to one of four fixed bases (no host comes from input); tests swap `transport_factory` for a
   `MockGraphTransport`. The shared graph package is unchanged.
5. **Reconnect** is `connect/start?account_id=...`; the callback then touches only that account and
   answers 409 `RECONNECT_MISMATCH` if the login does not cover it (Many's separate
   `POST /accounts/{id}/reconnect` is folded into start).
6. **Conflicts** follow the Facebook lane (D0 decision 3): an account live in another organization is
   listed in `conflicts`; 409 only when nothing could be connected (Many answered 409 for the whole
   login).
7. **Token refresh** (`meta_instagram_token_refresh`, daily 03:30 UTC): Instagram Login tokens expiring
   within 10 days. Expired -> account `needs_reauth`, connection health `unhealthy`. Failed refresh of a
   still-valid token -> account stays `connected` (the token still works, as in Many) but is marked:
   connection health `degraded`, reason `instagram_token_refresh_failed`, `settings.token_refresh_failed_at`;
   a later success clears it. Unified tokens carry no expiry and are never refreshed.
8. **Compliance grant**: `save_grant(..., subject_namespace="unresolved")` with the client business id
   (Unified) or the app-scoped Instagram user id from the code exchange (Instagram Login).
9. **Not ported** (Business Mind bot owns them, D0 decision 4): Many's per-account vertical, AI profile,
   tone, daily cap, hand-off and cold-DM fields; only `ai_enabled`. The `/health` route is replaced by
   `health_status`, `health_reason` and `token_expires_at` on the account answer. Hard delete removes the
   connection and its cascades (conversations, messages, identities, events, grant); raw webhook
   payloads age out through the 30-day retention task instead of the per-entry scrub Many did.
