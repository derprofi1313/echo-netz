"""GPU-Arbeit (Timer alle 20 min): Merkmale -> Labels -> Training -> Bewertung.
Pausiert sofort, wenn gespielt wird; macht beim nächsten Mal genau dort weiter."""
import os
import signal
import time
import traceback

from echo import data as D
from echo import features as F
from echo import guard
from echo import labels as L
from echo import train as TR
from echo.common import DATA, live, log, now, read, vod_dirs, video_file, write

ERR = "feature_errors_v2.json"   # v2: Fehlversuche aus dem Whisper-Speicherfehler zählen nicht mehr


def _stop(*_):
    raise SystemExit("gestoppt")


def run():
    import fcntl
    os.makedirs(DATA, exist_ok=True)
    lock = open(os.path.join(DATA, ".gpu.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    signal.signal(signal.SIGTERM, _stop)
    r = guard.reason()
    if r:
        live("gpu", phase="pause", title="GPU-Arbeit pausiert", percent=None, detail=r)
        return
    try:
        import torch
        if not torch.cuda.is_available():
            live("gpu", phase="pause", title="Keine Grafikkarte", percent=None, detail="NVIDIA-Treiber fehlt? (run.sh doctor)")
            return
    except Exception as e:
        live("gpu", phase="pause", title="PyTorch-Fehler", percent=None, detail=str(e)[:200])
        return

    def tick():
        guard.check(F.own_mb())

    try:
        errs = read(os.path.join(DATA, ERR), {}) or {}
        todo = [d for d in vod_dirs() if video_file(d) and not F.is_done(d) and errs.get(os.path.basename(d), 0) < 3]
        todo.sort(key=lambda d: (read(os.path.join(d, "meta.json"), {}) or {}).get("created", 0))
        if todo:
            log(f"══ GPU: {len(todo)} Streams brauchen Merkmale ══")
        for i, d in enumerate(todo, 1):
            tick()
            try:
                F.extract(d, tick, f"[{i}/{len(todo)}]")
            except (guard.Paused, SystemExit, KeyboardInterrupt):
                raise
            except Exception as e:
                errs[os.path.basename(d)] = errs.get(os.path.basename(d), 0) + 1
                write(os.path.join(DATA, ERR), errs)
                log(f"  ✘ Merkmale {os.path.basename(d)}: {e}")
                log("    " + traceback.format_exc().strip().splitlines()[-1][:300])
            F._free()   # erst nach dem except: dann hält kein Traceback mehr GPU-Tensoren fest
        n = L.update_all()
        if n:
            log(f"Labels: {n} Streams aktualisiert, {len(D.ready_dirs())} bereit fürs Training")
        if TR.should_train():
            from echo import evaluate
            rdir = TR.run(tick)
            live("gpu", phase="eval", title="Bewertung", percent=None, detail="Test-Streams")
            evaluate.run(rdir)
        live("gpu")
    except guard.Paused as e:
        log(f"GPU pausiert: {e} – geht danach automatisch weiter")
        live("gpu", phase="pause", title="GPU-Arbeit pausiert", percent=None, detail=str(e))
    except SystemExit:
        live("gpu", phase="pause", title="GPU-Arbeit gestoppt", percent=None, detail="wird beim nächsten Timer fortgesetzt")
        raise


def pause(arg):
    """run.sh pause 2h | 30m | aus"""
    p = os.path.join(DATA, "pause_until")
    if arg in ("aus", "off", "0", "weiter"):
        if os.path.exists(p):
            os.remove(p)
        print("Pause aufgehoben.")
        return
    mult = {"h": 3600, "m": 60}.get(arg[-1:], 3600)
    num = float(arg[:-1] if arg[-1:] in "hm" else arg)
    until = time.time() + num * mult
    with open(p, "w") as f:
        f.write(str(until))
    print(f"GPU-Arbeit pausiert bis {time.strftime('%H:%M', time.localtime(until))}. Laufendes Training stoppt innerhalb von ~1 min.")
