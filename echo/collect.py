"""Datensammler: für Kanäle MIT Erlaubnis neue VODs (360p), komplettes Chat-Replay, Zuschauer-Clips
und TikTok-Post-Zahlen erlaubter Clip-Konten. Läuft per Timer alle 3 h, macht dort weiter, wo er war."""
import fcntl
import gzip
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from echo import twitch
from echo.common import DATA, allowlist, free_gb, log, now, read, settings, write


def chat_range(vod_id, a, b):
    msgs, seen, off, empty = [], set(), a, 0
    while off < b:
        try:
            page = twitch.chat_page(vod_id, off)
        except Exception as e:
            log(f"  Chat {vod_id} @{int(off)}: {e}")
            time.sleep(5)
            off += 5
            continue
        new = [m for m in page if m["id"] not in seen]
        for m in new:
            seen.add(m["id"])
        msgs += [m for m in new if a <= m["t"] < b]
        if not page or not new:
            empty += 1
            off += 10 if empty < 3 else 30
            continue
        empty = 0
        last = max(m["t"] for m in page)
        off = last + 0.5 if last >= off + 0.5 else off + 1
        time.sleep(0.05)
    return msgs


def collect_chat(vod, d, workers):
    out = os.path.join(d, "chat.jsonl.gz")
    if os.path.exists(out):
        return
    L, n = float(vod["length"]), max(1, int(workers))
    parts = [(i * L / n, (i + 1) * L / n) for i in range(n)]
    log(f"  Chat-Replay ({int(L // 60)} min, {n} parallel) ...")
    with ThreadPoolExecutor(n) as pool:
        res = list(pool.map(lambda p: chat_range(vod["id"], *p), parts))
    msgs = sorted({m["id"]: m for r in res for m in r}.values(), key=lambda m: m["t"])
    with gzip.open(out + ".tmp", "wt", encoding="utf-8") as f:
        for m in msgs:
            f.write(json.dumps({"t": m["t"], "text": m["text"], "emotes": m["emotes"]}, ensure_ascii=False) + "\n")
    os.replace(out + ".tmp", out)
    log(f"  Chat: {len(msgs)} Nachrichten")


def collect_video(vod, d, fmt):
    if any(f.startswith("video.") and not f.endswith((".part", ".ytdl")) for f in os.listdir(d)):
        return
    log("  Lade VOD (niedrige Auflösung) ...")
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--quiet", "--no-progress", "-f", fmt,
           "--concurrent-fragments", "4", "--retries", "10", "--fragment-retries", "10",
           "-o", os.path.join(d, "video.%(ext)s"), f"https://www.twitch.tv/videos/{vod['id']}"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "yt-dlp Fehler").strip().splitlines()[-1][:300])


def collect_tiktok(acc):
    d = os.path.join(DATA, "tiktok", acc)
    os.makedirs(d, exist_ok=True)
    p = subprocess.run([sys.executable, "-m", "yt_dlp", "--no-warnings", "--flat-playlist", "-J",
                        f"https://www.tiktok.com/@{acc}"], capture_output=True, text=True, timeout=600)
    if p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError((p.stderr or "yt-dlp Fehler").strip().splitlines()[-1][:300])
    data = json.loads(p.stdout)
    posts = [{"id": e.get("id"), "url": e.get("url"), "title": e.get("title") or e.get("description"),
              "views": e.get("view_count"), "likes": e.get("like_count"), "comments": e.get("comment_count"),
              "shares": e.get("repost_count"), "duration": e.get("duration"), "timestamp": e.get("timestamp")}
             for e in data.get("entries") or []]
    write(os.path.join(d, f"{time.strftime('%Y-%m-%d_%H%M')}.json"), {"account": acc, "fetched": now(), "posts": posts})
    log(f"TikTok @{acc}: {len(posts)} Posts")


def run():
    os.makedirs(DATA, exist_ok=True)
    lock = open(os.path.join(DATA, ".collect.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("Sammler läuft schon – beende.")
        return
    st, allow = settings(), allowlist()
    status = {"last_run": now(), "errors": [], "vods_new": 0}
    if not allow["streamers"] and not allow["tiktok_accounts"]:
        log("Erlaubnis-Liste ist leer (config/allowlist.json) – nichts zu tun.")
    for login in allow["streamers"]:
        try:
            vods = twitch.channel_vods(login, st["vods_per_channel"])
        except Exception as e:
            status["errors"].append(f"{login}: {e}")
            continue
        log(f"{login}: {len(vods)} VODs gefunden")
        for vod in vods:
            age = (time.time() - vod["created"]) / 86400
            if age > st["max_vod_age_days"]:
                continue
            d = os.path.join(DATA, "vods", vod["id"])
            os.makedirs(d, exist_ok=True)
            fresh = not os.path.exists(os.path.join(d, "meta.json"))
            write(os.path.join(d, "meta.json"), {**vod, "updated": now()})
            try:
                log(f"VOD {vod['id']} {vod['title'][:60]} ({age:.0f} Tage)")
                if age < 14 or not os.path.exists(os.path.join(d, "clips.json")):
                    clips = twitch.community_clips(login, vod["id"])
                    write(os.path.join(d, "clips.json"), {"fetched": now(), "clips": clips})
                    log(f"  {len(clips)} Zuschauer-Clips")
                if age < 0.25:
                    continue   # Stream läuft evtl. noch – Chat/Video später
                collect_chat(vod, d, st["chat_workers"])
                if free_gb() < st["min_free_gb"]:
                    status["errors"].append(f"Speicher fast voll ({free_gb():.0f} GB frei) – keine Videos mehr")
                    log(status["errors"][-1])
                else:
                    collect_video(vod, d, st["video_format"])
                status["vods_new"] += int(fresh)
            except Exception as e:
                status["errors"].append(f"VOD {vod['id']}: {e}")
                log(f"  Fehler: {e}")
    for acc in allow["tiktok_accounts"]:
        try:
            collect_tiktok(acc)
        except Exception as e:
            status["errors"].append(f"TikTok @{acc}: {e}")
            log(f"TikTok @{acc}: {e}")
    status["free_gb"] = round(free_gb(), 1)
    status["finished"] = now()
    write(os.path.join(DATA, "status.json"), status)
    log(f"Fertig. {status['vods_new']} neue VODs, {len(status['errors'])} Fehler, {status['free_gb']} GB frei.")
