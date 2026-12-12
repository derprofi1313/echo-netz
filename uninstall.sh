#!/usr/bin/env bash
# Entfernt ECHO-Netz. Gesammelte Daten bleiben, außer: uninstall.sh --alles
set -u
systemctl --user disable --now echo-collect.timer echo-update.timer 2>/dev/null
rm -f "$HOME"/.config/systemd/user/echo-*.service "$HOME"/.config/systemd/user/echo-*.timer
systemctl --user daemon-reload 2>/dev/null
rm -rf "$HOME/echo-netz" "$HOME/echo-netz.prev" "$HOME/.config/echo-netz"
[ "${1:-}" = "--alles" ] && rm -rf "${ECHO_DATA:-$HOME/echo-netz-data}"
echo "ECHO-Netz entfernt."
