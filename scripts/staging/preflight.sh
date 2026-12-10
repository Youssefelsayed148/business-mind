#!/usr/bin/env bash
# Checks before a staging deploy. Changes nothing. Prints names, never values.
#   scripts/staging/preflight.sh
source "$(dirname "$0")/common.sh"
bad=0
fail() { echo "FAIL $*"; bad=1; }
ok() { echo "OK   $*"; }

[ -f "$ENV_FILE" ] && ok "$ENV_FILE exists" || { fail "$ENV_FILE missing (copy .env.staging.example)"; exit 1; }
mode=$(stat -c %a "$ENV_FILE"); [ "$mode" = "600" ] && ok "$ENV_FILE mode 600" || fail "$ENV_FILE mode is $mode, run chmod 600"
left=$(env_names_with_placeholder); [ -z "$left" ] && ok "no CHANGE_ME placeholder left" || fail "placeholders left in: $(echo $left | tr '\n' ' ')"
# --- secrets split by product (Phase 7, G-12): .env.unified is compose-only, never injected ---
for f in .env.many .env.saas; do
  if [ ! -f "$f" ]; then fail "$f missing (copy ${f}.staging.example)"; continue; fi
  m=$(stat -c %a "$f"); [ "$m" = "600" ] && ok "$f mode 600" || fail "$f mode is $m, run chmod 600 $f"
  l=$(env_names_with_placeholder "$f"); [ -z "$l" ] && ok "$f has no CHANGE_ME placeholder" || fail "placeholders left in $f: $(echo $l | tr '\n' ' ')"
done
if [ -f .env.many ]; then for n in "${SAAS_ONLY_NAMES[@]}"; do env_defines .env.many "$n" && fail "$n is a SaaS secret but is defined in .env.many"; done; fi
if [ -f .env.saas ]; then for n in "${MANY_ONLY_NAMES[@]}"; do env_defines .env.saas "$n" && fail "$n is a Many secret but is defined in .env.saas"; done; fi
for n in "${MANY_ONLY_NAMES[@]}" "${SAAS_ONLY_NAMES[@]}" "${SHARED_NAMES[@]}"; do
  env_defines "$ENV_FILE" "$n" && fail "$n is defined in $ENV_FILE, which is NOT injected into containers; move it to .env.many or .env.saas"
done
# --- Fernet keys: right shape is 44 URL-safe base64 characters ending in "=" (G-F2); a bad one starts fine and fails on first save ---
fernet_ok() { printf %s "$1" | grep -qE '^[A-Za-z0-9_-]{43}=$'; }
if [ -f .env.many ]; then
  k=$(grep -E '^TOKEN_ENCRYPTION_KEY=' .env.many | cut -d= -f2- || true)
  fernet_ok "$k" && ok "TOKEN_ENCRYPTION_KEY has the Fernet shape" || fail "TOKEN_ENCRYPTION_KEY is not a Fernet key (openssl rand -base64 32 | tr '+/' '-_')"
fi
if [ -f .env.saas ]; then
  ks=$(grep -E '^CHANNEL_SECRET_ENCRYPTION_KEYS=' .env.saas | cut -d= -f2- || true); good=1
  [ -n "$ks" ] || good=0
  for k in $(printf %s "$ks" | tr ',' ' '); do fernet_ok "$k" || good=0; done
  [ $good -eq 1 ] && ok "CHANNEL_SECRET_ENCRYPTION_KEYS has the Fernet shape" || fail "CHANNEL_SECRET_ENCRYPTION_KEYS must be one or more Fernet keys, comma separated"
  grep -qE '^EMBEDDING_PROVIDER=.+' .env.saas && ok "EMBEDDING_PROVIDER set in .env.saas" || fail "EMBEDDING_PROVIDER missing in .env.saas (production refuses to start without it)"
fi
rp=$(grep -E '^REDIS_PASSWORD=' "$ENV_FILE" | cut -d= -f2- || true)
if [ -z "$rp" ]; then fail "REDIS_PASSWORD missing in $ENV_FILE (openssl rand -hex 24)"
elif ! printf %s "$rp" | grep -qE '^[A-Za-z0-9]{24,}$'; then fail "REDIS_PASSWORD must be 24 or more letters and digits only (it is used inside a URL); it is not shown here"
else ok "REDIS_PASSWORD set (letters and digits, 24 or more)"; fi
git diff --quiet && git diff --cached --quiet && ok "working tree clean at $(git rev-parse --short HEAD)" || fail "uncommitted changes in the checkout"
"${COMPOSE[@]}" config -q 2>/dev/null && ok "compose config valid" || fail "compose config failed (run it by hand to read the error)"
for f in ca.pem ca-bundle.pem many-api.pem many-api.key saas-api.pem saas-api.key; do
  [ -r "$(grep -E '^PKI_DIR=' "$ENV_FILE" | cut -d= -f2-)/$f" ] || fail "PKI file missing: $f"
done
scripts/tls/check_internal_pki.sh "$(grep -E '^PKI_DIR=' "$ENV_FILE" | cut -d= -f2-)" 30 || bad=1
if [ "$EDGE_MODE" = proxied ]; then
  ok "EDGE_MODE=proxied: public TLS is the host's Caddy; no certbot certificate needed here"
  pp=$(grep -E '^PROXIED_PORT=' "$ENV_FILE" | cut -d= -f2- || true); pp="${pp:-18080}"
  if ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE "[:.]$pp$"; then
    "${COMPOSE[@]}" ps --format '{{.Service}}' nginx 2>/dev/null | grep -q nginx \
      && ok "port $pp is held by this stack's nginx" || fail "port $pp on this host is already in use (set PROXIED_PORT to a free port)"
  else ok "port $pp is free on this host"; fi
else
  le="$(grep -E '^LETSENCRYPT_DIR=' "$ENV_FILE" | cut -d= -f2-)"
  [ -r "$le/live/edge/fullchain.pem" ] && ok "edge certificate present" || fail "no $le/live/edge/fullchain.pem (certbot step in docs/staging/6A)"
fi
for flag in IDENTITY_V2_ENABLED SSO_ISSUER_ENABLED MANY_PROXY_ENABLED SSO_ASSERTION_ENABLED DATA_UNIFICATION_ENABLED; do
  src="$ENV_FILE"; [ "$flag" = "DATA_UNIFICATION_ENABLED" ] && src=.env.saas  # SaaS-only since Phase 7 (G-12)
  v=$(grep -E "^$flag=" "$src" 2>/dev/null | cut -d= -f2- || true)
  [ "${v:-false}" = "false" ] && ok "$flag is false" || echo "NOTE $flag is $v (allowed only after 6G; say so in the report)"
done
[ $bad -eq 0 ] && echo "PREFLIGHT PASSED" || { echo "PREFLIGHT FAILED"; exit 1; }
