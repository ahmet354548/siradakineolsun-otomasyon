"""Instagram'a Reels paylaşımı (Instagram API with Instagram Login).

Gerekli: IG_TOKEN ortam değişkeni (GitHub Secrets'ta saklanır).
Video, herkese açık bir linkten (depodaki 'videolar' dalı) Instagram'a çekilir.

Kullanım:
  python src/publish_instagram.py --check                 # token'ı ve hesabı kontrol et
  python src/publish_instagram.py --video-url URL --caption-file X.txt
"""
import argparse, json, os, sys, time, urllib.parse, urllib.request

API = "https://graph.instagram.com/v21.0"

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

def me(token):
    return call("GET", "me", {"fields": "user_id,username,account_type", "access_token": token})

def publish(token, video_url, caption):
    info = me(token)
    ig_id = info["user_id"]
    print(f"Hesap: @{info.get('username')} ({info.get('account_type')})")
    c = call("POST", f"{ig_id}/media", {"media_type": "REELS", "video_url": video_url,
                                         "caption": caption, "share_to_feed": "true", "access_token": token})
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
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--video-url"); ap.add_argument("--caption-file")
    a = ap.parse_args()
    token = os.environ.get("IG_TOKEN", "").strip()
    if not token: raise SystemExit("IG_TOKEN tanımlı değil (GitHub > Settings > Secrets > Actions)")
    if a.check:
        print(json.dumps(me(token), ensure_ascii=False)); sys.exit(0)
    if a.refresh:
        r = refresh(token); print("Token yenilendi, kalan süre (sn):", r.get("expires_in")); sys.exit(0)
    caption = open(a.caption_file, encoding="utf-8").read() if a.caption_file else ""
    publish(token, a.video_url, caption)
