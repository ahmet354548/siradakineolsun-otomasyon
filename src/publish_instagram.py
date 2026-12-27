"""Instagram'a Reels paylaşımı (Instagram API with Instagram Login).

Gerekli: IG_TOKEN ortam değişkeni (GitHub Secrets'ta saklanır).
Video, herkese açık bir linkten (depodaki 'videolar' dalı) Instagram'a çekilir.

Kullanım:
  python src/publish_instagram.py --check                 # token'ı ve hesabı kontrol et
  python src/publish_instagram.py --video-url URL --caption-file X.txt
"""
import argparse, json, os, sys, time, urllib.parse, urllib.request

API_IG = "https://graph.instagram.com/v21.0"
API_FB = "https://graph.facebook.com/v21.0"
API = API_IG  # find_account() doğru olanı seçer

def call(method, path, params):
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise SystemExit(f"Instagram API hatası ({e.code}): {body}")

def _try(method, path, params):
    try:
        return call(method, path, params)
    except SystemExit as e:
        print("  (deneme başarısız)", str(e)[:200]); return None

def find_account(token, want=os.environ.get("IG_USERNAME", "siradakineolsun1")):
    """Token türüne göre doğru API'yi ve Instagram hesap ID'sini bulur.
    1) Instagram girişi token'ı -> graph.instagram.com/me
    2) Facebook/İşletme (sistem kullanıcısı) token'ı -> graph.facebook.com üzerinden IG hesabı"""
    global API
    cfg = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.json"), encoding="utf-8"))
    known = cfg.get("instagram_user_id")
    API = API_IG
    r = _try("GET", "me", {"fields": "user_id,username,account_type", "access_token": token})
    if r and r.get("user_id"):
        return {"id": r["user_id"], "username": r.get("username"), "api": "instagram"}
    API = API_FB
    if known:
        r = _try("GET", known, {"fields": "id,username", "access_token": token})
        if r and r.get("id"):
            return {"id": r["id"], "username": r.get("username"), "api": "facebook"}
    found = []
    r = _try("GET", "me/instagram_accounts", {"fields": "id,username", "access_token": token}) or {}
    found += r.get("data", [])
    r = _try("GET", "me/accounts", {"fields": "instagram_business_account{id,username}", "access_token": token}) or {}
    for pg in r.get("data", []):
        if pg.get("instagram_business_account"): found.append(pg["instagram_business_account"])
    r = _try("GET", "me/assigned_pages", {"fields": "instagram_business_account{id,username}", "access_token": token}) or {}
    for pg in r.get("data", []):
        if pg.get("instagram_business_account"): found.append(pg["instagram_business_account"])
    if not found:
        raise SystemExit("Token ile erişilebilen Instagram hesabı bulunamadı")
    for a in found:
        if a.get("username", "").lower() == want.lower():
            return {"id": a["id"], "username": a.get("username"), "api": "facebook"}
    a = found[0]
    return {"id": a["id"], "username": a.get("username"), "api": "facebook"}

def me(token):
    return find_account(token)

def publish(token, video_url, caption, cover_url=None):
    info = find_account(token)
    ig_id = info["id"]
    print(f"Hesap: @{info.get('username')} (API: {info['api']})")
    c = call("POST", f"{ig_id}/media", {"media_type": "REELS", "video_url": video_url,
                                         "caption": caption, "share_to_feed": "true", "access_token": token,
                                         **({"cover_url": cover_url} if cover_url else {})})
    cid = c["id"]; print("Konteyner:", cid)
    for _ in range(60):  # en fazla ~10 dk bekle
        st = call("GET", cid, {"fields": "status_code,status", "access_token": token})
        code = st.get("status_code")
        print("  durum:", code)
        if code == "FINISHED": break
        if code in ("ERROR", "EXPIRED"): raise SystemExit(f"Instagram videoyu işleyemedi: {st}")
        time.sleep(10)
    else:
        raise SystemExit("Instagram işlemesi zaman aşımına uğradı")
    p = call("POST", f"{ig_id}/media_publish", {"creation_id": cid, "access_token": token})
    print("PAYLAŞILDI, medya id:", p.get("id"))
    return p.get("id")

def refresh(token):
    """60 günlük token'ın süresini uzatır (en az 24 saatlik token gerekir)."""
    url = "https://graph.instagram.com/refresh_access_token?" + urllib.parse.urlencode(
        {"grant_type": "ig_refresh_token", "access_token": token})
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--video-url"); ap.add_argument("--caption-file"); ap.add_argument("--cover-url")
    a = ap.parse_args()
    token = os.environ.get("IG_TOKEN", "").strip()
    if not token: raise SystemExit("IG_TOKEN tanımlı değil (GitHub > Settings > Secrets > Actions)")
    if a.check:
        print(json.dumps(me(token), ensure_ascii=False)); sys.exit(0)
    if a.list:
        info = find_account(token)
        acc = call("GET", info["id"], {"fields": "username,followers_count,follows_count,media_count", "access_token": token})
        print("HESAP:", json.dumps(acc, ensure_ascii=False))
        ms = call("GET", f"{info['id']}/media", {"fields": "id,timestamp,media_type,media_product_type,like_count,comments_count,permalink,is_shared_to_feed", "limit": 20, "access_token": token})
        for m in ms.get("data", []):
            print("MEDYA:", json.dumps(m, ensure_ascii=False))
            for metric in ("views", "plays", "reach"):
                r = _try("GET", f"{m['id']}/insights", {"metric": metric, "access_token": token})
                if r and r.get("data"):
                    print("   ", metric, "=", r["data"][0].get("values", [{}])[0].get("value", r["data"][0].get("total_value")))
                    break
        sys.exit(0)
    if a.refresh:
        r = refresh(token); print("Token yenilendi, kalan süre (sn):", r.get("expires_in")); sys.exit(0)
    caption = open(a.caption_file, encoding="utf-8").read() if a.caption_file else ""
    publish(token, a.video_url, caption, a.cover_url)
