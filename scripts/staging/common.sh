# Sourced by the staging scripts. Never prints a value from the env file.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
ENV_FILE="${ENV_FILE:-.env.stack}"
# EDGE_MODE=proxied in the env file selects the shared-VM overlay (nginx behind the host's Caddy, on
# loopback only; docs/staging/6B-shared-vm-caddy.md). Anything else (or nothing) is direct TLS.
EDGE_MODE=direct
if [ -f "$ENV_FILE" ] && grep -qE '^EDGE_MODE=proxied[[:space:]]*$' "$ENV_FILE"; then EDGE_MODE=proxied; fi
COMPOSE_FILES_FLAGS=(-f docker-compose.unified.yml -f docker-compose.unified.prod.yml)
COMPOSE_FILE_LIST="docker-compose.unified.yml:docker-compose.unified.prod.yml"
if [ "$EDGE_MODE" = proxied ]; then
  COMPOSE_FILES_FLAGS+=(-f docker-compose.unified.proxied.yml)
  COMPOSE_FILE_LIST="$COMPOSE_FILE_LIST:docker-compose.unified.proxied.yml"
  # The prod overlay requires these two names; the proxied overlay mounts neither, so any value will do.
  export LETSENCRYPT_DIR="${LETSENCRYPT_DIR:-/nonexistent}" CERTBOT_WEBROOT="${CERTBOT_WEBROOT:-/nonexistent}"
fi
COMPOSE=(docker compose "${COMPOSE_FILES_FLAGS[@]}" --env-file "$ENV_FILE")

die() { echo "ERROR: $*" >&2; exit 1; }

env_names_with_placeholder() { # prints NAMES (never values) whose value still contains CHANGE_ME; $1 = file (default $ENV_FILE)
  grep -E '^[A-Za-z_][A-Za-z0-9_]*=.*CHANGE_ME' "${1:-$ENV_FILE}" | cut -d= -f1 || true
}
env_defines() { # exit 0 if the file defines NAME (a non-comment NAME= line); prints nothing
  grep -qE "^$2=" "$1"
}
# Names that belong in .env.business-mind, never in the compose-only file.
APP_ONLY_NAMES=(META_WEBHOOK_VERIFY_TOKEN META_APP_SECRETS META_TOKEN_ENCRYPTION_KEYS BILLING_WEBHOOK_SECRET CHANNEL_SECRET_ENCRYPTION_KEYS CHAT_OPENAI_API_KEY CHAT_OPENAI_MODEL SSO_SIGNING_KEY_PEM MFA_SECRET_ENCRYPTION_KEYS DATA_UNIFICATION_ENABLED)
