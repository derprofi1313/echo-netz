#!/usr/bin/env bash
# ECHO-Netz – Installation mit EINEM Befehl (Linux, ohne sudo):
#   curl -fsSL https://raw.githubusercontent.com/derprofi1313/echo-netz/main/install.sh | bash
# Privates Repo:  ... | ECHO_TOKEN=<lese-token> bash      Ohne Live-Anzeige am Ende: ... | ECHO_NOLIVE=1 bash
# Mehrfach ausführbar: aktualisiert einfach alles.
# Alles steckt in main(), damit bash das Skript bei "curl | bash" erst komplett liest.
main() {
set -Eeuo pipefail
REPO="${ECHO_REPO:-derprofi1313/echo-netz}"
BRANCH="${ECHO_BRANCH:-main}"
APP="$HOME/echo-netz"
DATA="${ECHO_DATA:-$HOME/echo-netz-data}"
BIN="$APP/bin"
STEPS=7; STEP=0; T0=$(date +%s)
step() { STEP=$((STEP+1)); printf '\n\033[1;35m[%d/%d]\033[0m \033[1m%s\033[0m\n' "$STEP" "$STEPS" "$*"; }
ok()   { printf '      \033[1;32m✔\033[0m %s\n' "$*"; }
warn() { printf '      \033[1;33m!\033[0m %s\n' "$*"; }
fail() { printf '\n\033[1;31m✘ %s\033[0m\n' "$*"; exit 1; }
trap 'fail "Abgebrochen in Schritt $STEP/$STEPS (Zeile $LINENO). Einfach den Befehl nochmal ausführen – er macht dort weiter."' ERR

printf '\033[1;35m╔══════════════════════════════════════╗\n║   ECHO-Netz Installation             ║\n╚══════════════════════════════════════╝\033[0m\n'

step "System prüfen"
[ "$(uname -s)" = "Linux" ] || fail "Nur für Linux."
[ "$(uname -m)" = "x86_64" ] || warn "Getestet nur auf x86_64 ($(uname -m))."
command -v curl >/dev/null || fail "curl fehlt – bitte einmal: sudo apt install curl"
command -v tar >/dev/null || fail "tar fehlt."
mkdir -p "$APP" "$BIN" "$HOME/.local/bin" "$HOME/.config/echo-netz"
ENVF="$HOME/.config/echo-netz/env"
if [ -z "${ECHO_DATA:-}" ] && [ -f "$ENVF" ]; then . "$ENVF"; DATA="$ECHO_DATA"; fi
if [ -z "${ECHO_DATA:-}" ] && [ ! -d "$HOME/echo-netz-data/vods" ]; then
  # Größte beschreibbare Linux-Partition (ext4/btrfs/xfs) nehmen, wenn sie deutlich mehr Platz hat als /home
  HOME_FREE=$(df -P -BG "$HOME" | awk 'NR==2{gsub("G","",$4); print $4}')
  BEST=""; BEST_FREE=$HOME_FREE
  while read -r fs type size used avail pct mp; do
    case "$type" in ext4|btrfs|xfs|f2fs) ;; *) continue ;; esac
    case "$mp" in /|/boot*|/efi|/snap*|/var/snap*|/run*|/tmp) continue ;; esac
    a=${avail%G}
    if [ -w "$mp" ] && [ "$a" -gt $((BEST_FREE + 100)) ]; then BEST="$mp"; BEST_FREE=$a; fi
  done < <(df -P -T -BG 2>/dev/null | tail -n +2)
  [ -n "$BEST" ] && DATA="$BEST/echo-netz-data"
fi
mkdir -p "$DATA/logs"
printf 'ECHO_DATA=%q\nexport ECHO_DATA\n' "$DATA" > "$ENVF"
export ECHO_DATA="$DATA"
ok "$(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME" || uname -sr), $(nproc) Kerne, $(free -g | awk '/Mem:/{print $2}') GB RAM, $(df -BG --output=avail "$DATA" | tail -1 | tr -d ' ') frei"

step "Code von github.com/$REPO holen"
AUTH=()
if [ -n "${ECHO_TOKEN:-}" ]; then
  AUTH=(-H "Authorization: Bearer $ECHO_TOKEN")
  mkdir -p "$HOME/.config/echo-netz"; (umask 077; printf '%s\n' "$ECHO_TOKEN" > "$HOME/.config/echo-netz/token")
