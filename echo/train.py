"""Training von EchoNet auf allen fertigen Streams (fortsetzbar: Checkpoint alle 250 Schritte und beim Pausieren)."""
import json
import math
import os
import time

import numpy as np

from echo import data as D
from echo.common import DATA, live, log, now, read, settings, write

STATE = os.path.join(DATA, "train_state.json")


def losses(out, b):
    import torch
    import torch.nn.functional as Fn
    tgt = b["echo"]
    valid = ~torch.isnan(tgt)
    err = out["echo"] - torch.nan_to_num(tgt)
    err = torch.where(b["sat"] & (err > 0), torch.zeros_like(err), err)        # volle Sekunde: nur Unterschätzen bestrafen
    hub = Fn.huber_loss(err, torch.zeros_like(err), reduction="none", delta=1.0)
    l_echo = (hub * valid).sum() / valid.sum().clamp(min=1)
    w = b["clsw"]
    l_cls = (-(b["cls"] * Fn.log_softmax(out["cls"], -1)).sum(-1) * w).sum() / w.sum().clamp(min=1e-3)
    cw = b["clip_w"]
    l_clip = (Fn.binary_cross_entropy_with_logits(out["clip"], b["clip_pos"], reduction="none") * cw).sum() / cw.sum().clamp(min=1e-3)
    vv = ~torch.isnan(b["clip_views"])
    l_views = Fn.huber_loss(out["views"][vv], b["clip_views"][vv]) if bool(vv.any()) else out["views"].sum() * 0
    total = l_echo + 0.5 * l_cls + l_clip + 0.3 * l_views
    return total, {"echo": float(l_echo), "cls": float(l_cls), "clip": float(l_clip), "views": float(l_views)}


def should_train():
    st = settings()
    ready = D.ready_dirs()
    state = read(STATE, {}) or {}
    if state.get("status") in ("running", "paused"):
        return True
    if len(ready) < st["min_streams_train"]:
        return False
    new = len(ready) - int(state.get("streams", 0))
    old = time.time() - float(state.get("finished_ts", 0)) > st["retrain_days"] * 86400
    return new >= st["retrain_new_streams"] or (old and new > 0)


def run(tick, dev="cuda", steps_override=None, model_kw=None):
    import torch
    from safetensors.torch import save_file
    from echo.model import EchoNet
    state = read(STATE, {}) or {}
    resume = state.get("status") in ("running", "paused") and state.get("run")
    run_id = state["run"] if resume else time.strftime("%Y%m%d-%H%M")
    rdir = os.path.join(DATA, "runs", run_id)
    os.makedirs(rdir, exist_ok=True)
    ready = D.ready_dirs()
    if resume and state.get("dirs"):
        ready = [d for d in state["dirs"] if os.path.isdir(d)]
    train = [D.Stream(d) for d in ready if D.split_of(os.path.basename(d)) == "train"]
    train = [s for s in train if s.T > D.W + 60]
    if not train:
        log("Training: keine Trainings-Streams.")
        return None
    dims = {m: int(train[0].feats[m].shape[1]) for m in D.MODS}
    model = EchoNet(dims, **(model_kw or {})).to(dev)
    n_params = sum(p.numel() for p in model.parameters()) / 1e6
    bs = 16
    steps = steps_override or int(np.clip(30 * sum(s.T for s in train) / (bs * D.W), 2000, 20000))
    opt = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=0.05)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 500) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / steps))))
    ckpt = os.path.join(rdir, "ckpt.pt")
    start = 0
    if resume and os.path.exists(ckpt):
        sd = torch.load(ckpt, map_location=dev, weights_only=True)
        model.load_state_dict(sd["model"])
        opt.load_state_dict(sd["opt"])
        sched.load_state_dict(sd["sched"])
        start = int(sd["step"])
        log(f"Training {run_id}: setze fort bei Schritt {start}/{steps}")
    else:
        log(f"Training {run_id}: {len(train)} Streams, {n_params:.1f} Mio. Parameter, {steps} Schritte")
    step = start

    def save(status):
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(), "step": step}, ckpt + ".tmp")
        os.replace(ckpt + ".tmp", ckpt)
        write(STATE, {**(read(STATE, {}) or {}), "run": run_id, "status": status, "step": step, "steps": steps,
                      "dirs": ready, "streams": len(ready), "updated": now()})

    save("running")
    rng = np.random.default_rng(1000 + start)
    model.train()
    t0, avg = time.time(), {}
    try:
        while step < steps:
            b = D.to_torch(D.sample_batch(train, rng, bs), dev)
            with torch.autocast("cuda" if dev.startswith("cuda") else "cpu", dtype=torch.bfloat16, enabled=dev.startswith("cuda")):
                out = model(b)
            loss, parts = losses({k: v.float() for k, v in out.items()}, b)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            step += 1
            for k, v in parts.items():
                avg[k] = 0.98 * avg.get(k, v) + 0.02 * v
            if step % 50 == 0:
                tick()
                rate = (step - start) / max(1e-6, time.time() - t0)
                txt = f"Schritt {step}/{steps} · Echo-Fehler {avg['echo']:.3f} · Clip {avg['clip']:.3f} · noch ~{(steps - step) / max(rate, 1e-6) / 60:.0f} min"
                live("gpu", phase="train", title=f"Training {run_id}", percent=round(100 * step / steps, 1), detail=txt)
                if step % 500 == 0:
                    log("  " + txt)
            if step % 250 == 0:
                save("running")
    except BaseException:
        save("paused")
        raise
    save_file({k: v.detach().float().cpu().contiguous() for k, v in model.state_dict().items()}, os.path.join(rdir, "model.safetensors"))
    with open(os.path.join(rdir, "config.json"), "w", encoding="utf-8") as f:
        json.dump({"model": model.cfg, "W": D.W, "P": D.P, "H": D.H, "feature_version": "v1", "steps": steps,
                   "train_streams": [s.id for s in train], "loss": avg, "finished": now()}, f, indent=2)
    write(STATE, {"run": run_id, "status": "trained", "streams": len(ready), "finished_ts": time.time(), "updated": now()})
    log(f"✔ Training {run_id} fertig ({(time.time() - t0) / 60:.0f} min)")
    return rdir
