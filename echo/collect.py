"""Datensammler: für Kanäle MIT Erlaubnis neue VODs (360p), komplettes Chat-Replay, Zuschauer-Clips
und TikTok-Post-Zahlen erlaubter Clip-Konten. Läuft per Timer alle 3 h, macht dort weiter, wo er war.
Live: run.sh live (Log) und run.sh watch (Fortschritt)."""
import fcntl
import gzip
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from echo import twitch
from echo.common import DATA, allowlist, bar, free_gb, live, log, now, read, settings, write


class ChatProgress:
    def __init__(self, total, vod):
        self.total, self.vod, self.lock = total, vod, threading.Lock()
        self.done, self.msgs, self.t0 = {}, 0, time.time()

    def add(self, worker, covered, n):
        with self.lock:
            self.done[worker] = covered
            self.msgs += n

    def report(self):
        frac = sum(self.done.values()) / max(1.0, self.total)
        el = time.time() - self.t0
        eta = (el / frac - el) if frac > 0.01 else 0
        txt = f"{self.msgs:,} Nachrichten, {self.msgs / max(1, el):.0f}/s, noch ~{eta / 60:.0f} min".replace(",", ".")
        log(f"  Chat {bar(frac)}  {txt}")
        live(phase="chat", vod=self.vod["id"], title=self.vod["title"], percent=round(frac * 100, 1), detail=txt)


def chat_range(vod_id, a, b, worker, prog):
    msgs, seen, off, empty = [], set(), a, 0
    while off < b:
        try:
            page = twitch.chat_page(vod_id, off)
        except Exception as e:
            log(f"  Chat @{int(off)} s: {e} – weiter")
            time.sleep(5)
            off += 5
            continue
        new = [m for m in page if m["id"] not in seen]
        for m in new:
            seen.add(m["id"])
        got = [m for m in new if a <= m["t"] < b]
        msgs += got
        if not page or not new:
            empty += 1
            off += 10 if empty < 3 else 30
        else:
            empty = 0
            last = max(m["t"] for m in page)
            off = last + 0.5 if last >= off + 0.5 else off + 1
        prog.add(worker, min(off, b) - a, len(got))
        time.sleep(0.05)
    return msgs


def collect_chat(vod, d, workers):
    out = os.path.join(d, "chat.jsonl.gz")
    if os.path.exists(out):
        return
    L, n = float(vod["length"]), max(1, int(workers))
    parts = [(i * L / n, (i + 1) * L / n) for i in range(n)]
    log(f"  Chat-Replay: {int(L // 60)} min Stream, {n} parallel")
    prog = ChatProgress(L, vod)
    stop = threading.Event()

    def reporter():
        while not stop.wait(15):
            prog.report()
    threading.Thread(target=reporter, daemon=True).start()
    try:
        with ThreadPoolExecutor(n) as pool:
            res = list(pool.map(lambda k: chat_range(vod["id"], *parts[k], k, prog), range(n)))
    finally:
        stop.set()
    msgs = sorted({m["id"]: m for r in res for m in r}.values(), key=lambda m: m["t"])
    with gzip.open(out + ".tmp", "wt", encoding="utf-8") as f:
        for m in msgs:
            f.write(json.dumps({"t": m["t"], "text": m["text"], "emotes": m["emotes"]}, ensure_ascii=False) + "\n")
    os.replace(out + ".tmp", out)
    log(f"  ✔ Chat fertig: {len(msgs):,} Nachrichten in {(time.time() - prog.t0) / 60:.1f} min".replace(",", "."))


PCT = re.compile(r"([\d.]+)%")


def collect_video(vod, d, fmt):
    if any(f.startswith("video.") and not f.endswith((".part", ".ytdl")) for f in os.listdir(d)):
        return
    log("  Lade VOD (360p) ...")
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--newline", "--progress", "-f", fmt,
           "--progress-template", "download:%(progress._percent_str)s|%(progress._total_bytes_estimate_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
           "--concurrent-fragments", "4", "--retries", "10", "--fragment-retries", "10",
           "-o", os.path.join(d, "video.%(ext)s"), f"https://www.twitch.tv/videos/{vod['id']}"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    last_pct, last_t, tail = -10.0, 0.0, []
    for line in p.stdout:
        line = line.strip()
        if not line:
            continue
        tail = (tail + [line])[-5:]
        if "|" in line and "%" in line:
            pct_s, size, speed, eta = (line.split("|") + ["", "", "", ""])[:4]
            m = PCT.search(pct_s)
            pct = float(m.group(1)) if m else 0.0
            if pct - last_pct >= 5 or time.time() - last_t > 60:
                last_pct, last_t = pct, time.time()
                txt = f"{size.strip()} · {speed.strip()} · noch {eta.strip()}"
                log(f"  Video {bar(pct / 100)}  {txt}")
                live(phase="video", vod=vod["id"], title=vod["title"], percent=round(pct, 1), detail=txt)
    if p.wait() != 0:
        raise RuntimeError(" / ".join(tail)[-300:] or "yt-dlp Fehler")
    log("  ✔ Video fertig")


