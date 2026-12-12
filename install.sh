#!/usr/bin/env bash
# ECHO-Netz – Installation mit EINEM Befehl (Linux, ohne sudo):
#   curl -fsSL https://raw.githubusercontent.com/derprofi1313/echo-netz/main/install.sh | bash
# Privates Repo:  ... | ECHO_TOKEN=<lese-token> bash
# Mehrfach ausführbar: aktualisiert einfach alles.
set -euo pipefail
REPO="${ECHO_REPO:-derprofi1313/echo-netz}"
BRANCH="${ECHO_BRANCH:-main}"
APP="$HOME/echo-netz"
DATA="${ECHO_DATA:-$HOME/echo-netz-data}"
BIN="$APP/bin"
say() { printf '\033[1;35m[ECHO]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[ECHO] Hinweis:\033[0m %s\n' "$*"; }

[ "$(uname -s)" = "Linux" ] || { echo "Nur für Linux."; exit 1; }
[ "$(uname -m)" = "x86_64" ] || warn "Getestet nur auf x86_64 ($(uname -m))."
command -v curl >/dev/null || { echo "curl fehlt – bitte einmal: sudo apt install curl"; exit 1; }
command -v tar >/dev/null || { echo "tar fehlt."; exit 1; }
mkdir -p "$APP" "$DATA" "$BIN" "$HOME/.local/bin"

# ---- Code holen (ohne git: Tarball von GitHub) ----
AUTH=()
if [ -n "${ECHO_TOKEN:-}" ]; then
  AUTH=(-H "Authorization: Bearer $ECHO_TOKEN")
  mkdir -p "$HOME/.config/echo-netz"; umask 077
  printf '%s\n' "$ECHO_TOKEN" > "$HOME/.config/echo-netz/token"; umask 022
fi
say "Lade Code von github.com/$REPO ..."
TMP="$(mktemp -d)"
curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/tarball/$BRANCH" -o "$TMP/code.tgz"
tar -xzf "$TMP/code.tgz" -C "$TMP"
SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -1)"
SHA="$(curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/commits/$BRANCH" | grep -m1 '"sha"' | cut -d'"' -f4 || true)"
cp -a "$SRC"/. "$APP"/
echo "${SHA:-unbekannt}" > "$APP/VERSION"
rm -rf "$TMP"
chmod +x "$APP"/*.sh

# ---- uv (Python + Pakete, ohne Systempakete) ----
if ! command -v uv >/dev/null && [ ! -x "$HOME/.local/bin/uv" ]; then
  say "Installiere uv (Python-Verwaltung) ..."
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

# ---- ffmpeg (statisch, ohne sudo) ----
if [ ! -x "$BIN/ffmpeg" ]; then
  say "Lade ffmpeg ..."
  T2="$(mktemp -d)"
  curl -fsSL https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz -o "$T2/ff.tar.xz"
  tar -xJf "$T2/ff.tar.xz" -C "$T2"
  cp "$T2"/ffmpeg-*-static/ffmpeg "$T2"/ffmpeg-*-static/ffprobe "$BIN/"
  rm -rf "$T2"
fi

# ---- Python-Umgebung inkl. PyTorch für RTX 50xx (CUDA 12.8) ----
say "Richte Python-Umgebung ein (beim ersten Mal ~3 GB Download, dauert etwas) ..."
cd "$APP"
"$UV" sync --quiet

# ---- Grafikkarte ----
if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
  say "Grafikkarte: $(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | head -1)"
else
  warn "Kein NVIDIA-Treiber aktiv. Der Datensammler läuft trotzdem."
  warn "Für das Training einmal: sudo ubuntu-drivers install  (danach neu starten)"
fi

# ---- Konfiguration ----
mkdir -p "$DATA"
[ -f "$DATA/settings.json" ] || cp "$APP/config/settings.example.json" "$DATA/settings.json"

# ---- Automatik (systemd, Benutzer-Dienste) ----
if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  UNIT="$HOME/.config/systemd/user"; mkdir -p "$UNIT"
  for f in "$APP"/systemd/*; do sed "s#@APP@#$APP#g; s#@DATA@#$DATA#g" "$f" > "$UNIT/$(basename "$f")"; done
  systemctl --user daemon-reload
  systemctl --user enable --now echo-collect.timer echo-update.timer >/dev/null
  loginctl enable-linger "$USER" >/dev/null 2>&1 || warn "Dienste laufen nur, solange du angemeldet bist (für Dauerbetrieb: sudo loginctl enable-linger $USER)."
  say "Automatik an: Datensammler alle 3 h, Updates jede Stunde."
else
  warn "systemd nicht verfügbar – starte den Sammler von Hand: $APP/run.sh collect"
fi

say "Selbsttest ..."
"$APP/run.sh" doctor || true
say "Fertig. Status jederzeit:  $APP/run.sh status"
