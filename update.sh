#!/usr/bin/env bash
# Holt neuen Code von GitHub, wenn es einen gibt (vom Timer stündlich aufgerufen).
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd)"
REPO="${ECHO_REPO:-derprofi1313/echo-netz}"; BRANCH="${ECHO_BRANCH:-main}"
LOG="${ECHO_DATA:-$HOME/echo-netz-data}/logs/echo.log"; mkdir -p "$(dirname "$LOG")"
exec > >(while IFS= read -r l; do printf '[%s] %s\n' "$(date +%H:%M:%S)" "$l"; done | tee -a "$LOG") 2>&1
AUTH=(); TOK="$HOME/.config/echo-netz/token"
[ -f "$TOK" ] && AUTH=(-H "Authorization: Bearer $(cat "$TOK")")
NEW="$(curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/commits/$BRANCH" | grep -m1 '"sha"' | cut -d'"' -f4 || true)"
OLD="$(cat "$APP/VERSION" 2>/dev/null || true)"
if [ -z "$NEW" ] || [ "$NEW" = "$OLD" ]; then exit 0; fi
echo "[update] ${OLD:0:7} -> ${NEW:0:7}"
TMP="$(mktemp -d)"
curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/tarball/$NEW" -o "$TMP/code.tgz"
tar -xzf "$TMP/code.tgz" -C "$TMP"
SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -1)"
rm -rf "$APP.prev"; cp -a "$APP" "$APP.prev"          # Rückfall-Kopie
cp -a "$SRC"/. "$APP"/; chmod +x "$APP"/*.sh
echo "$NEW" > "$APP/VERSION"; rm -rf "$TMP"
cd "$APP" && "$HOME/.local/bin/uv" sync --quiet 2>/dev/null || uv sync --quiet
UNIT="$HOME/.config/systemd/user"
if [ -d "$UNIT" ] && command -v systemctl >/dev/null; then
  for f in "$APP"/systemd/*; do sed "s#@APP@#$APP#g; s#@DATA@#${ECHO_DATA:-$HOME/echo-netz-data}#g" "$f" > "$UNIT/$(basename "$f")"; done
  systemctl --user daemon-reload || true
fi
echo "[update] fertig"
