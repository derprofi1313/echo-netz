#!/usr/bin/env bash
# Holt neuen Code von GitHub, wenn es einen gibt (vom Timer stündlich aufgerufen).
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd)"
[ -f "$HOME/.config/echo-netz/env" ] && . "$HOME/.config/echo-netz/env"
DATA="${ECHO_DATA:-$HOME/echo-netz-data}"
REPO="${ECHO_REPO:-derprofi1313/echo-netz}"; BRANCH="${ECHO_BRANCH:-main}"
LOG="$DATA/logs/echo.log"; mkdir -p "$(dirname "$LOG")"
exec > >(while IFS= read -r l; do printf '[%s] %s\n' "$(date +%H:%M:%S)" "$l"; done | tee -a "$LOG") 2>&1
export PATH="$APP/bin:$HOME/.local/bin:$PATH"
UNIT="$HOME/.config/systemd/user"

install_units() {
  [ -d "$UNIT" ] && command -v systemctl >/dev/null || return 0
  local changed=0
  for f in "$APP"/systemd/*; do
    local dst="$UNIT/$(basename "$f")" tmp
    tmp="$(mktemp)"; sed "s#@APP@#$APP#g; s#@DATA@#$DATA#g" "$f" > "$tmp"
    if ! cmp -s "$tmp" "$dst"; then mv "$tmp" "$dst"; changed=1; else rm -f "$tmp"; fi
  done
  [ "$changed" = 1 ] && systemctl --user daemon-reload || true
  for t in "$APP"/systemd/*.timer; do
    systemctl --user is-enabled --quiet "$(basename "$t")" 2>/dev/null || { systemctl --user enable --now "$(basename "$t")" >/dev/null 2>&1 && echo "[update] Dienst aktiviert: $(basename "$t")"; } || true
  done
}

AUTH=(); TOK="$HOME/.config/echo-netz/token"
[ -f "$TOK" ] && AUTH=(-H "Authorization: Bearer $(cat "$TOK")")
NEW="$(curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/commits/$BRANCH" | grep -m1 '"sha"' | cut -d'"' -f4 || true)"
OLD="$(cat "$APP/VERSION" 2>/dev/null || true)"
if [ -z "$NEW" ] || [ "$NEW" = "$OLD" ]; then install_units; exit 0; fi
echo "[update] ${OLD:0:7} -> ${NEW:0:7}"
TMP="$(mktemp -d)"
curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/tarball/$NEW" -o "$TMP/code.tgz"
tar -xzf "$TMP/code.tgz" -C "$TMP"
SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -1)"
# Rückfall-Kopie des Codes (ohne Python-Umgebung und Programme)
rm -rf "$APP.prev"; mkdir -p "$APP.prev"
tar -C "$APP" --exclude=./.venv --exclude=./bin -cf - . | tar -C "$APP.prev" -xf -
cp -a "$SRC"/. "$APP"/; chmod +x "$APP"/*.sh
rm -rf "$TMP"
cd "$APP"
if ! uv sync --quiet; then
  echo "[update] Python-Pakete fehlgeschlagen – zurück auf ${OLD:0:7}"
  cp -a "$APP.prev"/. "$APP"/; uv sync --quiet || true; exit 1
fi
echo "$NEW" > "$APP/VERSION"
install_units
echo "[update] fertig (${NEW:0:7})"
