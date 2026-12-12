import os

from echo.common import APP, DATA, allowlist, free_gb, read


def run():
    st = read(os.path.join(DATA, "status.json"), {}) or {}
    vdir = os.path.join(DATA, "vods")
    vods = sorted(os.listdir(vdir)) if os.path.isdir(vdir) else []
    size = 0
    full = 0
    for v in vods:
        files = os.listdir(os.path.join(vdir, v))
        full += any(f.startswith("video.") for f in files) and "chat.jsonl.gz" in files
        for f in files:
            size += os.path.getsize(os.path.join(vdir, v, f))
    a = allowlist()
    ver = (open(os.path.join(APP, "VERSION")).read().strip()[:7] if os.path.exists(os.path.join(APP, "VERSION")) else "?")
    print(f"ECHO-Netz {ver} · Daten in {DATA}")
    print(f"  Erlaubt: {', '.join(a['streamers']) or '–'} | TikTok: {', '.join(a['tiktok_accounts']) or '–'}")
    print(f"  VODs: {len(vods)} ({full} komplett mit Video + Chat), {size / 1e9:.1f} GB, {free_gb():.0f} GB frei")
    print(f"  Letzter Lauf: {st.get('last_run', 'noch keiner')}  Fehler: {len(st.get('errors', []))}")
    for e in st.get("errors", [])[:5]:
        print(f"    - {e}")
