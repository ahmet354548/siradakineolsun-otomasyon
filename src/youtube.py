"""YouTube: videoyu Shorts olarak kanala yükler (YouTube Data API v3).

Gerekli GitHub Secrets: YT_CLIENT_ID, YT_CLIENT_SECRET
Yenileme anahtarı depoda şifreli tutulur: secrets/youtube.enc (anahtar: client secret)

Komutlar:
  python src/youtube.py auth-url                    # Google giriş linkini yazdır
  python src/youtube.py exchange KOD                # giriş kodunu token'a çevir ve şifreli kaydet
  python src/youtube.py check                       # bağlantıyı test et (kanal adını yazar)
  python src/youtube.py upload video.mp4 metin.txt  # videoyu YouTube'a yükle
  python src/youtube.py backlog [--dry]             # sıradaki eski videoyu yükle
"""
import json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENC = os.path.join(ROOT, "secrets", "youtube.enc")
REDIRECT = os.environ.get("YT_REDIRECT", "https://ahmet354548.github.io/siradakineolsun-otomasyon/youtube-callback.html")
CID = os.environ.get("YT_CLIENT_ID", "").strip()
SECRET = os.environ.get("YT_CLIENT_SECRET", "").strip()
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
RAW = "https://raw.githubusercontent.com/ahmet354548/siradakineolsun-otomasyon/videolar/videos"
PRIVACY = os.environ.get("YT_PRIVACY", "public")  # public / unlisted / private


def http(method, url, data=None, headers=None, form=False, raw=False):
    headers = dict(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode(); headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode(); headers["Content-Type"] = "application/json; charset=UTF-8"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r if raw else json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"YouTube API hatası ({e.code}): {e.read().decode(errors='replace')}")


def _crypt(args, inp):
    return subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-a", "-A", "-pass", "env:YT_CLIENT_SECRET"] + args,
                          input=inp, capture_output=True, check=True).stdout


def save_tokens(tok):
    os.makedirs(os.path.dirname(ENC), exist_ok=True)
    tok["saved_at"] = int(time.time())
    open(ENC, "wb").write(_crypt([], json.dumps(tok).encode()))


def load_tokens():
    if not os.path.exists(ENC): raise SystemExit("YouTube henüz bağlanmamış (secrets/youtube.enc yok)")
    return json.loads(_crypt(["-d"], open(ENC, "rb").read()))


def fresh_access():
    tok = load_tokens()
    r = http("POST", TOKEN_URL, {"client_id": CID, "client_secret": SECRET, "grant_type": "refresh_token",
                                 "refresh_token": tok["refresh_token"]}, form=True)
    if "access_token" not in r: raise SystemExit(f"Token yenilenemedi: {r}")
    return r["access_token"]


def auth_url():
    q = urllib.parse.urlencode({"client_id": CID, "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPES,
                                "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"})
    return "https://accounts.google.com/o/oauth2/v2/auth?" + q


def exchange(code):
    r = http("POST", TOKEN_URL, {"code": code, "client_id": CID, "client_secret": SECRET,
                                 "redirect_uri": REDIRECT, "grant_type": "authorization_code"}, form=True)
    if "refresh_token" not in r: raise SystemExit(f"Yenileme anahtarı gelmedi: {r}")
    save_tokens({"refresh_token": r["refresh_token"]})


def check():
    at = fresh_access()
    r = http("GET", f"{API}/channels?part=snippet&mine=true", headers={"Authorization": f"Bearer {at}"})
    for ch in r.get("items", []):
        print("Kanal:", ch["snippet"]["title"], ch["snippet"].get("customUrl", ""), ch["id"])
    if not r.get("items"): print("Bu hesapta kanal bulunamadı:", r)


def metadata(video, caption_file):
    caption = open(caption_file, encoding="utf-8").read().strip() if caption_file and os.path.exists(caption_file) else ""
    vid = os.path.splitext(os.path.basename(video))[0]
    topic = {}
    tp = os.path.join(ROOT, "content", "done", vid + ".json")
    if os.path.exists(tp):
        topic = json.load(open(tp, encoding="utf-8"))
    tags = re.findall(r"#(\w+)", caption)
    body = re.sub(r"\s*#\w+", "", caption).strip()
    first = next((l for l in body.splitlines() if l.strip()), "") or vid.split("-", 1)[-1].replace("-", " ").capitalize()
    title = re.sub(r"[<>]", "", first).strip()
    if len(title) > 90:  # önce tam cümlede kes, olmazsa üç nokta
        cut = [m.end() for m in re.finditer(r"[?!.](?=\s)", title) if 15 <= m.end() <= 90]
        title = title[:cut[-1]] if cut else title[:89].rstrip() + "…"
    title += " #Shorts"
    desc = body
    if topic.get("source"): desc += "\n\n📚 " + topic["source"]
    desc += "\n\n" + " ".join("#" + t for t in (["Shorts"] + tags))
    return {
        "snippet": {"title": title, "description": re.sub(r"[<>]", "", desc)[:4900], "tags": tags[:15],
                    "categoryId": "27", "defaultLanguage": "tr", "defaultAudioLanguage": "tr"},
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
    }


