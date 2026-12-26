#!/usr/bin/env bash
# Daily report: run, then send the to-do list to your phone. Started by fantasyball.timer.
set -uo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && { set -a; . ./.env; set +a; }
log=$(mktemp) && trap 'rm -f "$log"' EXIT
notify() { if [ -x "${NOTIFY_CMD:-}" ]; then "$NOTIFY_CMD" "$@"; else printf '%s\n' "$3" "$4"; fi; }
if ! summary=$(docker compose run --rm -T agent daily 2> "$log"); then
  notify 4 warning "Fantasy report failed" "$(tail -n 4 "$log" | cut -c1-300)"
  cat "$log" >&2
  exit 1
fi
notify 3 basketball "Fantasy basketball today" "$summary"
