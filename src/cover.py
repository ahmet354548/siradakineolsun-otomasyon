"""Kapak görseli: yapay zekâ ile üretilmiş çizimin (cover_url) üstüne başlığı basar.
cover_url yoksa / indirilemezse videodan bir kare alıp aynı tasarımı uygular."""
import os, subprocess, urllib.request, io
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1080, 1920
F_BLACK = os.path.join(ROOT, "assets", "fonts", "InterDisplay-Black.otf")
YELLOW = (255, 214, 0)
WHITE = (255, 255, 255)


def _download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return Image.open(io.BytesIO(r.read())).convert("RGB")


def _frame(video, t=1.5):
    out = "/tmp/_kapak_kare.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", video, "-frames:v", "1", out], check=True)
    return Image.open(out).convert("RGB")


def _fit(img):
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x, y = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((x, y, x + W, y + H))


def _lines(data):
    lines = data.get("hook_lines") or data.get("title") or [""]
    if isinstance(lines, str): lines = [lines]
    if not data.get("hook_lines") and len(lines) > 1:  # sıralama şablonu: son satır sarı
        lines = list(lines[:-1]) + ["*" + lines[-1].lstrip("*")]
    return [(l[1:], True) if l.startswith("*") else (l, False) for l in lines if l.strip()]


def render(data, out_path, video=None):
    img = None
    if data.get("cover_url"):
        try:
            img = _download(data["cover_url"]); print("Kapak çizimi indirildi")
        except Exception as e:
            print("::warning::Kapak çizimi indirilemedi:", e)
    if img is None:
        if not video: return None
        img = _frame(video)
    img = _fit(img)

    # üstte okunabilirlik için yumuşak karartma
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    for y in range(950):
        sd.line([(0, y), (W, y)], fill=int(150 * (1 - y / 950) ** 1.6))
    img = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), img, shade)

    lines = _lines(data)
    d = ImageDraw.Draw(img)
    size = 150
    while size > 70:
        f = ImageFont.truetype(F_BLACK, size)
        if all(d.textlength(t.upper(), font=f) <= W - 110 for t, _ in lines): break
        size -= 6
    f = ImageFont.truetype(F_BLACK, size)
    stroke = max(6, size // 12)
    y = 300  # Instagram profil ızgarası (3:4) kesmesin
    for t, hi in lines:
        t = t.upper()
        tw = d.textlength(t, font=f)
        x = (W - tw) / 2
        # gölge
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((x + 8, y + 12), t, font=f, fill=(0, 0, 0, 170), stroke_width=stroke, stroke_fill=(0, 0, 0, 170))
        img.paste(sh.filter(ImageFilter.GaussianBlur(8)), (0, 0), sh.filter(ImageFilter.GaussianBlur(8)))
        d = ImageDraw.Draw(img)
        d.text((x, y), t, font=f, fill=YELLOW if hi else WHITE, stroke_width=stroke, stroke_fill=(0, 0, 0))
        y += int(size * 1.12)
    img.save(out_path, quality=92)
    print("KAPAK:", out_path)
    return out_path


def prepend(video, cover_jpg, seconds=0.1, fps=30):
    """Kapağı videonun ilk karelerine koyar (TikTok/YouTube varsayılan kapağı ilk kareden seçer)."""
    tmp = video[:-4] + ".kapakli.mp4"
    ms = int(seconds * 1000)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video,
                    "-loop", "1", "-framerate", str(fps), "-t", str(seconds), "-i", cover_jpg,
                    "-filter_complex",
                    f"[1:v]scale={W}:{H},setsar=1,fps={fps},format=yuv420p[c];[0:v]setsar=1,format=yuv420p[v];"
                    f"[c][v]concat=n=2:v=1:a=0[ov];[0:a]adelay={ms}:all=1[oa]",
                    "-map", "[ov]", "-map", "[oa]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", tmp], check=True)
    os.replace(tmp, video)
    print("Kapak videonun başına eklendi")


if __name__ == "__main__":
    import sys, json
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    render(data, sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
