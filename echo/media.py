import json
import shutil
import subprocess

import numpy as np

SR = 16000


def ffmpeg():
    return shutil.which("ffmpeg") or "ffmpeg"


def duration(path):
    p = subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                       capture_output=True, text=True)
    return float(json.loads(p.stdout or "{}").get("format", {}).get("duration") or 0)


def load_audio(path):
    """Ganzer Ton als float32, 16 kHz mono (5 h = ca. 1,2 GB RAM)."""
    p = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg Ton: " + p.stderr.decode("utf-8", "ignore")[-300:])
    return np.frombuffer(p.stdout, np.float32)


def save_opus(path, out):
    subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-y", "-i", path, "-vn", "-ac", "1", "-ar", str(SR),
                    "-c:a", "libopus", "-b:a", "24k", out], capture_output=True)


def frames(path, size=224, batch=256, fps=1):
    """Bilder (1 pro Sekunde) als uint8 [n,size,size,3], in Paketen."""
    cmd = [ffmpeg(), "-nostdin", "-v", "error", "-threads", "4", "-i", path, "-an",
           "-vf", f"fps={fps},scale={size}:{size}:flags=bilinear", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    fs = size * size * 3
    try:
        while True:
            buf = p.stdout.read(fs * batch)
            n = len(buf) // fs
            if n == 0:
                break
            yield np.frombuffer(buf[:n * fs], np.uint8).reshape(n, size, size, 3)
    finally:
        p.kill()
        p.wait()
