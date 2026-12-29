#!/usr/bin/env bash
# One-command wrapper for the local Business Mind stack (LOCAL ONLY; never deploys).
#   scripts/dev-up.sh up              start the dev stack (needs .env.unified)
#   scripts/dev-up.sh down [--volumes]  stop it (optionally drop its volumes)
set -euo pipefail
cd "$(dirname "$0")/.."

BASE=(-f docker-compose.unified.yml)

BUILD=(--build)
[ "${NO_BUILD:-}" = 1 ] && BUILD=()   # reuse already-built images (works offline)

need_docker() {
  docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker Desktop and retry." >&2; exit 2; }
}

wait_healthy() {  # wait_healthy <service> <compose args...>
  local service="$1"; shift
  for _ in $(seq 1 90); do
    docker compose "$@" ps --format '{{.Service}} {{.Health}}' | grep -q "^${service} healthy" && return 0
    sleep 4
  done
  echo "Timed out waiting for ${service} to become healthy." >&2
  docker compose "$@" ps >&2 || true
  return 1
}

case "${1:-}" in
  up)
    need_docker
    [ -f .env.unified ] || { echo "Missing .env.unified: copy .env.unified.example and fill it in (never commit it)." >&2; exit 2; }
    docker compose "${BASE[@]}" --env-file .env.unified up -d "${BUILD[@]}"
# nginx resolves its upstream names once, at start. After any container is recreated it would keep the old
# address (502, or another service's address), so restart it after every `up -d` (docs/RUNBOOK-DEV.md, F1).
    docker compose "${BASE[@]}" --env-file .env.unified restart nginx
    wait_healthy nginx "${BASE[@]}" --env-file .env.unified
    echo "Up. Web: http://saas.localhost:${UNIFIED_HTTP_PORT:-8080}  API: http://saas-api.localhost:${UNIFIED_HTTP_PORT:-8080}"
    ;;
  down)
    need_docker
    flag=()
    [ "${2:-}" = "--volumes" ] && flag=(-v)
    docker compose "${BASE[@]}" --env-file .env.unified down "${flag[@]}" --remove-orphans
    ;;
  *)
    echo "usage: $0 up | down [--volumes]" >&2
    exit 64
    ;;
esac
