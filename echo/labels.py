"""Labels pro Stream-Sekunde aus dem Chat-Echo und den Zuschauer-Clips (kostenlos, ohne Handarbeit).

  z        Chat-Intensität: verschiedene Chatter/s relativ zum Stream-Normal (robuster z-Wert, NaN = unbekannt)
  sat      Sekunde war "voll" (mehr Nachrichten als eine Abfrage liefert) -> z ist dort eine Untergrenze
  cls      Anteil der Reaktionsarten in [t+2, t+15]: LACHEN SCHOCK HYPE CRINGE ANTWORT SONST
  clip_*   von Zuschauern geclippt (Gewichte: Clips außerhalb der Top-Liste fehlen -> Negative schwächer)
"""
import gzip
import json
import os
import re

import numpy as np

from echo import features as F
from echo.common import log, now, read, vod_dirs, write

VERSION = "v1"
CLASSES = ["LACHEN", "SCHOCK", "HYPE", "CRINGE", "ANTWORT", "SONST"]
_I = re.I
RX = [
    (re.compile(r"\b(kekw\w*|kekl|lul\w*|omegalul|icant|pepelaugh|x+d+|(?:ha){2,}h?|(?:he){2,}|lol|lmao|lmfao|kek)\b|😂|🤣|💀|ich kann nicht mehr", _I), None),
    (re.compile(r"\b(wtf|bruh|monka\w*|omg|nani|wie bitte|wa{2,}s+|digga+)\b|\?{3,}|😳|😱|🤯", _I), re.compile(r"\bWA+S+\b|\bALTER\b|(^|\s)D:(\s|$)")),
    (re.compile(r"\b(pog\w*|letsgo+|lets go+|gg|ez|clap|goat|hype|sheesh)\b|🔥|🐐", _I), re.compile(r"\bW+\b")),
    (re.compile(r"\b(cringe|awkward|monkahmm|sadge|fremdscham|weirdchamp|bedge)\b|😬", _I), re.compile(r"\bL+\b")),
]
ANSWER = re.compile(r"\s*([0-9]|ja|nein|[+\-]|[ab])\s*", _I)


def classify(text):
    t = (text or "").strip()
    if not t or t.startswith("!"):
        return -1
    if ANSWER.fullmatch(t):
        return 4
    for i, (ci, cs) in enumerate(RX):
        if ci.search(t) or (cs is not None and cs.search(t)):
            return i
    return 5


def ldir(d):
    return os.path.join(d, "labels", VERSION)


def has_labels(d):
    return os.path.exists(os.path.join(ldir(d), "labels.npz"))


def needs(d):
    if not F.is_done(d) or (read(os.path.join(d, "chat_meta.json"), {}) or {}).get("version") != 2:
        return False
    p = os.path.join(ldir(d), "labels.npz")
    if not os.path.exists(p):
        return True
    src = [os.path.join(d, f) for f in ("clips.json", "chat.jsonl.gz", "chat_meta.json")]
    return max(os.path.getmtime(f) for f in src if os.path.exists(f)) > os.path.getmtime(p)


def moments(clips, gap=0.5):
    out = []
    for c in sorted(clips, key=lambda c: c["t"]):
        s, e = c["t"], c["t"] + c["duration"]
        if out and s <= out[-1]["e"] - gap * min(c["duration"], out[-1]["e"] - out[-1]["s"]):
            m = out[-1]
            m["e"] = max(m["e"], e)
            m["views"] = max(m["views"], c["views"])
            m["n"] += 1
        else:
            out.append({"s": round(s, 1), "e": round(e, 1), "views": c["views"], "n": 1})
    return out


def best_lag(excite, z, max_lag=20):
    best, lag = -2.0, 6
    for L in range(0, max_lag + 1):
        a, b = excite[:len(excite) - L], z[L:]
        ok = ~np.isnan(b)
        if ok.sum() < 300:
            continue
        r = np.corrcoef(a[ok], b[ok])[0, 1]
        if np.isfinite(r) and r > best:
            best, lag = r, L
    return lag, float(best)


