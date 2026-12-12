#!/usr/bin/env bash
# ECHO-Netz Befehle:  run.sh collect | doctor | status | update
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd)"
export PATH="$APP/bin:$HOME/.local/bin:$PATH"
export ECHO_DATA="${ECHO_DATA:-$HOME/echo-netz-data}"
cd "$APP"
case "${1:-status}" in
  update) exec "$APP/update.sh" ;;
  *) exec uv run --quiet python -m echo "$@" ;;
esac
