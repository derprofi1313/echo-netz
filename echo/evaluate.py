"""Bewertung auf Test-Streams, die das Netz nie gesehen hat.

Hauptzahl: Wie viele der Momente, die Zuschauer geclippt haben, findet das Netz unter seinen Top-N
(N = 1 Vorschlag pro 12 Stream-Minuten, wie die Pipeline)? Vergleich: reine Lautstärke/Lach-Heuristik.
Ein Modell wird nur "aktuell", wenn es die Heuristik klar schlägt und besser ist als das bisherige.
"""
import json
import os
import shutil

import numpy as np

from echo import data as D
from echo.common import DATA, log, now, read, write


def load_model(rdir, dev="cuda"):
    import torch
    from safetensors.torch import load_file
    from echo.model import EchoNet
    cfg = json.load(open(os.path.join(rdir, "config.json"), encoding="utf-8"))["model"]
    m = EchoNet(cfg["dims"], d=cfg["d"], heads=cfg["heads"], ff=cfg["ff"], n_local=cfg["n_local"], n_global=cfg["n_global"],
                drop=cfg["drop"], horizon=cfg["horizon"], n_cls=cfg["n_cls"])
    m.load_state_dict(load_file(os.path.join(rdir, "model.safetensors")))
    return m.to(dev).eval()


def predict(model, s, dev="cuda", stride=128, bs=8):
    import torch
    T, W = s.T, D.W
    starts = list(range(0, max(1, T - W + 1), stride))
    if starts[-1] != max(0, T - W):
        starts.append(max(0, T - W))
    G = len(s.pooled()[1])
    echo = np.zeros((T, D.H), np.float32)
    clip = np.zeros(T, np.float32)
    cls = np.zeros((T, 6), np.float32)
    with torch.inference_mode():
        for i in range(0, len(starts), bs):
            ch = starts[i:i + bs]
            b = D.to_torch(D.collate([(s, t0, 0, G) for t0 in ch], with_targets=False), dev)
            out = model(b, drop_p=0)
            for j, t0 in enumerate(ch):
                a = 0 if t0 == 0 else W // 4
                e = W if t0 + W >= T else 3 * W // 4
                e = min(e, T - t0)
                echo[t0 + a:t0 + e] = out["echo"][j, a:e].float().cpu().numpy()
                clip[t0 + a:t0 + e] = torch.sigmoid(out["clip"][j, a:e].float()).cpu().numpy()
                cls[t0 + a:t0 + e] = torch.softmax(out["cls"][j, a:e].float(), -1).cpu().numpy()
    return echo, clip, cls


def _rank(x):
    from scipy.stats import rankdata
    return rankdata(x) / len(x)


def pick(score, n, radius=45):
    order, taken = np.argsort(-score), []
    for t in order:
        if all(abs(int(t) - u) > radius for u in taken):
            taken.append(int(t))
            if len(taken) >= n:
                break
    return taken


def recall(picks, moments):
    if not moments:
        return None
    hit = sum(any(m["s"] - 15 <= p <= m["e"] + 10 for p in picks) for m in moments)
    return hit / len(moments)


def avg_precision(score, y):
    if y.sum() == 0:
        return None
    o = np.argsort(-score)
    y = y[o]
    tp = np.cumsum(y)
    return float((tp / np.arange(1, len(y) + 1))[y > 0].mean())


def stream_metrics(s, echo, clip):
    from scipy.stats import spearmanr
    lag = int(np.clip(s.meta.get("lag", 6), 2, 12))
    T = s.T
    model_echo = echo[:, lag - 2:lag + 3].mean(1)
    z = s.lab["z"][:T]
    real = np.full(T, np.nan, np.float32)
    for t in range(T - lag - 3):
        w = z[t + lag - 2:t + lag + 3]
        if not np.isnan(w).all():
            real[t] = np.nanmean(w)
    ok = ~np.isnan(real)
    rho = float(spearmanr(model_echo[ok], real[ok]).correlation) if ok.sum() > 100 else None
    a = np.load(os.path.join(s.d, "features", "v1", "audio.npy"), mmap_mode="r")
    K = 20
    base = a.shape[1] - K - 4
    heur = np.asarray(a[:T, -1], np.float32) + np.asarray(a[:T, base:base + 6], np.float32).max(1)
    score = 0.5 * _rank(model_echo) + 0.5 * _rank(clip)
    meds = [m for m in s.meta.get("moments", [])]
    vmed = np.median([m["views"] for m in meds]) if meds else 0
    good = [m for m in meds if m["views"] >= vmed]
    n = max(3, int(T / 60 / 12))
    y = s.lab["clip_pos"][:T].astype(np.float32)
    return {"id": s.id, "spearman": rho, "recall_model": recall(pick(score, n), good),
            "recall_base": recall(pick(heur, n), good), "ap_model": avg_precision(clip, y), "ap_base": avg_precision(heur, y),
            "moments": len(good), "n": n}


def _mean(rows, k):
    v = [r[k] for r in rows if r.get(k) is not None]
    return round(float(np.mean(v)), 4) if v else None


def run(rdir, dev="cuda"):
    if not rdir:
        return None
    ready = D.ready_dirs()
    test = [d for d in ready if D.split_of(os.path.basename(d)) == "test"]
    if len(test) < 3:
        test += [d for d in ready if D.split_of(os.path.basename(d)) == "val"]
    model = load_model(rdir, dev)
    rows = []
    for d in test:
        s = D.Stream(d)
        if s.T < D.W + 60:
            continue
        echo, clip, _ = predict(model, s, dev)
        rows.append(stream_metrics(s, echo, clip))
    rep = {"run": os.path.basename(rdir), "streams": len(rows), "spearman": _mean(rows, "spearman"),
           "recall_model": _mean(rows, "recall_model"), "recall_base": _mean(rows, "recall_base"),
           "ap_model": _mean(rows, "ap_model"), "ap_base": _mean(rows, "ap_base"), "per_stream": rows, "created": now()}
    rm, rb = rep["recall_model"] or 0, rep["recall_base"] or 0
    rep["beats_baseline"] = bool(rows) and rm >= 1.1 * rb and rm > 0
    cur = read(os.path.join(DATA, "models", "current.json"), {}) or {}
    rep["promoted"] = rep["beats_baseline"] and rm > float(cur.get("recall_model") or 0)
    write(os.path.join(rdir, "report.json"), rep)
    log(f"Bewertung {rep['run']} auf {len(rows)} Test-Streams: Treffer {rm:.0%} (Heuristik {rb:.0%}), "
        f"Echo-Spearman {rep['spearman']}, Clip-AP {rep['ap_model']} (Heuristik {rep['ap_base']})")
    if rep["promoted"]:
        dst = os.path.join(DATA, "models", rep["run"])
        os.makedirs(dst, exist_ok=True)
        for f in ("model.safetensors", "config.json", "report.json"):
            shutil.copy2(os.path.join(rdir, f), os.path.join(dst, f))
        write(os.path.join(DATA, "models", "current.json"), {"run": rep["run"], "path": dst, "recall_model": rm,
                                                             "recall_base": rb, "promoted": now()})
        log(f"★ Neues bestes Modell: {rep['run']}")
    return rep
