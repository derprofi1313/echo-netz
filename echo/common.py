import datetime as dt
import json
import os
import shutil

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("ECHO_DATA") or os.path.expanduser("~/echo-netz-data")
DEFAULTS = {"min_free_gb": 60, "vods_per_channel": 10, "max_vod_age_days": 55,
            "video_format": "360p30/360p/480p30/480p/worst", "chat_workers": 4}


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
    s.update({k: v for k, v in (read(os.path.join(DATA, "settings.json"), {}) or {}).items() if not k.startswith("_")})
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


def log(msg):
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)