def collect_tiktok(acc):
    d = os.path.join(DATA, "tiktok", acc)
    os.makedirs(d, exist_ok=True)
    live(phase="tiktok", title=f"@{acc}", percent=None, detail="Posts abrufen")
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
        log("Sammler läuft schon – Live-Ausgabe: run.sh live")
        return
    t0 = time.time()
    st, allow = settings(), allowlist()
    status = {"last_run": now(), "errors": [], "vods_new": 0}
    log("══ Sammellauf startet ══ " + f"{free_gb():.0f} GB frei · Streamer: {', '.join(allow['streamers']) or '–'}")
    if not allow["streamers"] and not allow["tiktok_accounts"]:
        log("Erlaubnis-Liste ist leer (config/allowlist.json) – nichts zu tun.")
    for login in allow["streamers"]:
        live(phase="liste", title=login, percent=None, detail="VODs abfragen")
        try:
            vods = twitch.channel_vods(login, st["vods_per_channel"])
        except Exception as e:
            status["errors"].append(f"{login}: {e}")
            log(f"{login}: {e}")
            continue
        vods = [v for v in vods if (time.time() - v["created"]) / 86400 <= st["max_vod_age_days"]]
        log(f"── {login}: {len(vods)} VODs ──")
        for k, vod in enumerate(vods, start=1):
            age = (time.time() - vod["created"]) / 86400
            d = os.path.join(DATA, "vods", vod["id"])
            os.makedirs(d, exist_ok=True)
            fresh = not os.path.exists(os.path.join(d, "meta.json"))
            write(os.path.join(d, "meta.json"), {**vod, "updated": now()})
            have = os.listdir(d)
            if "chat.jsonl.gz" in have and any(f.startswith("video.") and not f.endswith((".part", ".ytdl")) for f in have) and age >= 14:
                continue
            try:
                log(f"[{k}/{len(vods)}] VOD {vod['id']} „{vod['title'][:60]}“ · {vod['length'] // 3600}h{vod['length'] % 3600 // 60:02d} · vor {age:.0f} Tagen")
                if age < 14 or not os.path.exists(os.path.join(d, "clips.json")):
                    live(phase="clips", vod=vod["id"], title=vod["title"], percent=None, detail="Zuschauer-Clips")
                    clips = twitch.community_clips(login, vod["id"])
                    write(os.path.join(d, "clips.json"), {"fetched": now(), "clips": clips})
                    top = max((c["views"] for c in clips), default=0)
                    log(f"  ✔ {len(clips)} Zuschauer-Clips (meistgesehen: {top:,} Aufrufe)".replace(",", "."))
                if age < 0.25:
                    log("  Stream läuft evtl. noch – Chat und Video beim nächsten Lauf")
                    continue
                collect_chat(vod, d, st["chat_workers"])
                if free_gb() < st["min_free_gb"]:
                    status["errors"].append(f"Speicher fast voll ({free_gb():.0f} GB frei) – keine Videos mehr")
                    log("  ! " + status["errors"][-1])
                else:
                    collect_video(vod, d, st["video_format"])
                status["vods_new"] += int(fresh)
            except Exception as e:
                status["errors"].append(f"VOD {vod['id']}: {e}")
                log(f"  ✘ Fehler: {e}")
    for acc in allow["tiktok_accounts"]:
        try:
            collect_tiktok(acc)
        except Exception as e:
            status["errors"].append(f"TikTok @{acc}: {e}")
            log(f"TikTok @{acc}: {e}")
    status["free_gb"] = round(free_gb(), 1)
    status["finished"] = now()
    write(os.path.join(DATA, "status.json"), status)
    live()
    log(f"══ Fertig in {(time.time() - t0) / 60:.0f} min: {status['vods_new']} neue VODs, "
        f"{len(status['errors'])} Fehler, {status['free_gb']} GB frei. Nächster Lauf in 3 h. ══")
