import hashlib
import os

import numpy as np

from echo import features as F
from echo import labels as L
from echo.common import read, vod_dirs

MODS = ("audio", "text", "vision")
H = 15        # Echo-Horizont in Sekunden
W = 256       # lokales Fenster
P = 15        # Sekunden pro globalem Token
GMAX = 1200   # max. globale Tokens im Training (5 h)


def split_of(vod_id):
    """Fest pro VOD (Hash): 20 % Test, 10 % Validierung, 70 % Training. Nie ein Stream in zwei Teilen."""
    h = int(hashlib.sha1(str(vod_id).encode()).hexdigest(), 16) % 10
    return "test" if h < 2 else "val" if h == 2 else "train"


def ready_dirs():
    return [d for d in vod_dirs() if F.is_done(d) and L.has_labels(d)]


class Stream:
    def __init__(self, d):
        self.d, self.id = d, os.path.basename(d)
        fd = F.fdir(d)
        self.feats = {m: np.load(os.path.join(fd, f"{m}.npy"), mmap_mode="r") for m in MODS}
        self.avail = np.load(os.path.join(fd, "mask.npy")).astype(bool)
        lab = np.load(os.path.join(L.ldir(d), "labels.npz"))
        self.lab = {k: lab[k] for k in lab.files}
        self.meta = read(os.path.join(L.ldir(d), "meta.json"), {}) or {}
        self.T = int(min([len(self.lab["z"]), len(self.avail)] + [len(f) for f in self.feats.values()]))
        self._pooled = None

    def pooled(self):
        if self._pooled is None:
            G = max(1, self.T // P)
            n = min(self.T, G * P)
            pf = {}
            for m, f in self.feats.items():
                a = np.asarray(f[:n], np.float32)
                if n < G * P:
                    a = np.pad(a, ((0, G * P - n), (0, 0)))
                pf[m] = a.reshape(G, P, -1).mean(1).astype(np.float16)
            av = self.avail[:n]
            if n < G * P:
                av = np.pad(av, ((0, G * P - n), (0, 0)))
            self._pooled = (pf, av.reshape(G, P, -1).any(1))
        return self._pooled

    def local(self, t0, w=W):
        return {m: np.asarray(f[t0:t0 + w], np.float32) for m, f in self.feats.items()}, self.avail[t0:t0 + w]

    def targets(self, t0, w=W):
        idx = t0 + np.arange(w)[:, None] + np.arange(1, H + 1)[None]
        ok = idx < self.T
        idx = np.minimum(idx, self.T - 1)
        z = self.lab["z"][idx].astype(np.float32)
        z[~ok] = np.nan
        sl = slice(t0, t0 + w)
        return {"echo": z, "sat": self.lab["sat"][idx] & ok, "cls": self.lab["cls"][sl].astype(np.float32),
                "clsw": self.lab["clsw"][sl].astype(np.float32), "clip_pos": self.lab["clip_pos"][sl].astype(np.float32),
                "clip_w": self.lab["clip_w"][sl].astype(np.float32), "clip_views": self.lab["clip_views"][sl].astype(np.float32)}


def collate(items, with_targets=True):
    """items: [(stream, t0, g0, span)] -> numpy-Batch (gleich lange lokale Fenster, globale Tokens aufgefüllt)."""
    B, Gm = len(items), max(it[3] for it in items)
    s0 = items[0][0]
    dims = {m: s0.feats[m].shape[1] for m in MODS}
    b = {"l": {m: np.zeros((B, W, D), np.float32) for m, D in dims.items()}, "l_av": np.zeros((B, W, 3), bool),
         "l_t": np.zeros((B, W), np.float32), "g": {m: np.zeros((B, Gm, D), np.float32) for m, D in dims.items()},
         "g_av": np.zeros((B, Gm, 3), bool), "g_t": np.zeros((B, Gm), np.float32), "g_pad": np.ones((B, Gm), bool)}
    tg = []
    for i, (s, t0, g0, span) in enumerate(items):
        lf, la = s.local(t0)
        n = len(la)
        for m in MODS:
            b["l"][m][i, :n] = lf[m]
        b["l_av"][i, :n] = la
        b["l_t"][i] = t0 + np.arange(W)
        pf, pav = s.pooled()
        for m in MODS:
            b["g"][m][i, :span] = pf[m][g0:g0 + span]
        b["g_av"][i, :span] = pav[g0:g0 + span]
        b["g_t"][i, :span] = (g0 + np.arange(span)) * P + P / 2
        b["g_pad"][i, :span] = False
        if with_targets:
            tg.append(s.targets(t0))
    if with_targets:
        for k in tg[0]:
            b[k] = np.stack([t[k] for t in tg])
    return b


def sample_batch(streams, rng, bs=16):
    items = []
    for _ in range(bs):
        s = streams[int(rng.integers(len(streams)))]
        t0 = int(rng.integers(0, s.T - W))
        _, pav = s.pooled()
        G = len(pav)
        span = int(min(G, GMAX, rng.integers(120, 1201)))       # 30-300 min Kontext (Projekte sind oft Ausschnitte)
        c = (t0 + W // 2) // P
        g0 = int(np.clip(c - rng.integers(0, span), 0, max(0, G - span)))
        items.append((s, t0, g0, span))
    return collate(items)


def to_torch(b, dev):
    import torch
    out = {}
    for k, v in b.items():
        if isinstance(v, dict):
            out[k] = {m: torch.from_numpy(a).to(dev, non_blocking=True) for m, a in v.items()}
        else:
            out[k] = torch.from_numpy(v).to(dev, non_blocking=True)
    return out
