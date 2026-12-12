"""Rücksicht auf den PC des Freundes: GPU-Arbeit nur, wenn nicht gespielt wird (und im Zeitfenster)."""
import os
import re
import subprocess
import time

from echo.common import DATA, settings

GAME = re.compile(r"(gamescope|wineserver|wine64-preloader|wine-preloader|lutris-wrapper|heroic|SteamLaunch|steam_app_|/proton|"
                  r"\.exe(\s|$)|minecraft|lunarclient|RobloxPlayer|obs$|/obs\s)", re.I)


class Paused(Exception):
    pass


def gaming():
    if not os.path.isdir("/proc"):
        return None
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "ignore").strip()
        except OSError:
            continue
        if cmd and GAME.search(cmd):
            return os.path.basename(cmd.split(" ")[0])[:40] or "Spiel"
    return None


def vram_used_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
        return int(out[0]) if out else None
    except Exception:
        return None


def pause_until():
    try:
        return float(open(os.path.join(DATA, "pause_until")).read().strip())
    except Exception:
        return 0.0


def reason(own_mb=0):
    """None = GPU darf arbeiten, sonst Grund für die Pause."""
    st = settings()
    if time.time() < pause_until():
        return f"von Hand pausiert bis {time.strftime('%H:%M', time.localtime(pause_until()))}"
    mode = st["gpu_mode"]
    if mode == "off":
        return "GPU-Arbeit ausgeschaltet (gpu_mode=off)"
    h = time.localtime().tm_hour
    if mode == "night" and not (st["night_start"] <= h < st["night_end"]):
        return f"nur nachts ({st['night_start']}-{st['night_end']} Uhr)"
    g = gaming()
    if g:
        return f"es wird gespielt ({g})"
    used = vram_used_mb()
    if used is not None and used - own_mb > st["busy_vram_gb"] * 1024:
        return f"Grafikkarte von anderem Programm belegt ({(used - own_mb) / 1024:.1f} GB)"
    return None


def check(own_mb=0):
    r = reason(own_mb)
    if r:
        raise Paused(r)
