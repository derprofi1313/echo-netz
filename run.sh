#!/usr/bin/env bash
# ECHO-Netz Befehle:
#   run.sh live        Live-Ausgabe aller Dienste (Strg+C beendet nur die Anzeige)
#   run.sh watch       Übersicht, aktualisiert sich alle 2 s
#   run.sh status      Übersicht einmal
#   run.sh pause 2h    GPU-Arbeit pausieren (z. B. vor dem Zocken; passiert beim Spielen aber auch automatisch)
#   run.sh pause aus   Pause aufheben
#   run.sh doctor      Selbsttest
#   run.sh collect     Sammler sofort im Vordergrund starten
#   run.sh gpu         GPU-Arbeit sofort im Vordergrund starten
#   run.sh update      Neuen Code von GitHub holen
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd)"
[ -f "$HOME/.config/echo-netz/env" ] && . "$HOME/.config/echo-netz/env"
export PATH="$APP/bin:$HOME/.local/bin:$PATH"
export ECHO_DATA="${ECHO_DATA:-$HOME/echo-netz-data}"
export PYTHONUNBUFFERED=1 TOKENIZERS_PARALLELISM=false HF_HUB_DISABLE_TELEMETRY=1 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
LOG="$ECHO_DATA/logs/echo.log"
cd "$APP"
case "${1:-status}" in
  update) exec "$APP/update.sh" ;;
  live)
    mkdir -p "$(dirname "$LOG")"; touch "$LOG"
    echo "── Live-Ausgabe ($LOG) – Strg+C beendet nur die Anzeige ──"
    exec tail -n 40 -F "$LOG" ;;
  watch) exec uv run --quiet python -m echo status --watch ;;
  guard)
    # Spiele-Wächter (Timer alle 30 s): stoppt laufende GPU-Arbeit sofort, sie macht später am Checkpoint weiter.
    systemctl --user is-active --quiet echo-gpu.service || exit 0
    if pgrep -f -i -E 'gamescope|wineserver|wine64-preloader|lutris-wrapper|heroic|SteamLaunch|steam_app_|/proton|\.exe( |$)' >/dev/null; then
      printf '[%s] Spiel erkannt – GPU-Arbeit gestoppt, geht danach automatisch weiter\n' "$(date +%H:%M:%S)" >> "$LOG"
      systemctl --user stop echo-gpu.service
    fi ;;
  *) exec uv run --quiet python -m echo "$@" ;;
esac
