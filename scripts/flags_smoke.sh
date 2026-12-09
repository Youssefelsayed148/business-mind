#!/usr/bin/env bash
# Signed-out smoke check for the identity flags. LOCAL ONLY. Sends no credentials and no Meta traffic.
#   scripts/flags_smoke.sh off   all flags off: the flagged routes answer 404
#   scripts/flags_smoke.sh on    flags on: the same routes answer 401 or 403 (they need a session)
# SAAS_API defaults to the dev edge host; override it for another stack. See docs/FLAGS-ON-WALK.md.
set -u
mode="${1:-}"; [ "$mode" = on ] || [ "$mode" = off ] || { echo "usage: $0 on|off" >&2; exit 2; }
api="${SAAS_API:-http://saas-api.localhost:8080}"
org="00000000-0000-0000-0000-000000000000"
fail=0
check() {  # check <label> <path>
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$api$2") || code=000
  case "$mode:$code" in
    off:404|on:401|on:403) echo "PASS $1 -> $code" ;;
    *) echo "FAIL $1 -> $code (flags $mode)"; fail=1 ;;
  esac
}
check "SSO authorize"      "/api/v1/sso/authorize?state=x&return=http://x"
check "Many proxy (org)"   "/api/v1/many/orgs/$org/whatsapp/accounts"
check "Organization summary" "/api/v1/tenants/$org/summary"
exit $fail
