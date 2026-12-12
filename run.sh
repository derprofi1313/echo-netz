#!/usr/bin/env bash
# ECHO-Netz Befehle:
#   run.sh live      Live-Ausgabe aller Dienste (Strg+C beendet nur die Anzeige)
#   run.sh watch     Übersicht, aktualisiert sich alle 2 s
#   run.sh status    Übersicht einmal
#   run.sh collect   Sammler sofort im Vordergrund starten
#   run.sh doctor    Selbsttest
#   run.sh update    Neuen Code von GitHub holen
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd)"
export PATH="$APP/bin:$HOME/.local/bin:$PATH"
export ECHO_DATA="${ECHO_DATA:-$HOME/echo-netz-data}"
export PYTHONUNBUFFERED=1
LOG="$ECHO_DATA/logs/echo.log"
cd "$APP"
case "${1:-status}" in
  update) exec "$APP/update.sh" ;;
  live)
    mkdir -p "$(dirname "$LOG")"; touch "$LOG"
    echo "── Live-Ausgabe ($LOG) – Strg+C beendet nur die Anzeige ──"
    exec tail -n 40 -F "$LOG" ;;
  watch) exec uv run --quiet python -m echo status --watch ;;
  *) exec uv run --quiet python -m echo "$@" ;;
esac
