# Sourced by the staging scripts. Never prints a value from the env file.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
ENV_FILE="${ENV_FILE:-.env.unified}"
COMPOSE=(docker compose -f docker-compose.unified.yml -f docker-compose.unified.prod.yml --env-file "$ENV_FILE")

die() { echo "ERROR: $*" >&2; exit 1; }

env_names_with_placeholder() { # prints NAMES (never values) whose value still contains CHANGE_ME; $1 = file (default $ENV_FILE)
  grep -E '^[A-Za-z_][A-Za-z0-9_]*=.*CHANGE_ME' "${1:-$ENV_FILE}" | cut -d= -f1 || true
}
env_defines() { # exit 0 if the file defines NAME (a non-comment NAME= line); prints nothing
  grep -qE "^$2=" "$1"
}
# Which product owns each secret. Used to keep Many keys out of SaaS containers and the reverse.
MANY_ONLY_NAMES=(JWT_SECRET APP_SECRET_KEY TOKEN_ENCRYPTION_KEY META_APP_SECRET META_WEBHOOK_VERIFY_TOKEN OPENAI_API_KEY SSO_PUBLIC_KEYS)
SAAS_ONLY_NAMES=(CHANNEL_SECRET_ENCRYPTION_KEYS CHAT_OPENAI_API_KEY CHAT_OPENAI_MODEL SSO_SIGNING_KEY_PEM MFA_SECRET_ENCRYPTION_KEYS DATA_UNIFICATION_ENABLED)
