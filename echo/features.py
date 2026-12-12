"""Merkmale pro Stream-Sekunde aus eingefrorenen, vortrainierten Modellen (läuft auf der GPU, fortsetzbar).

  audio.npy  [T, 768 + K + 4]  AST-Einbettung (AudioSet) + Wahrscheinlichkeiten für Lachen/Schreien/Jubel/... + Lautstärke
  text.npy   [T, 768 + 4]      Whisper-Transkript -> mehrsprachige Satz-Einbettung der Wörter in [t-8, t+2] + Sprechtempo
  vision.npy [T, 768 + 2]      SigLIP-Bild-Einbettung (1 Bild/s) + Bildwechsel + Pixelbewegung
  mask.npy   [T, 3]            Ton / Sprache / Bild vorhanden
"""
import gc
import os
import re
import time

import numpy as np

from echo import media
from echo.common import live, log, now, read, video_file, write

VERSION = "v1"
ASR_ID = "openai/whisper-large-v3-turbo"
AST_ID = "MIT/ast-finetuned-audioset-10-10-0.4593"
TXT_ID = "intfloat/multilingual-e5-base"
IMG_ID = "google/siglip-base-patch16-224"
AUDIO_CLASSES = ["Laughter", "Baby laughter", "Giggle", "Snicker", "Belly laugh", "Chuckle, chortle", "Screaming", "Shout",
                 "Yell", "Children shouting", "Cheering", "Applause", "Crowd", "Music", "Speech", "Gasp", "Explosion",
                 "Gunshot, gunfire", "Silence", "Sigh"]
LAUGH_CLASSES = 6          # die ersten 6 Klassen = Lachen
SR = media.SR
LAUGH_RX = re.compile(r"\b(haha\w*|hihi\w*|xd+|lol)\b", re.I)


def _save(path, arr):
    """Atomar speichern: ein Abbruch (Spiel gestartet) hinterlässt nie eine halbe Datei."""
    with open(path + ".tmp", "wb") as f:
        np.save(f, arr)
    os.replace(path + ".tmp", path)


def fdir(d):
    return os.path.join(d, "features", VERSION)


def is_done(d):
    return os.path.exists(os.path.join(fdir(d), "done.json"))


def own_mb():
    try:
        import torch
        return int(torch.cuda.memory_reserved() / 2 ** 20) + 600 if torch.cuda.is_available() else 0
    except Exception:
        return 0


def _free():
    import torch
    gc.collect()
    torch.cuda.empty_cache()


def _smooth(x, n):
    from scipy.ndimage import uniform_filter1d
    return uniform_filter1d(np.asarray(x, np.float32), n, mode="nearest")


