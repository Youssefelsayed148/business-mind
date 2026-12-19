# Staging deploy report — 2026-12-10 (untracked, no secrets)

Server: root@galaxy (vmi2934396), /opt/business-mind. Clock: "System clock synchronized: no".

## Commits
- Local main = server main = 1c2275127e298d52443b2a8cb3b00a3dfc27930f (PR #87 merge 1c22751).
- `python scripts/check_instagram_frozen.py` -> OK: 5 frozen Instagram files identical to origin/main.

## Env files (names only)
- Only env files: server `/opt/business-mind/.env.unified`, `.env.many`, `.env.saas` (all mode 600). Locally only `.env.unified`.
- `.env.saas` set: CHANNEL_SECRET_ENCRYPTION_KEYS, EMBEDDING_PROVIDER(openai), CHAT_OPENAI_API_KEY, CHAT_OPENAI_MODEL,
  CHAT_OPENROUTER_API_KEY, CHAT_FREE_MODEL_CHAIN, DATA_UNIFICATION_ENABLED(false), SELF_SERVE_SIGNUP(true),
  CHANNEL_AUTO_DELEGATE_ENABLED(false), CHANNEL_SAAS_PUBLIC_URL, SSO_SIGNING_KEY_PEM, SSO_SIGNING_KID, MFA_SECRET_ENCRYPTION_KEYS.
- `.env.saas` not set (Meta): META_APP_ID, META_APP_SECRETS, META_WEBHOOK_VERIFY_TOKEN, META_TOKEN_ENCRYPTION_KEYS,
  META_PUBLIC_BASE_URL, WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID, FACEBOOK_LOGIN_CONFIG_ID, INSTAGRAM_UNIFIED_CONFIG_ID,
  INSTAGRAM_APP_ID, INSTAGRAM_APP_SECRET, INSTAGRAM_OAUTH_REDIRECT_URI, META_NATIVE_ENABLED.
- `.env.many`: OPENAI_API_KEY empty. `.env.unified`: CERTBOT_WEBROOT/LETSENCRYPT_DIR absent (fine with EDGE_MODE=proxied).
- Flags true in .env.unified (owner accepted): IDENTITY_V2_ENABLED, SSO_ISSUER_ENABLED, MANY_PROXY_ENABLED, SSO_ASSERTION_ENABLED.

## Preflight
`scripts/staging/preflight.sh` -> PREFLIGHT PASSED (NOTEs for the four identity/SSO flags).

## Deploy
`scripts/staging/deploy.sh --backup-dir /opt/business-mind/backups` -> exit 1 at the outside check:
SUMMARY 14 passed, 3 failed. The 3 FAILs: port 80 redirect returns 308 (Caddy) where check_outside.py expects 301.
Redirect target is correct https. All containers up; nginx, saas-api, saas-web healthy.
SaaS alembic current: 0048_meta_instagram_messaging (head). /ready on api host 200.

## Still missing
- Meta values in .env.saas (above), then Meta dashboard setup.
- Server clock sync.
- Check script expects 301; Caddy sends 308 (code/config decision, not changed).
- Mailer: code supports only `console`; emails appear in saas-api logs only.

## Meta values pass (later same day)
- .env.saas (server): added Meta block; filled by Claude: META_APP_ID, 3 config ids, META_PUBLIC_BASE_URL,
  INSTAGRAM_OAUTH_REDIRECT_URI, generated META_WEBHOOK_VERIFY_TOKEN + META_TOKEN_ENCRYPTION_KEYS (never printed).
  Owner typed META_APP_SECRETS. INSTAGRAM_APP_ID/SECRET empty (app is unified-login only). Backups .env.saas.bak.*.
- Preflight: PREFLIGHT PASSED. Redeploy: containers healthy, saas-api "Application startup complete",
  outside check same 3 FAIL (308 vs 301). /health 200.
- Webhook handshake with wrong token: 404 {"detail":"Not Found"} (expected: META_NATIVE_ENABLED=false hides the route).
- Next: META_NATIVE_ENABLED=true (owner decision) -> redeploy -> wrong-token check -> register webhook in Meta.
- META_NATIVE_ENABLED=true (owner approved). Preflight PASSED; redeploy: saas-api healthy, startup complete;
  outside check same 3 FAIL (308 vs 301). Wrong-token handshake: 403 FORBIDDEN (challenge not echoed) -> PASS.
  Webhook ready for owner to register in Meta. Server clock still not synchronized.
