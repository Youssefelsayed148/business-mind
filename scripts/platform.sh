#!/usr/bin/env bash
# One command for the whole platform (every service: the database, the API, the workers,
# the web app and nginx). Uses the production overlay and the host-only env file.
#
#   scripts/platform.sh up [--build]        preflight, then start everything and wait for nginx
#   scripts/platform.sh down                stop everything; the data volumes are KEPT
#   scripts/platform.sh status              health of every container
#   scripts/platform.sh logs [service ...]  last 200 lines, then follow (Ctrl+C to leave)
#   scripts/platform.sh backup --target DIR back up the database (scripts/ops/backup_all.sh)
#
# `down` takes no options on purpose: `down -v` would delete the databases. ENV_FILE overrides
# the env file name (default .env.unified). Never prints a value from the env file.
source "$(dirname "$0")/staging/common.sh"

cmd="${1:-}"
[ $# -gt 0 ] && shift
case "$cmd" in
  up)
    build=0
    while [ $# -gt 0 ]; do case "$1" in
      --build) build=1; shift;;
      *) die "up: unknown argument $1";; esac; done
    scripts/staging/preflight.sh
    [ "$build" -eq 1 ] && "${COMPOSE[@]}" build
    "${COMPOSE[@]}" up -d --remove-orphans
# nginx resolves its upstream names once, at start. After any container is recreated it would keep the old
# address (502, or another service's address), so restart it after every `up -d` (docs/RUNBOOK-DEV.md, F1).
    "${COMPOSE[@]}" restart nginx
    echo "waiting for nginx to be healthy (up to 5 minutes)"
    state=""
    for _ in $(seq 1 60); do
      state=$("${COMPOSE[@]}" ps --format '{{.Service}} {{.Health}}' nginx 2>/dev/null | awk '{print $2}')
      [ "$state" = "healthy" ] && break
      sleep 5
    done
    "${COMPOSE[@]}" ps
    [ "$state" = "healthy" ] || die "nginx is not healthy; read the logs: scripts/platform.sh logs nginx"
    echo "PLATFORM UP"
    ;;
  down)
    [ $# -eq 0 ] || die "down takes no options (never -v: that deletes the databases)"
    "${COMPOSE[@]}" down --remove-orphans
    echo "PLATFORM DOWN; data volumes kept."
    ;;
  status)
    "${COMPOSE[@]}" ps
    ;;
  logs)
    for arg in "$@"; do
      case "$arg" in -*) die "logs: only service names are accepted";; esac
    done
    "${COMPOSE[@]}" logs --tail 200 -f "$@"
    ;;
  backup)
    [ "${1:-}" = "--target" ] && [ -n "${2:-}" ] && [ $# -eq 2 ] || die "usage: scripts/platform.sh backup --target DIR"
    export ENV_FILE COMPOSE_FILE="$COMPOSE_FILE_LIST"
    scripts/ops/backup_all.sh --target "$2"
    ;;
  *)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    [ -z "$cmd" ] || exit 2
    ;;
esac
