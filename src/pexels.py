"""Pexels'ten ücretsiz dikey video klip bulur ve indirir (PEXELS_KEY gerekli)."""
import json, os, random, urllib.parse, urllib.request

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build", "clips")

def _get(url, key):
    req = urllib.request.Request(url, headers={"Authorization": key, "User-Agent": "siradakineolsun/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())

def find_clip(query, min_dur=4, seed=0, used=None):
    """query -> yerel mp4 yolu ya da None"""
    key = os.environ.get("PEXELS_KEY", "").strip()
    if not key:
        return None
    used = used if used is not None else set()
    os.makedirs(CACHE, exist_ok=True)
    for orient in ("portrait", None):
        q = {"query": query, "per_page": 15, "size": "medium"}
        if orient: q["orientation"] = orient
        try:
            res = _get("https://api.pexels.com/videos/search?" + urllib.parse.urlencode(q), key)
        except Exception as e:
            print("  pexels hata:", e); return None
        vids = [v for v in res.get("videos", []) if v.get("duration", 0) >= min_dur and v["id"] not in used]
        if not vids:
            continue
        random.Random(seed).shuffle(vids)
        vids.sort(key=lambda v: 0 if v["height"] >= v["width"] else 1)  # dikey olanlar önce
        v = vids[0]; used.add(v["id"])
        files = [f for f in v["video_files"] if f.get("file_type") == "video/mp4" and f.get("width")]
        files.sort(key=lambda f: abs(min(f["width"], f["height"]) - 1080))
        if not files: continue
        path = os.path.join(CACHE, f"{v['id']}.mp4")
        if not os.path.exists(path):
            req = urllib.request.Request(files[0]["link"], headers={"User-Agent": "siradakineolsun/1.0"})
            with urllib.request.urlopen(req, timeout=180) as r, open(path, "wb") as f:
                f.write(r.read())
        print(f"  klip: '{query}' -> pexels {v['id']} ({v.get('user', {}).get('name', '')})")
        return path
    return None
