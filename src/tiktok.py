"""TikTok: videoyu hesabın gelen kutusuna (taslak) yükler. Content Posting API - Upload.

Gerekli GitHub Secrets: TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET
Token'lar depoda şifreli tutulur: secrets/tiktok.enc (anahtar: client secret)

Komutlar:
  python src/tiktok.py auth-url               # giriş linkini yazdır
  python src/tiktok.py exchange KOD           # giriş kodunu token'a çevir ve şifreli kaydet
  python src/tiktok.py check                  # bağlantıyı test et
  python src/tiktok.py upload video.mp4       # videoyu TikTok gelen kutusuna gönder
"""
import json, os, subprocess, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENC = os.path.join(ROOT, "secrets", "tiktok.enc")
REDIRECT = os.environ.get("TIKTOK_REDIRECT", "https://ahmet354548.github.io/siradakineolsun-otomasyon/tiktok-callback.html")
KEY = os.environ.get("TIKTOK_CLIENT_KEY", "").strip()
SECRET = os.environ.get("TIKTOK_CLIENT_SECRET", "").strip()
API = "https://open.tiktokapis.com/v2"

def http(method, url, data=None, headers=None, form=False):
    headers = dict(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode(); headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode(); headers["Content-Type"] = "application/json; charset=UTF-8"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"TikTok API hatası ({e.code}): {e.read().decode(errors='replace')}")

def _crypt(args, inp):
    return subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-a", "-A", "-pass", "env:TIKTOK_CLIENT_SECRET"] + args,
                          input=inp, capture_output=True, check=True).stdout

def save_tokens(tok):
    os.makedirs(os.path.dirname(ENC), exist_ok=True)
    tok["saved_at"] = int(time.time())
    open(ENC, "wb").write(_crypt([], json.dumps(tok).encode()))

def load_tokens():
    if not os.path.exists(ENC): raise SystemExit("TikTok henüz bağlanmamış (secrets/tiktok.enc yok)")
    return json.loads(_crypt(["-d"], open(ENC, "rb").read()))

def token_request(params):
    r = http("POST", f"{API}/oauth/token/", dict(client_key=KEY, client_secret=SECRET, **params), form=True)
    if "access_token" not in r: raise SystemExit(f"Token alınamadı: {r}")
    return r

def fresh_access():
    tok = load_tokens()
    if time.time() < tok.get("saved_at", 0) + tok.get("expires_in", 0) - 600:
        return tok["access_token"]
    r = token_request({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
    save_tokens(r)  # yeni refresh_token gelebilir; şifreli dosya güncellenir
    return r["access_token"]

def auth_url():
    q = urllib.parse.urlencode({"client_key": KEY, "scope": "user.info.basic,video.upload",
                                "response_type": "code", "redirect_uri": REDIRECT, "state": "siradaki"})
    return "https://www.tiktok.com/v2/auth/authorize/?" + q

def check():
    at = fresh_access()
    r = http("GET", f"{API}/user/info/?fields=open_id,display_name,username", headers={"Authorization": f"Bearer {at}"})
    print(json.dumps(r.get("data", r), ensure_ascii=False))

def upload(path):
    at = fresh_access()
    size = os.path.getsize(path)
    init = http("POST", f"{API}/post/publish/inbox/video/init/",
                {"source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size, "total_chunk_count": 1}},
                headers={"Authorization": f"Bearer {at}"})
    if init.get("error", {}).get("code") not in (None, "ok"): raise SystemExit(f"TikTok başlatma hatası: {init}")
    up_url, pid = init["data"]["upload_url"], init["data"]["publish_id"]
    req = urllib.request.Request(up_url, data=open(path, "rb").read(), method="PUT", headers={
        "Content-Type": "video/mp4", "Content-Length": str(size), "Content-Range": f"bytes 0-{size - 1}/{size}"})
    with urllib.request.urlopen(req, timeout=600) as r: print("Yüklendi, HTTP", r.status)
    for _ in range(30):
        st = http("POST", f"{API}/post/publish/status/fetch/", {"publish_id": pid}, headers={"Authorization": f"Bearer {at}"})
        s = st.get("data", {}).get("status"); print("  durum:", s)
        if s in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"): print("TikTok gelen kutusuna gönderildi ✓"); return
        if s == "FAILED": raise SystemExit(f"TikTok yükleme başarısız: {st}")
        time.sleep(10)

if __name__ == "__main__":
    if not KEY or not SECRET: raise SystemExit("TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET tanımlı değil")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "auth-url": print(auth_url())
    elif cmd == "exchange":
        r = token_request({"grant_type": "authorization_code", "code": sys.argv[2].strip(), "redirect_uri": REDIRECT})
        save_tokens(r); print("TikTok bağlandı ✓ open_id:", r.get("open_id"))
    elif cmd == "check": check()
    elif cmd == "upload": upload(sys.argv[2])
    else: print(__doc__)