def upload(video, caption_file=None):
    meta = metadata(video, caption_file)
    print("Başlık:", meta["snippet"]["title"])
    at = fresh_access()
    size = os.path.getsize(video)
    init = http("POST", f"{UPLOAD}?uploadType=resumable&part=snippet,status", meta, raw=True, headers={
        "Authorization": f"Bearer {at}", "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    loc = init.headers["Location"]
    req = urllib.request.Request(loc, data=open(video, "rb").read(), method="PUT",
                                 headers={"Authorization": f"Bearer {at}", "Content-Type": "video/mp4", "Content-Length": str(size)})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                res = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")
            if e.code >= 500 and attempt < 2: print("  tekrar deneniyor:", e.code); time.sleep(10); continue
            raise SystemExit(f"YouTube yükleme hatası ({e.code}): {msg}")
    st = res.get("status", {})
    if not res.get("id"): raise SystemExit(f"YouTube video kimliği dönmedi: {res}")
    print(f"YouTube'a yüklendi ✓ https://youtube.com/shorts/{res['id']}  (durum: {st.get('privacyStatus')})")
    if PRIVACY == "public" and st.get("privacyStatus") != "public":
        print("::warning::Video herkese açık kaydedilmedi. YouTube Studio'da videonun görünürlüğünü ve kanal ayarlarını kontrol et.")
    set_thumbnail(res["id"], video[:-4] + ".jpg", at)
    return res["id"]


def set_thumbnail(vid, jpg, at):
    """Özel kapak yükler. Kanalın telefonla doğrulanmış olması gerekir; olmazsa sadece uyarı verir."""
    if not os.path.exists(jpg): return
    data = open(jpg, "rb").read()
    req = urllib.request.Request(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}", data=data,
                                 method="POST", headers={"Authorization": f"Bearer {at}", "Content-Type": "image/jpeg",
                                                         "Content-Length": str(len(data))})
    try:
        with urllib.request.urlopen(req, timeout=120) as r: r.read()
        print("YouTube kapağı ayarlandı ✓")
    except urllib.error.HTTPError as e:
        print(f"::warning::YouTube kapağı ayarlanamadı ({e.code}): {e.read().decode(errors='replace')[:300]}")


def channel_titles(show=False):
    """Kanaldaki tüm yüklemelerin başlıkları (aynı videoyu iki kez yüklememek için)."""
    h = {"Authorization": f"Bearer {fresh_access()}"}
    ch = http("GET", f"{API}/channels?part=contentDetails&mine=true", headers=h)
    if not ch.get("items"): raise SystemExit("Kanal bulunamadı, yükleme yapılmadı")
    pl = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    titles, page = set(), ""
    while True:
        r = http("GET", f"{API}/playlistItems?part=snippet,status&maxResults=50&playlistId={pl}&pageToken={page}", headers=h)
        titles |= {i["snippet"]["title"].strip() for i in r.get("items", [])}
        if show:  # kayıtlar herkese açık: gizli videoların başlığını yazma
            for i in r.get("items", []):
                pub = i.get("status", {}).get("privacyStatus") == "public"
                print("  -", i["snippet"]["publishedAt"][:16], i["snippet"]["title"] if pub else "(herkese açık değil)")
        page = r.get("nextPageToken", "")
        if not page: return titles


def backlog(dry=False):
    """content/youtube_eski.json listesinden sıradaki TEK eski videoyu yükler."""
    path = os.path.join(ROOT, "content", "youtube_eski.json")
    st = json.load(open(path, encoding="utf-8"))
    def save():
        with open(path, "w", encoding="utf-8") as f: json.dump(st, f, ensure_ascii=False, indent=1)
    titles = channel_titles(show=dry)
    print("Kanaldaki video sayısı:", len(titles))
    with tempfile.TemporaryDirectory() as tmp:
        while st["bekleyen"]:
            vid = st["bekleyen"][0]
            files = []
            for ext in ("txt", "mp4"):
                dst = os.path.join(tmp, f"{vid}.{ext}")
                if ext == "mp4":
                    title = metadata(dst, files[0])["snippet"]["title"]
                    if title in titles:
                        print("Zaten kanalda, atlanıyor:", title); break
                urllib.request.urlretrieve(f"{RAW}/{vid}.{ext}", dst); files.append(dst)
            else:
                if dry: print("DENEME, yüklenmedi:", vid, "|", title, "|", os.path.getsize(files[1]), "bayt"); return
                yid = upload(files[1], files[0])
                st["bekleyen"].pop(0); st["yuklenen"][vid] = yid; save()
                print("Kalan eski video:", len(st["bekleyen"])); return
            st["bekleyen"].pop(0); st["yuklenen"][vid] = "zaten-kanalda"
            if not dry: save()
    print("Eski videoların hepsi tamamlandı.")


if __name__ == "__main__":
    if not CID or not SECRET: raise SystemExit("YT_CLIENT_ID / YT_CLIENT_SECRET tanımlı değil")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "auth-url": print(auth_url())
    elif cmd == "exchange": exchange(urllib.parse.unquote(sys.argv[2].strip())); print("YouTube bağlandı ✓")
    elif cmd == "check": check()
    elif cmd == "upload": upload(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    elif cmd == "backlog": backlog("--dry" in sys.argv)
    else: print(__doc__)