def build(d):
    from scipy.ndimage import median_filter, uniform_filter1d
    fm = read(os.path.join(F.fdir(d), "meta.json"), {}) or {}
    T = int(fm["T"])
    users = [set() for _ in range(T)]
    n = np.zeros(T, np.float32)
    cls = np.zeros((T, len(CLASSES)), np.float32)
    k = 0
    with gzip.open(os.path.join(d, "chat.jsonl.gz"), "rt", encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            t = int(row["t"])
            if not 0 <= t < T:
                continue
            c = classify(row.get("txt"))
            if c < 0:
                continue
            k += 1
            n[t] += 1
            cls[t, c] += 1
            users[t].add(row.get("u") or f"m{k}")
    r = np.array([len(u) for u in users], np.float32)
    cm = read(os.path.join(d, "chat_meta.json"), {}) or {}
    sat = np.zeros(T, bool)
    for s in cm.get("saturated", []):
        if 0 <= int(s) < T:
            sat[int(s)] = True
    x = np.log(uniform_filter1d(r, 3, mode="nearest") + 0.5)
    dev = x - median_filter(x, size=601, mode="nearest")
    mad = 1.4826 * float(np.median(np.abs(dev - np.median(dev)))) + 0.05
    z = (dev / mad).astype(np.float32)
    valid = uniform_filter1d((n > 0).astype(np.float32), 241, mode="nearest") > 0.15
    valid[:30] = False
    valid[-30:] = False
    z[~valid] = np.nan
    # Reaktionsarten in [t+2, t+15]
    cc = np.vstack([np.zeros((1, len(CLASSES)), np.float32), np.cumsum(cls, 0)])
    ia, ib = np.minimum(np.arange(T) + 2, T), np.minimum(np.arange(T) + 16, T)
    win = cc[ib] - cc[ia]
    tot = win.sum(1)
    dist = win / np.maximum(tot, 1)[:, None]
    clsw = np.minimum(1.0, tot / 20.0)
    # Reaktionsverzögerung des Chats
    a = np.load(os.path.join(F.fdir(d), "audio.npy"), mmap_mode="r")
    K = len(fm.get("audio_classes", F.AUDIO_CLASSES))
    base = a.shape[1] - K - 4
    excite = np.asarray(a[:T, -1], np.float32) + np.asarray(a[:T, base:base + F.LAUGH_CLASSES], np.float32).max(1)
    lag, corr = best_lag(excite, z)
    # Zuschauer-Clips
    clips = (read(os.path.join(d, "clips.json"), {}) or {}).get("clips", [])
    views = np.array([c["views"] for c in clips], np.float32)
    med = float(np.median(views)) if len(views) else 0.0
    clip_pos = np.zeros(T, np.uint8)
    clip_w = np.full(T, 0.5, np.float16)
    clip_views = np.full(T, np.nan, np.float32)
    for c in clips:
        s, e = int(c["t"]), int(c["t"] + c["duration"])
        clip_w[max(0, s - 30):min(T, e + 30)] = 0.2
    for c in clips:
        if c["views"] >= max(2.0, med):
            s, e = max(0, int(c["t"])), min(T, int(c["t"] + c["duration"]))
            if e <= s:
                continue
            clip_pos[s:e] = 1
            clip_w[s:e] = 1.0
            v = np.log10(c["views"] + 1) - np.log10(med + 1)
            clip_views[s:e] = np.fmax(clip_views[s:e], v)
    out = ldir(d)
    os.makedirs(out, exist_ok=True)
    np.savez_compressed(os.path.join(out, "labels.npz"), z=z, sat=sat, cls=dist.astype(np.float16),
                        clsw=clsw.astype(np.float16), clip_pos=clip_pos, clip_w=clip_w, clip_views=clip_views)
    write(os.path.join(out, "meta.json"), {"version": VERSION, "T": T, "lag": int(lag), "lag_corr": round(corr, 3),
                                           "messages": int(n.sum()), "chatters_peak": int(r.max()) if T else 0,
                                           "clip_median_views": med, "moments": moments(clips), "built": now()})
    return lag


def update_all():
    done = 0
    for d in vod_dirs():
        try:
            if needs(d):
                lag = build(d)
                done += 1
                log(f"  Labels {os.path.basename(d)}: Chat-Verzögerung {lag} s")
        except Exception as e:
            log(f"  Labels {os.path.basename(d)}: Fehler {e}")
    return done
