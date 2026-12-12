"""Twitch-GraphQL ohne Login (öffentliche Web-Client-ID, wie yt-dlp)."""
import datetime as dt
import json
import time
import urllib.request

GQL = "https://gql.twitch.tv/gql"
CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"


def gql(query, variables=None, retries=4):
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(GQL, data=body, headers={"Client-ID": CLIENT_ID, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Twitch nicht erreichbar: {last}")


def ts(iso):
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def channel_vods(login, n=10):
    r = gql('query($l:String!,$n:Int){user(login:$l){login displayName videos(first:$n,type:ARCHIVE){edges{node{id title createdAt lengthSeconds viewCount game{name}}}}}}',
            {"l": login, "n": max(1, min(int(n), 100))})
    u = (r.get("data") or {}).get("user")
    if not u:
        return []
    out = []
    for e in (u.get("videos") or {}).get("edges") or []:
        v = e["node"]
        out.append({"id": v["id"], "title": v["title"], "created": ts(v["createdAt"]), "length": v["lengthSeconds"],
                    "views": v.get("viewCount"), "game": (v.get("game") or {}).get("name"), "login": u["login"],
                    "channel": u["displayName"]})
    return out


def _clip(c):
    return {"t": float(c["videoOffsetSeconds"]), "duration": float(c.get("durationSeconds") or 30),
            "views": int(c.get("viewCount") or 0), "title": c.get("title") or "", "slug": c["slug"],
            "created": c.get("createdAt")}


CLIP_FIELDS = "slug title viewCount durationSeconds videoOffsetSeconds createdAt"


def channel_clips(login):
    """Top-100 des Kanals je Zeitraum (Tag/Woche/Monat/immer) -> {vod_id: [clips]}."""
    out = {}
    for period in ("LAST_DAY", "LAST_WEEK", "LAST_MONTH", "ALL_TIME"):
        try:
            r = gql('query($l:String!,$p:ClipsPeriod){user(login:$l){clips(first:100,criteria:{period:$p,sort:VIEWS_DESC}){edges{node{%s video{id}}}}}}' % CLIP_FIELDS,
                    {"l": login, "p": period})
        except Exception:
            continue
        for e in ((((r.get("data") or {}).get("user") or {}).get("clips") or {}).get("edges")) or []:
            c = e["node"]
            if c.get("video") and c.get("videoOffsetSeconds") is not None:
                out.setdefault(c["video"]["id"], {})[c["slug"]] = _clip(c)
    return {k: list(v.values()) for k, v in out.items()}


def vod_clips(vod_id, extra=()):
    """Clips direkt am VOD (erste 100, weiter blättern sperrt Twitch) + Kanal-Top-Clips dieses VODs."""
    seen = {c["slug"]: c for c in extra}
    try:
        r = gql('query($id:ID!){video(id:$id){clips(first:100){edges{node{%s}}}}}' % CLIP_FIELDS, {"id": vod_id})
        for e in ((((r.get("data") or {}).get("video") or {}).get("clips") or {}).get("edges")) or []:
            c = e["node"]
            if c.get("videoOffsetSeconds") is not None:
                seen[c["slug"]] = _clip(c)
    except Exception:
        pass
    return sorted(seen.values(), key=lambda c: c["t"])


def chat_page(vod_id, offset):
    """Chat ab einer Sekunde (ca. 50-60 Nachrichten). Nutzer nur als ID (wird beim Speichern gehasht)."""
    r = gql('query($id:ID!,$o:Int){video(id:$id){comments(contentOffsetSeconds:$o){edges{node{id contentOffsetSeconds commenter{id} message{fragments{text emote{emoteID}} userBadges{setID}}}}}}}',
            {"id": vod_id, "o": int(offset)}, retries=3)
    edges = (((r.get("data") or {}).get("video") or {}).get("comments") or {}).get("edges") or []
    out = []
    for e in edges:
        n = e["node"]
        msg = n.get("message") or {}
        frags = msg.get("fragments") or []
        out.append({"id": n["id"], "t": float(n["contentOffsetSeconds"]), "uid": (n.get("commenter") or {}).get("id"),
                    "text": "".join(f.get("text", "") for f in frags),
                    "emotes": [f["text"] for f in frags if f.get("emote")],
                    "badges": sorted({b["setID"] for b in msg.get("userBadges") or [] if b.get("setID")})})
    return out
