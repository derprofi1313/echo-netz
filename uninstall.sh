#!/usr/bin/env bash
# Entfernt ECHO-Netz. Gesammelte Daten bleiben, außer: uninstall.sh --alles
set -u
[ -f "$HOME/.config/echo-netz/env" ] && . "$HOME/.config/echo-netz/env"
for t in echo-collect echo-update echo-gpu echo-guard; do systemctl --user disable --now "$t.timer" 2>/dev/null; systemctl --user stop "$t.service" 2>/dev/null; done
rm -f "$HOME"/.config/systemd/user/echo-*.service "$HOME"/.config/systemd/user/echo-*.timer
systemctl --user daemon-reload 2>/dev/null
rm -rf "$HOME/echo-netz" "$HOME/echo-netz.prev" "$HOME/.config/echo-netz"
[ "${1:-}" = "--alles" ] && rm -rf "${ECHO_DATA:-$HOME/echo-netz-data}"
echo "ECHO-Netz entfernt."