# ---------------------------------------------------------------- Ton
def loudness(audio, T):
    from scipy.ndimage import median_filter
    n = T * SR
    a = audio[:n] if len(audio) >= n else np.pad(audio, (0, n - len(audio)))
    sub = a.reshape(T, 20, SR // 20)
    db = 20 * np.log10(np.sqrt((sub * sub).mean(-1)) + 1e-6)          # 50-ms-Pegel
    mean_db, peak_db = db.mean(1), db.max(1)
    rel = mean_db - median_filter(mean_db, size=121, mode="nearest")
    return np.stack([(mean_db + 60) / 60, (peak_db + 60) / 60, rel / 20, np.clip(rel, 0, 20) / 20], 1).astype(np.float32)


def _fbank(audio, dev):
    """Kaldi-Fbank wie ASTFeatureExtractor, aber auf der GPU über den ganzen Stream (100 Frames/s)."""
    import torch
    from transformers.audio_utils import mel_filter_bank, window_function
    mel = torch.tensor(mel_filter_bank(num_frequency_bins=257, num_mel_filters=128, min_frequency=20, max_frequency=SR // 2,
                                       sampling_rate=SR, norm=None, mel_scale="kaldi", triangularize_in_mel_space=True),
                       dtype=torch.float32, device=dev)
    win = torch.tensor(window_function(400, "hann", periodic=False), dtype=torch.float32, device=dev)
    n_frames = max(0, (len(audio) - 400) // 160 + 1)
    out = []
    for f0 in range(0, n_frames, 60000):
        f1 = min(n_frames, f0 + 60000)
        seg = torch.from_numpy(np.array(audio[f0 * 160:(f1 - 1) * 160 + 400], np.float32)).to(dev)
        fr = seg.unfold(0, 400, 160)
        fr = fr - fr.mean(1, keepdim=True)
        fr = torch.cat([fr[:, :1] * (1 - 0.97), fr[:, 1:] - 0.97 * fr[:, :-1]], 1)
        spec = torch.fft.rfft(fr * win, n=512).abs() ** 2
        out.append(torch.log(torch.clamp(spec @ mel, min=1.192092955078125e-07)).half())
    fb = torch.cat(out) if out else torch.zeros(1, 128, dtype=torch.float16, device=dev)
    return (fb + 4.2677393) / (4.5689974 * 2)


def run_audio(audio, T, tick, say):
    import torch
    from transformers import ASTForAudioClassification
    dev = "cuda"
    fb = _fbank(audio, dev)
    if fb.shape[0] < 1024:
        fb = torch.nn.functional.pad(fb, (0, 0, 0, 1024 - fb.shape[0]))
    m = ASTForAudioClassification.from_pretrained(AST_ID, torch_dtype=torch.float16).to(dev).eval()
    l2i = {k.lower(): v for k, v in m.config.label2id.items()}
    idx = [l2i.get(c.lower(), 0) for c in AUDIO_CLASSES]
    F = fb.shape[0]
    centers = np.arange(1, T + 1, 2)
    emb = np.zeros((len(centers), m.config.hidden_size), np.float16)
    prob = np.zeros((len(centers), len(idx)), np.float16)
    B, i, k = 48, 0, 0
    with torch.inference_mode():
        while i < len(centers):
            cs = centers[i:i + B]
            starts = np.clip(cs * 100 - 512, 0, F - 1024)
            oom = False
            try:
                x = torch.stack([fb[s:s + 1024] for s in starts])
                out = m(input_values=x, output_hidden_states=True)
                emb[i:i + len(cs)] = out.hidden_states[-1][:, 2:].float().mean(1).cpu().numpy()
                prob[i:i + len(cs)] = torch.sigmoid(out.logits[:, idx].float()).cpu().numpy()
            except torch.cuda.OutOfMemoryError:
                oom = True
            if oom:
                x = out = None
                B = _smaller(B, "AST")
                continue
            i, k = i + len(cs), k + 1
            if k % 25 == 0:
                tick()
                say(i / len(centers))
    del m, fb
    _free()
    sec = np.minimum(np.arange(T) // 2, len(centers) - 1)
    return emb[sec], prob[sec]


# ---------------------------------------------------------------- Sprache
def _smaller(bs, what):
    """Grafikspeicher voll: aufräumen und mit halber Batchgröße weitermachen."""
    _free()
    if bs <= 1:
        raise RuntimeError(f"{what}: Grafikspeicher reicht auch mit Batch 1 nicht")
    log(f"  Grafikspeicher knapp – {what} jetzt mit Batch {bs // 2}")
    return bs // 2


def _spread(text, s, e):
    """Wörter eines Satzes gleichmäßig (nach Zeichenlänge) über seine Dauer verteilen."""
    ws = text.split()
    if not ws:
        return []
    if e is None or e <= s:
        e = s + 0.35 * len(ws)
    tot, acc, out = sum(len(w) + 1 for w in ws), 0, []
    for w in ws:
        a = s + (e - s) * acc / tot
        acc += len(w) + 1
        out.append((w, a, s + (e - s) * acc / tot))
    return out


def transcribe(audio, tick, say):
    """Whisper mit Satz-Zeitstempeln. (Wort-Zeitstempel brauchen alle Encoder-Attentions: >40 GB bei Batch 16.)"""
    import torch
    from transformers import pipeline
    asr = pipeline("automatic-speech-recognition", model=ASR_ID, torch_dtype=torch.float16, device="cuda:0")
    words, CH, bs, k = [], SR * 600, 16, 0
    n = max(1, (len(audio) + CH - 1) // CH)
    while k < n:
        tick()
        say(k / n)
        seg = np.array(audio[k * CH:(k + 1) * CH], np.float32)
        if len(seg) < SR or float(np.sqrt(np.mean(seg[::50] ** 2))) < 1e-4:
            k += 1
            continue
        oom = False
        try:
            out = asr({"raw": seg, "sampling_rate": SR}, chunk_length_s=30, batch_size=bs, return_timestamps=True,
                      generate_kwargs={"language": "german", "task": "transcribe"})
        except torch.cuda.OutOfMemoryError:
            oom = True
        if oom:
            bs = _smaller(bs, "Whisper")
            continue
        for c in out.get("chunks") or []:
            s, e = c.get("timestamp") or (None, None)
            if s is None:
                continue
            for w, a, b in _spread(c.get("text") or "", s, e):
                words.append({"w": w, "s": round(a + k * 600, 2), "e": round(b + k * 600, 2)})
        k += 1
    del asr
    _free()
    return words


def run_text(words, T, tick, say):
    import torch
    from transformers import AutoModel, AutoTokenizer
    words = sorted((w for w in words if w.get("w")), key=lambda w: w["s"])
    s = np.array([w["s"] for w in words], np.float64)
    ws = [w["w"] for w in words]
    steps = np.arange(0, T, 2)
    texts = []
    for c in steps:
        a, b = np.searchsorted(s, c - 8), np.searchsorted(s, c + 2)
        texts.append(" ".join(ws[a:b])[-400:])
    tok = AutoTokenizer.from_pretrained(TXT_ID)
    m = AutoModel.from_pretrained(TXT_ID, torch_dtype=torch.float16).to("cuda").eval()
    emb = np.zeros((len(steps), m.config.hidden_size), np.float16)
    idx = [i for i, t in enumerate(texts) if t.strip()]
    with torch.inference_mode():
        for j in range(0, len(idx), 256):
            ii = idx[j:j + 256]
            enc = tok(["query: " + texts[i] for i in ii], max_length=96, truncation=True, padding=True,
                      return_tensors="pt").to("cuda")
            h = m(**enc).last_hidden_state.float()
            mk = enc["attention_mask"].unsqueeze(-1).float()
            e = torch.nn.functional.normalize((h * mk).sum(1) / mk.sum(1).clamp(min=1), dim=-1)
            emb[ii] = e.cpu().numpy()
            if (j // 256) % 10 == 0:
                tick()
                say(j / max(1, len(idx)))
    del m
    _free()
    cnt, q, laugh = np.zeros(T, np.float32), np.zeros(T, np.float32), np.zeros(T, np.float32)
    for w, st in zip(ws, s):
        t = int(st)
        if 0 <= t < T:
            cnt[t] += 1
            q[t] = max(q[t], float("?" in w))
            laugh[t] += bool(LAUGH_RX.search(w))
    misc = np.stack([np.clip(_smooth(cnt, 5) / 4, 0, 2), np.clip(_smooth(cnt, 10) / 3, 0, 2),
                     _smooth(q, 5), np.clip(_smooth(laugh, 5), 0, 1)], 1)
    sec = np.minimum(np.arange(T) // 2, len(steps) - 1)
    has = np.array([bool(texts[i].strip()) for i in sec])
    return emb[sec], misc.astype(np.float32), has


# ---------------------------------------------------------------- Bild
def run_vision(video, T, tick, say):
    import torch
    from transformers import AutoModel
    m = AutoModel.from_pretrained(IMG_ID, torch_dtype=torch.float16).to("cuda").eval()
    embs, smalls = [], []
    with torch.inference_mode():
        for k, batch in enumerate(media.frames(video, size=224, batch=256)):
            x = torch.from_numpy(batch.copy()).to("cuda").permute(0, 3, 1, 2).half().div(255).sub(0.5).div(0.5)
            e = m.get_image_features(pixel_values=x)
            if not torch.is_tensor(e):
                e = e.pooler_output
            embs.append(torch.nn.functional.normalize(e.float(), dim=-1).cpu().numpy().astype(np.float16))
            smalls.append(batch[:, ::8, ::8].mean(-1).astype(np.float32))
            if k % 8 == 0:
                tick()
                say(min(0.99, k * 256 / max(1, T)))
    del m
    _free()
    E = np.concatenate(embs) if embs else np.zeros((0, 768), np.float16)
    S = np.concatenate(smalls) if smalls else np.zeros((0, 28, 28), np.float32)
    n = min(len(E), T)
    out = np.zeros((T, E.shape[1] + 2), np.float32)
    out[:n, :-2] = E[:n]
    if n > 1:
        cos = (E[1:n].astype(np.float32) * E[:n - 1].astype(np.float32)).sum(1)
        out[1:n, -2] = 1 - cos
        out[1:n, -1] = np.abs(S[1:n] - S[:n - 1]).mean((1, 2)) / 64
    has = np.zeros(T, bool)
    has[:n] = True
    return out, has


# ---------------------------------------------------------------- Ablauf pro VOD
def extract(d, tick, label=""):
    vid = video_file(d)
    meta = read(os.path.join(d, "meta.json"), {}) or {}
    out = fdir(d)
    os.makedirs(out, exist_ok=True)
    T = int(media.duration(vid))
    if T < 60:
        raise RuntimeError(f"Video zu kurz/kaputt ({T} s)")
    t0 = time.time()
    title = (meta.get("title") or os.path.basename(d))[:60]
    log(f"Merkmale {label} VOD {os.path.basename(d)} „{title}“ ({T // 3600}h{T % 3600 // 60:02d})")

    def stage(name):
        def say(frac):
            live("gpu", phase="features", title=title, percent=round(100 * frac, 1), detail=f"{label} {name}")
        say(0)
        return say

    audio = media.load_audio(vid)
    if not os.path.exists(os.path.join(d, "audio.opus")):
        media.save_opus(vid, os.path.join(d, "audio.opus"))
    p_audio = os.path.join(out, "audio.npy")
    if not os.path.exists(p_audio):
        emb, prob = run_audio(audio, T, tick, stage("Ton (Lachen, Jubel, Lautstärke)"))
        _save(p_audio, np.concatenate([emb.astype(np.float32), prob.astype(np.float32), loudness(audio, T)], 1).astype(np.float16))
        log(f"  ✔ Ton ({time.time() - t0:.0f} s)")
    p_tr = os.path.join(d, "transcript.json")
    if not os.path.exists(p_tr):
        words = transcribe(audio, tick, stage("Transkript (Whisper)"))
        write(p_tr, {"model": ASR_ID, "timestamps": "satz", "words": words, "created": now()})
        log(f"  ✔ Transkript: {len(words)} Wörter ({time.time() - t0:.0f} s)")
    del audio
    gc.collect()
    p_text = os.path.join(out, "text.npy")
    if not os.path.exists(p_text):
        words = (read(p_tr, {}) or {}).get("words", [])
        emb, misc, has_t = run_text(words, T, tick, stage("Sprache"))
        _save(p_text, np.concatenate([emb.astype(np.float32), misc], 1).astype(np.float16))
        _save(os.path.join(out, "has_text.npy"), has_t)
        log(f"  ✔ Sprache ({time.time() - t0:.0f} s)")
    p_vis = os.path.join(out, "vision.npy")
    if not os.path.exists(p_vis):
        vis, has_v = run_vision(vid, T, tick, stage("Bild"))
        _save(p_vis, vis.astype(np.float16))
        _save(os.path.join(out, "has_vision.npy"), has_v)
        log(f"  ✔ Bild ({time.time() - t0:.0f} s)")
    a = np.load(p_audio, mmap_mode="r")
    mask = np.stack([np.asarray(a[:, -4]) > 0.05,                          # Ton nicht stumm (> -57 dB)
                     np.load(os.path.join(out, "has_text.npy")),
                     np.load(os.path.join(out, "has_vision.npy"))], 1).astype(np.uint8)
    _save(os.path.join(out, "mask.npy"), mask)
    dims = {k: int(np.load(os.path.join(out, f"{k}.npy"), mmap_mode="r").shape[1]) for k in ("audio", "text", "vision")}
    write(os.path.join(out, "meta.json"), {"version": VERSION, "T": T, "dims": dims, "audio_classes": AUDIO_CLASSES,
                                           "models": {"asr": ASR_ID, "audio": AST_ID, "text": TXT_ID, "vision": IMG_ID}})
    write(os.path.join(out, "done.json"), {"finished": now(), "seconds": round(time.time() - t0)})
    log(f"  ✔ Merkmale fertig in {(time.time() - t0) / 60:.1f} min")
