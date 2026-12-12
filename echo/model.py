"""EchoNet: sieht Ton, Sprache und Bild eines Streams und sagt das Echo des Publikums voraus.

Zwei Zeitskalen: ein globales Gedächtnis über den ganzen Stream (15-s-Tokens, Running Gags, Stimmung)
und ein lokales Fenster (256 s, 1 Token pro Sekunde), das auf das Gedächtnis schaut.
Nur Standard-PyTorch (SDPA-Attention) -> läuft stabil auf RTX 50xx und 40xx. ~17 Mio. Parameter.
"""
import math

import torch
import torch.nn as nn

N_TIME = 16


def time_features(t):
    """Absolute Sekunden -> Sinus/Kosinus mit Perioden von 4 s bis ~6 h."""
    periods = torch.logspace(math.log10(4), math.log10(20000), N_TIME // 2, device=t.device)
    ang = 2 * math.pi * t.float().unsqueeze(-1) / periods
    return torch.cat([ang.sin(), ang.cos()], -1)


class Block(nn.Module):
    def __init__(self, d, heads, ff, drop):
        super().__init__()
        self.n1, self.nm, self.n2 = nn.LayerNorm(d), nn.LayerNorm(d), nn.LayerNorm(d)
        self.att = nn.MultiheadAttention(d, heads, dropout=drop, batch_first=True)
        self.ff = nn.Sequential(nn.Linear(d, ff), nn.GELU(), nn.Dropout(drop), nn.Linear(ff, d))
        self.drop = nn.Dropout(drop)

    def forward(self, x, mem=None, pad=None):
        q = self.n1(x)
        kv = q if mem is None else torch.cat([self.nm(mem), q], 1)
        a, _ = self.att(q, kv, kv, key_padding_mask=pad, need_weights=False)
        x = x + self.drop(a)
        return x + self.drop(self.ff(self.n2(x)))


def mlp(d, out):
    return nn.Sequential(nn.LayerNorm(d), nn.Linear(d, d), nn.GELU(), nn.Linear(d, out))


class EchoNet(nn.Module):
    def __init__(self, dims, d=384, heads=6, ff=1536, n_local=6, n_global=3, drop=0.1, horizon=15, n_cls=6):
        super().__init__()
        self.mods = list(dims)
        self.cfg = dict(dims=dict(dims), d=d, heads=heads, ff=ff, n_local=n_local, n_global=n_global, drop=drop,
                        horizon=horizon, n_cls=n_cls)
        self.proj = nn.ModuleDict({m: nn.Sequential(nn.LayerNorm(D), nn.Linear(D, d)) for m, D in dims.items()})
        self.missing = nn.ParameterDict({m: nn.Parameter(torch.zeros(d)) for m in dims})
        self.time_l, self.time_g = nn.Linear(N_TIME, d), nn.Linear(N_TIME, d)
        self.norm_in = nn.LayerNorm(d)
        self.glob = nn.ModuleList([Block(d, heads, ff, drop) for _ in range(n_global)])
        self.loc = nn.ModuleList([Block(d, heads, ff, drop) for _ in range(n_local)])
        self.norm_out = nn.LayerNorm(d)
        self.head_echo, self.head_cls, self.head_clip = mlp(d, horizon), mlp(d, n_cls), mlp(d, 2)

    def embed(self, feats, avail, drop_p):
        keep = avail.bool()
        if self.training and drop_p > 0:
            B, _, M = keep.shape
            drop = torch.rand(B, 1, M, device=keep.device) < drop_p
            kept = keep & ~drop
            keep = torch.where(kept.any(-1, keepdim=True), kept, keep)   # mind. eine Modalität bleibt
        x = 0
        for i, m in enumerate(self.mods):
            h = self.proj[m](feats[m].float())
            x = x + torch.where(keep[..., i:i + 1], h, self.missing[m].to(h.dtype).expand_as(h))
        return x

    def forward(self, b, drop_p=0.15):
        g = self.norm_in(self.embed(b["g"], b["g_av"], drop_p) + self.time_g(time_features(b["g_t"])))
        for blk in self.glob:
            g = blk(g, pad=b["g_pad"])
        x = self.norm_in(self.embed(b["l"], b["l_av"], drop_p) + self.time_l(time_features(b["l_t"])))
        B, W = x.shape[:2]
        pad = torch.cat([b["g_pad"], torch.zeros(B, W, dtype=torch.bool, device=x.device)], 1)
        for blk in self.loc:
            x = blk(x, mem=g, pad=pad)
        x = self.norm_out(x)
        clip = self.head_clip(x)
        return {"echo": self.head_echo(x), "cls": self.head_cls(x), "clip": clip[..., 0], "views": clip[..., 1]}