fi
TMP="$(mktemp -d)"
curl -fSL --progress-bar "${AUTH[@]}" "https://api.github.com/repos/$REPO/tarball/$BRANCH" -o "$TMP/code.tgz"
tar -xzf "$TMP/code.tgz" -C "$TMP"
SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -1)"
SHA="$(curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/commits/$BRANCH" | grep -m1 '"sha"' | cut -d'"' -f4 || true)"
cp -a "$SRC"/. "$APP"/
echo "${SHA:-unbekannt}" > "$APP/VERSION"
rm -rf "$TMP"; chmod +x "$APP"/*.sh
ok "Version ${SHA:0:7} nach $APP"

step "uv (Python-Verwaltung)"
if ! command -v uv >/dev/null && [ ! -x "$HOME/.local/bin/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
ok "$("$UV" --version)"

step "ffmpeg"
if [ ! -x "$BIN/ffmpeg" ]; then
  T2="$(mktemp -d)"
  curl -fSL --progress-bar https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz -o "$T2/ff.tar.xz"
  tar -xJf "$T2/ff.tar.xz" -C "$T2"
  cp "$T2"/ffmpeg-*-static/ffmpeg "$T2"/ffmpeg-*-static/ffprobe "$BIN/"
  rm -rf "$T2"
fi
ok "$("$BIN/ffmpeg" -version | head -1 | cut -c1-60)"

step "Python + PyTorch + KI-Bibliotheken für RTX 50xx (beim ersten Mal ~4 GB, die Balken zeigen den Fortschritt)"
cd "$APP"
"$UV" sync
ok "Umgebung bereit"

step "Grafikkarte + Einstellungen"
if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
  ok "$(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader | head -1)"
else
  warn "Kein NVIDIA-Treiber aktiv. Der Datensammler läuft trotzdem."
  warn "Für das Training einmal: sudo ubuntu-drivers install  (danach neu starten)"
fi
[ -f "$DATA/settings.json" ] || cp "$APP/config/settings.example.json" "$DATA/settings.json"
FREE=$(df -P -BG "$DATA" | awk 'NR==2{gsub("G","",$4); print $4}')
ok "Daten: $DATA ($FREE GB frei)"
[ "$FREE" -lt 300 ] && warn "Empfohlen sind 300+ GB. Bei wenig Platz löscht ECHO alte Videos automatisch, sobald ihre Merkmale fertig sind."

step "Automatik einrichten"
AUTO=0
if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  UNIT="$HOME/.config/systemd/user"; mkdir -p "$UNIT"
  for f in "$APP"/systemd/*; do sed "s#@APP@#$APP#g; s#@DATA@#$DATA#g" "$f" > "$UNIT/$(basename "$f")"; done
  systemctl --user daemon-reload
  for t in "$APP"/systemd/*.timer; do systemctl --user enable --now "$(basename "$t")" >/dev/null; done
  loginctl enable-linger "$USER" >/dev/null 2>&1 || warn "Dienste laufen nur, solange du angemeldet bist (Dauerbetrieb: sudo loginctl enable-linger $USER)."
  ok "Datensammler alle 3 h · GPU-Arbeit (pausiert beim Zocken) · Updates jede Stunde"
  AUTO=1
else
  warn "systemd nicht verfügbar – Sammler von Hand starten: $APP/run.sh collect"
fi

printf '\n\033[1;35m── Selbsttest ──\033[0m\n'
"$APP/run.sh" doctor || true
trap - ERR
printf '\n\033[1;32m✔ Fertig in %ss.\033[0m\n' "$(( $(date +%s) - T0 ))"
printf '   Live-Ausgabe:  \033[1m%s/run.sh live\033[0m    Übersicht: \033[1m%s/run.sh watch\033[0m\n' "$APP" "$APP"
printf '   Vor dem Zocken nichts nötig – ECHO pausiert die Grafikkarte automatisch. Manuell: \033[1m%s/run.sh pause 2h\033[0m\n' "$APP"
if [ "$AUTO" = 1 ]; then
  systemctl --user start --no-block echo-collect.service
  if [ -z "${ECHO_NOLIVE:-}" ]; then
    printf '\n\033[1;35m── Erster Sammellauf, live (Strg+C beendet nur die Anzeige, der Sammler läuft weiter) ──\033[0m\n'
    sleep 2
    exec "$APP/run.sh" live
  fi
fi
}
main "$@"
