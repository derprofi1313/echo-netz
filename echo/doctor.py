"""Selbsttest: Grafikkarte, PyTorch, ffmpeg, yt-dlp, Speicher, Erlaubnis-Liste."""
import os
import shutil
import subprocess
import sys

from echo.common import DATA, allowlist, free_gb, now, write


def run():
    ok_all, rep = True, {}

    def line(name, ok, detail):
        nonlocal ok_all
        ok_all &= bool(ok)
        rep[name] = {"ok": bool(ok), "detail": detail}
        print(f"  {'✔' if ok else '✘'} {name}: {detail}")

    print("ECHO-Netz Selbsttest")
    try:
        import torch
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            cap = ".".join(map(str, torch.cuda.get_device_capability(0)))
            x = torch.randn(512, 512, device="cuda")
            (x @ x).sum().item()
            vram = torch.cuda.get_device_properties(0).total_memory / 2**30
            line("GPU", True, f"{name}, {vram:.0f} GB, Compute {cap}, PyTorch {torch.__version__}")
        else:
            line("GPU", False, f"PyTorch {torch.__version__} sieht keine CUDA-Grafikkarte (Treiber?)")
    except Exception as e:
        line("GPU", False, f"PyTorch-Fehler: {e}")
    try:
        import transformers
        line("KI-Bibliotheken", True, f"transformers {transformers.__version__}")
    except Exception as e:
        line("KI-Bibliotheken", False, str(e)[:120])
    ff = shutil.which("ffmpeg")
    line("ffmpeg", bool(ff), subprocess.run([ff, "-version"], capture_output=True, text=True).stdout.split("\n")[0][:60] if ff else "fehlt")
    yt = subprocess.run([sys.executable, "-m", "yt_dlp", "--version"], capture_output=True, text=True).stdout.strip()
    line("yt-dlp", bool(yt), yt or "fehlt")
    gb = free_gb()
    line("Speicher", gb > 100, f"{gb:.0f} GB frei in {DATA}" + ("" if gb > 300 else " (empfohlen: 300+ GB)"))
    a = allowlist()
    line("Erlaubnis-Liste", True, f"{len(a['streamers'])} Streamer, {len(a['tiktok_accounts'])} TikTok-Konten")
    write(os.path.join(DATA, "doctor.json"), {"time": now(), "checks": rep})
    return 0 if ok_all else 1
