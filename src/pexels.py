"""Pexels'ten ücretsiz dikey video klip bulur ve indirir (PEXELS_KEY gerekli)."""
import json, os, random, urllib.parse, urllib.request

PIXABAY_USERS = []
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


# ------------------------------------------------------------------ Pixabay (PIXABAY_KEY)
def find_pixabay(query, min_dur=3, seed=0, used=None):
    key = os.environ.get("PIXABAY_KEY", "").strip()
    if not key:
        return None
    used = used if used is not None else set()
    os.makedirs(CACHE, exist_ok=True)
    q = {"key": key, "q": query, "per_page": 20, "safesearch": "true"}
    try:
        req = urllib.request.Request("https://pixabay.com/api/videos/?" + urllib.parse.urlencode(q), headers={"User-Agent": "siradakineolsun/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.loads(r.read())
    except Exception as e:
        print("  pixabay hata:", e); return None
    hits = [h for h in res.get("hits", []) if h.get("duration", 0) >= min_dur and ("pb" + str(h["id"])) not in used]
    if not hits:
        return None
    random.Random(seed).shuffle(hits)
    hits.sort(key=lambda h: -h.get("likes", 0))
    h = hits[min(len(hits) - 1, seed % 3)]
    used.add("pb" + str(h["id"]))
    vids = h.get("videos", {})
    best = vids.get("large") if vids.get("large", {}).get("url") else vids.get("medium")
    if not best or not best.get("url"):
        return None
    path = os.path.join(CACHE, f"pb{h['id']}.mp4")
    if not os.path.exists(path):
        req = urllib.request.Request(best["url"], headers={"User-Agent": "siradakineolsun/1.0"})
        with urllib.request.urlopen(req, timeout=180) as r, open(path, "wb") as f:
            f.write(r.read())
    print(f"  klip: '{query}' -> pixabay {h['id']} ({h.get('user', '')})")
    PIXABAY_USERS.append(h.get("user", ""))
    return path

# ------------------------------------------------------------------ Wikimedia Commons (anahtarsız, fotoğraf)
CREDITS = []

def find_commons(query, seed=0, used=None):
    used = used if used is not None else set()
    os.makedirs(CACHE, exist_ok=True)
    q = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
         "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo",
         "iiprop": "url|size|extmetadata|mime", "iiurlwidth": 1400, "gsrlimit": 40}
    try:
        req = urllib.request.Request("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(q),
                                     headers={"User-Agent": "siradakineolsun/1.0 (https://ahmet354548.github.io/siradakineolsun-otomasyon/)"})
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.loads(r.read())
    except Exception as e:
        print("  commons hata:", e); return None
    pages = sorted(res.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    stop = {"of", "the", "a", "an", "and", "close", "up", "view", "dark", "old", "big", "small", "with", "in", "on"}
    keys = [w.lower() for w in query.split() if w.lower() not in stop and len(w) > 2]
    syn = {"airplane": ["aircraft", "airliner", "plane", "airplane", "aeroplane", "boeing", "airbus"],
           "car": ["car", "automobile"], "ship": ["ship", "vessel", "boat"]}
    good = []
    for p in pages:
        title = p.get("title", "").lower()
        ii0 = (p.get("imageinfo") or [{}])[0]; md0 = ii0.get("extmetadata", {})
        cats = md0.get("Categories", {}).get("value", "").lower()
        if any(b in cats or b in title for b in ("ai-generated", "ai generated", "fantasy", "science fiction", "illustration", "logo", "diagram", "map")):
            continue
        hit = sum(1 for k in keys if any(x in title or x in cats for x in syn.get(k, [k])))
        if keys and hit < max(1, len(keys) // 2):  # başlık/kategori aranan kelimeleri içermeli
            continue
        ii = (p.get("imageinfo") or [{}])[0]
        if ii.get("mime") not in ("image/jpeg", "image/png") or ii.get("width", 0) < 900: continue
        md = ii.get("extmetadata", {})
        lic = md.get("LicenseShortName", {}).get("value", "")
        if not any(x in lic for x in ("CC", "Public domain", "PD")): continue
        if p["pageid"] in used: continue
        good.append((p, ii, md, lic))
    if not good:
        return None
    good.sort(key=lambda g: -g[1].get("width", 0) * g[1].get("height", 0))
    p, ii, md, lic = good[min(len(good) - 1, seed % 2)]
    used.add(p["pageid"])
    import re
    artist = re.sub("<[^>]+>", "", md.get("Artist", {}).get("value", "")).strip()
    artist = re.sub(r"(Unknown author)+", "Bilinmeyen", artist)[:40] or "Bilinmeyen"
    CREDITS.append(f"{artist} ({lic})")
    url = ii.get("thumburl") or ii["url"]
    ext = ".png" if ii.get("mime") == "image/png" else ".jpg"
    path = os.path.join(CACHE, f"wc{p['pageid']}{ext}")
    if not os.path.exists(path):
        req = urllib.request.Request(url, headers={"User-Agent": "siradakineolsun/1.0 (https://ahmet354548.github.io/siradakineolsun-otomasyon/)"})
        with urllib.request.urlopen(req, timeout=120) as r, open(path, "wb") as f:
            f.write(r.read())
    print(f"  görsel: '{query}' -> commons {p['title'][:60]} [{lic}]")
    return path

def find_media(query, seed=0, used=None):
    """Sırayla: Pexels -> Pixabay -> Wikimedia Commons (fotoğraf)."""
    for fn in (find_clip, find_pixabay):
        try:
            r = fn(query, 3, seed, used)
        except Exception as e:
            print("  medya hata:", e); r = None
        if r: return r
    try:
        return find_commons(query, seed, used)
    except Exception as e:
        print("  commons hata:", e); return None
