import os
import sys
import time

from echo.common import APP, DATA, allowlist, bar, free_gb, read, settings


def summary():
    st = read(os.path.join(DATA, "status.json"), {}) or {}
    from echo import features as F, labels as L
    lc = read(os.path.join(DATA, "live_collect.json"), {}) or {}
    lg = read(os.path.join(DATA, "live_gpu.json"), {}) or {}
    ts = read(os.path.join(DATA, "train_state.json"), {}) or {}
    cur = read(os.path.join(DATA, "models", "current.json"), {}) or {}
    vdir = os.path.join(DATA, "vods")
    vods = sorted(os.listdir(vdir)) if os.path.isdir(vdir) else []
    size = full = chat = clips = feat = lab = 0
    for v in vods:
        feat += F.is_done(os.path.join(vdir, v))
        lab += L.has_labels(os.path.join(vdir, v))
        files = os.listdir(os.path.join(vdir, v))
        has_vid = any(f.startswith("video.") and not f.endswith((".part", ".ytdl")) for f in files)
        chat += "chat_meta.json" in files
        full += has_vid and "chat_meta.json" in files
        c = read(os.path.join(vdir, v, "clips.json"), {}) or {}
        clips += len(c.get("clips", []))
        for f in files:
            try:
                size += os.path.getsize(os.path.join(vdir, v, f))
            except OSError:
                pass
    a = allowlist()
    ver = open(os.path.join(APP, "VERSION")).read().strip()[:7] if os.path.exists(os.path.join(APP, "VERSION")) else "?"
    out = [f"\033[1;35mECHO-Netz\033[0m {ver} · {time.strftime('%H:%M:%S')}",
           f"Erlaubt:  {', '.join(a['streamers']) or '–'}   TikTok: {', '.join(a['tiktok_accounts']) or '–'}",
           f"Daten:    {len(vods)} VODs · {full} komplett · {chat} mit Chat · {clips} Zuschauer-Clips · {size / 1e9:.1f} GB · {free_gb():.0f} GB frei",
           f"Netz:     {feat} Streams mit Merkmalen · {lab} mit Labels · Training ab {settings()['min_streams_train']}",
           f"Modell:   " + (f"{cur['run']} – findet {cur['recall_model']:.0%} der Clip-Momente (Heuristik {cur['recall_base']:.0%})" if cur else
                          f"noch keins (Training: {ts.get('status', 'wartet auf Daten')}" + (f", Schritt {ts.get('step')}/{ts.get('steps')}" if ts.get('steps') else "") + ")"),
           ""]
    names = {"chat": "Chat-Replay", "video": "Video-Download", "clips": "Zuschauer-Clips", "liste": "VOD-Liste", "tiktok": "TikTok",
             "features": "Merkmale (GPU)", "train": "Training (GPU)", "eval": "Bewertung", "pause": "Pause"}
    for who, lv in (("Sammler", lc), ("GPU", lg)):
        if lv.get("phase") and lv.get("phase") != "idle":
            out.append(f"\033[1m{who}:\033[0m  {names.get(lv['phase'], lv['phase'])} – {str(lv.get('title', ''))[:60]}")
            if lv.get("percent") is not None:
                out.append(f"          {bar(lv['percent'] / 100)}")
            if lv.get("detail"):
                out.append(f"          {lv['detail']}")
        else:
            out.append(f"\033[1m{who}:\033[0m  wartet" + (f" (letzter Lauf: {st.get('finished') or st.get('last_run') or 'noch keiner'})" if who == "Sammler" else ""))
    if st.get("errors"):
        out.append("")
        out.append(f"Fehler im letzten Lauf ({len(st['errors'])}):")
        out += [f"  - {e}" for e in st["errors"][:5]]
    return "\n".join(out)


def run():
    if "--watch" in sys.argv:
        try:
            while True:
                sys.stdout.write("\033[2J\033[H" + summary() + "\n\n(Strg+C beendet die Anzeige · Log: run.sh live)\n")
                sys.stdout.flush()
                time.sleep(2)
        except KeyboardInterrupt:
            print()
        return
    print(summary())
