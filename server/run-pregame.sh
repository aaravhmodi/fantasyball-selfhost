#!/usr/bin/env bash
# Every 30 minutes on game days: a push if a player who is about to play is out or stuck on the bench. Started by fantasyball-pregame.timer.
set -uo pipefail
cd "$(dirname "$0")/.."
log=$(mktemp) && trap 'rm -f "$log"' EXIT
[ -f .env ] && { set -a; . ./.env; set +a; }
notify() { if [ -x "${NOTIFY_CMD:-}" ]; then "$NOTIFY_CMD" "$@"; else printf '%s\n' "$3" "$4"; fi; }
if ! found=$(docker compose run --rm -T agent pregame 2> "$log"); then
  cat "$log" >&2
  # One push a day is enough to know the check is broken.
  today=$(TZ=America/Toronto date +%F)
  [ "$(cat data/pregame-failed 2> /dev/null)" = "$today" ] && exit 1
  echo "$today" > data/pregame-failed
  notify 3 warning "Fantasy lineup check failed" "$(tail -n 3 "$log" | cut -c1-300)"
  exit 1
fi
[ -z "$found" ] && exit 0
notify 4 basketball "Check your fantasy lineup" "$found" "$(grep -q '"platform": "espn"' config.json && echo https://fantasy.espn.com/basketball/ || echo https://basketball.fantasysports.yahoo.com/nba)"
