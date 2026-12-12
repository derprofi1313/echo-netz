import datetime as dt
import json
import os
import shutil

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("ECHO_DATA") or os.path.expanduser("~/echo-netz-data")
DEFAULTS = {"min_free_gb": 60, "vods_limit": 100, "max_vod_age_days": 58,
            "video_format": "360p30/360p/480p30/480p/worst", "chat_workers": 4,
            "rate_day": "3M", "rate_night": "", "night_start": 1, "night_end": 9,
            "gpu_mode": "idle", "busy_vram_gb": 3, "min_streams_train": 20, "retrain_new_streams": 5,
            "retrain_days": 7, "keep_video_after_features": True}


def read(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def settings():
    s = dict(DEFAULTS)
    s.update({k: v for k, v in (read(os.path.join(DATA, "settings.json"), {}) or {}).items()
              if not k.startswith("_") and k not in ("vods_per_channel", "max_vod_age_days")})
    return s


def allowlist():
    a = read(os.path.join(APP, "config", "allowlist.json"), {}) or {}
    clean = lambda xs: sorted({str(x).strip().lower().lstrip("@") for x in xs or [] if str(x).strip()})
    return {"streamers": clean(a.get("streamers")), "tiktok_accounts": clean(a.get("tiktok_accounts"))}


def free_gb():
    os.makedirs(DATA, exist_ok=True)
    return shutil.disk_usage(DATA).free / 1e9


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


LOG_FILE = os.path.join(DATA, "logs", "echo.log")


def log(msg):
    """Live-Ausgabe: Terminal/Journal + logs/echo.log (für run.sh live)."""
    line = f"[{dt.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 20_000_000:
            os.replace(LOG_FILE, LOG_FILE + ".1")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def live(who="collect", **fields):
    """Aktueller Arbeitsschritt für run.sh watch (live_<who>.json). live(who) ohne Felder = Leerlauf."""
    path = os.path.join(DATA, f"live_{who}.json")
    if not fields:
        write(path, {"phase": "idle", "since": now()})
        return
    cur = read(path, {}) or {}
    if fields.get("phase") and fields.get("phase") != cur.get("phase"):
        cur = {"since": now()}
    cur.update(fields, updated=now())
    write(path, cur)


def vod_dirs():
    vdir = os.path.join(DATA, "vods")
    return sorted(os.path.join(vdir, v) for v in os.listdir(vdir)) if os.path.isdir(vdir) else []


def video_file(d):
    """Fertig geladenes Video (keine yt-dlp-Teildateien)."""
    for f in sorted(os.listdir(d)):
        if f.startswith("video.") and ".part" not in f and not f.endswith((".ytdl", ".tmp")):
            return os.path.join(d, f)
    return None


def bar(frac, width=28):
    frac = max(0.0, min(1.0, float(frac or 0)))
    n = int(round(frac * width))
    return "█" * n + "░" * (width - n) + f" {frac * 100:5.1f} %"
