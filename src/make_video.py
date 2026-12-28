"""Sıradaki Ne Olsun — otomatik video üretici.

Kullanım:
  python src/make_video.py                 # kuyruktaki sıradaki konuyu üret
  python src/make_video.py --file X.json   # belirli bir konuyu üret
  python src/make_video.py --dry           # internetsiz test (sessiz ses)

Çıktı: output/<id>.mp4 ve output/<id>.txt (paylaşım açıklaması)
"""
import argparse, glob, json, os, random, shutil, subprocess, sys, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from tts import synthesize

CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
W, H, FPS = 1080, 1920, CFG.get("fps", 30)
FD = os.path.join(ROOT, "assets", "fonts")
F_BLACK, F_BOLD, F_MED = (os.path.join(FD, f) for f in ("InterDisplay-Black.otf", "InterDisplay-Bold.otf", "InterDisplay-Medium.otf"))
ACCENT = (255, 196, 61)
INK = (15, 25, 45)
_fc = {}

def font(p, s):
    k = (p, int(s))
    if k not in _fc: _fc[k] = ImageFont.truetype(p, int(s))
    return _fc[k]

def ease(t): t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3
def clamp(t): return max(0.0, min(1.0, t))
def tr_num(n): return f"{int(n):,}".replace(",", ".")

def text_c(d, y, s, f, fill=(255, 255, 255), stroke=0, sf=(0, 0, 0)):
    w = d.textlength(s, font=f)
    d.text(((W - w) / 2, y), s, font=f, fill=fill, stroke_width=stroke, stroke_fill=sf)

# ---------------------------------------------------------------- görseller
def sky(seed):
    y = np.linspace(0, 1, H)[:, None, None]
    a = np.array((6, 12, 34))[None, None]; b = np.array((44, 78, 128))[None, None]
    img = Image.fromarray((a * (1 - y) + b * y).repeat(W, axis=1).astype(np.uint8), "RGB")
    d = ImageDraw.Draw(img); r = random.Random(seed)
    for _ in range(110):
        x, yy, s, c = r.randint(0, W), r.randint(0, int(H * 0.4)), r.choice([1, 1, 2]), r.randint(140, 255)
        d.ellipse([x, yy, x + s, yy + s], fill=(c, c, c))
    return img

def ridge_layer(peak_x, peak_y, ground, seed, spread=0.62, snow=True, base=(60, 80, 115), dark=(30, 40, 65), alpha=255):
    r = random.Random(seed)
    peak_px = max(ground - peak_y, 1)
    pts, n = [], 48
    for i in range(n + 1):
        x = i / n * W
        dist = abs(x - peak_x) / (W * spread)
        y = peak_y + peak_px * min(1, dist ** 1.2) + r.uniform(-16, 16) * (dist > 0.04)
        if abs(x - peak_x) < W / n: y = peak_y
        pts.append((x, min(y, ground + 4)))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon([(0, H)] + pts + [(W, H)], fill=alpha)
    yy = np.arange(H)[:, None].astype(float)
    rt = np.clip((yy - peak_y) / peak_px, 0, 1)[..., None]
    col = np.array(base) * (1 - rt) + np.array(dark) * rt
    if snow:
        st = np.clip((yy - (peak_y + peak_px * 0.2)) / 36, 0, 1)[..., None]
        col = np.array((236, 243, 252)) * (1 - st) + col * st
    col = np.repeat(col, W, axis=1)
    shade = np.where(np.arange(W)[None, :] < peak_x, 0.76, 1.0)[..., None]
    lay = Image.fromarray((col * shade).clip(0, 255).astype(np.uint8), "RGB").convert("RGBA")
    lay.putalpha(mask)
    return lay

# ---------------------------------------------------------------- karaoke altyazı
def build_chunks(words, max_words=7):
    """words: [(kelime, başlangıç, bitiş)] -> cümle cümle, dengeli satır grupları"""
    import math
    sents, cur = [], []
    for w in words:
        cur.append(w)
        if w[0][-1] in ".?!": sents.append(cur); cur = []
    if cur: sents.append(cur)
    chunks = []
    for s in sents:
        n = math.ceil(len(s) / max_words); size = math.ceil(len(s) / n)
        chunks += [s[i:i + size] for i in range(0, len(s), size)]
    return chunks

def draw_caption(img, chunks, t, y_center):
    active = None
    for ch in chunks:
        if ch[0][1] - 0.05 <= t <= ch[-1][2] + 0.25: active = ch
    if not active: return
    d = ImageDraw.Draw(img, "RGBA")
    f = font(F_BOLD, 56)
    lines, cur = [], []
    for w in active:
        test = " ".join(x[0] for x in cur + [w])
        if cur and d.textlength(test, font=f) > W - 160: lines.append(cur); cur = [w]
        else: cur.append(w)
    lines.append(cur)
    lh = 70; y = y_center - len(lines) * lh / 2
    for ln in lines:
        total = d.textlength(" ".join(x[0] for x in ln), font=f)
        x = (W - total) / 2
        for (word, s, e) in ln:
            spoken = t >= s
            fill = (255, 255, 255, 255) if spoken else (255, 255, 255, 120)
            d.text((x, y), word, font=f, fill=fill, stroke_width=4, stroke_fill=(0, 0, 0, 200))
            x += d.textlength(word + " ", font=f)
        y += lh

# ---------------------------------------------------------------- sıralama şablonu
class Ranking:
    GROUND, TOP = 1150, 440

    def __init__(self, data):
        self.d = data
        self.items = data["items"]
        self.ref = data.get("reference") or {"label": "", "value": max(i["value"] for i in self.items)}
        self.visual = data.get("visual", "mountain")
        self.bg = sky(3)
        span = self.GROUND - self.TOP
        back = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if self.visual == "mountain":  # arka sıradağlar
            for k, (px, hh) in enumerate([(160, 0.55), (930, 0.62), (520, 0.45)]):
                lay = ridge_layer(px, self.GROUND - span * hh, self.GROUND, 100 + k, spread=0.5, snow=False,
                                  base=(40, 58, 92), dark=(22, 32, 56), alpha=255)
                back.alpha_composite(lay)
        elif self.visual == "tower":  # silik şehir silueti
            db = ImageDraw.Draw(back); r = random.Random(5); x = 0
            while x < W:
                bw = r.randint(50, 120); bh = r.randint(80, 420)
                db.rectangle([x, self.GROUND - bh, x + bw, self.GROUND], fill=(28, 40, 66, 255)); x += bw + r.randint(4, 20)
        self.back = back
        self.layers = []
        for i, it in enumerate(self.items):
            py = self.GROUND - span * it["value"] / self.ref["value"]
            cx = W // 2 + (random.Random(i).randint(-30, 30) if self.visual == "mountain" else 0)
            lay = ridge_layer(cx, py, self.GROUND, 7 + i) if self.visual == "mountain" else None
            self.layers.append((lay, py, cx))
        self.ground = Image.new("RGB", (W, H - self.GROUND), (9, 14, 28))

    def base(self):
        img = self.bg.copy(); img.paste(self.back, (0, 0), self.back); return img

    def header(self, d, idx):
        f = font(F_BOLD, 34)
        s = self.d["header"]
        # harf aralıklı başlık
        spacing = 6; total = sum(d.textlength(c, font=f) + spacing for c in s) - spacing
        x = (W - total) / 2
        for c in s:
            d.text((x, 92), c, font=f, fill=(255, 255, 255)); x += d.textlength(c, font=f) + spacing
        n = len(self.items); bw, gap = 64, 10
        x0 = (W - (n * bw + (n - 1) * gap)) / 2
        fn = font(F_BOLD, 30)
        for k, it in enumerate(self.items):
            x = x0 + k * (bw + gap); box = [x, 150, x + bw, 200]
            lab = str(it["rank"]); tw = d.textlength(lab, font=fn)
            if k == idx:
                d.rounded_rectangle(box, 8, fill=ACCENT); col = INK
            elif k < idx:
                d.rounded_rectangle(box, 8, outline=ACCENT, width=3); col = ACCENT
            else:
                d.rounded_rectangle(box, 8, outline=(90, 105, 135), width=2); col = (120, 135, 165)
            d.text((x + (bw - tw) / 2, 157), lab, font=fn, fill=col)

    def intro(self, t, dur):
        img = self.base()
        img.paste(self.ground, (0, self.GROUND))
        d = ImageDraw.Draw(img, "RGBA")
        p = ease(t / 0.3); sz = 150 * (0.6 + 0.4 * p)
        y = 420
        for k, line in enumerate(self.d["title"]):
            last = k == len(self.d["title"]) - 1
            f = font(F_BLACK, sz if last else sz * 0.62)
            text_c(d, y, line, f, fill=ACCENT if last else (255, 255, 255), stroke=7)
            y += sz * (1.05 if last else 0.72)
        return img

    def item(self, i, t, dur):
        it = self.items[i]; lay, py, cx = self.layers[i]
        img = self.base(); d = ImageDraw.Draw(img, "RGBA")
        off = int(650 * (1 - ease(t / 0.38)))
        if self.visual == "circle":
            # referans daire (kesikli) ve büyüyen gezegen
            ccx, ccy, R = W // 2, 790, 330
            for a0 in range(0, 360, 12):
                d.arc([ccx - R, ccy - R, ccx + R, ccy + R], a0, a0 + 6, fill=(255, 255, 255, 110), width=3)
            r = max(6, R * it["value"] / self.ref["value"]) * (0.3 + 0.7 * ease(t / 0.38))
            col = tuple(it.get("color", [120, 170, 230]))
            for k in range(int(r), 0, -2):  # basit gölgeli küre
                f = k / r; c = tuple(int(min(255, ch * (0.55 + 0.6 * (1 - f)))) for ch in col)
                d.ellipse([ccx - k - r * 0.12 * (1 - f), ccy - k - r * 0.12 * (1 - f), ccx + k - r * 0.12 * (1 - f), ccy + k - r * 0.12 * (1 - f)], fill=c)
            py, cx = ccy - r, ccx
            lt_pos = (ccx + R * 0.72, ccy - R * 0.72 - 40)
        elif self.visual in ("tower", "bar"):
            x = 50
            while x < W - 50:
                d.line([(x, self.TOP), (min(x + 22, W - 50), self.TOP)], fill=(255, 255, 255, 110), width=3); x += 38
            h = (self.GROUND - py) * ease(t / 0.45)
            bw = 150 if self.visual == "tower" else 320
            x0, x1 = cx - bw / 2, cx + bw / 2
            if self.visual == "tower":
                body_top = self.GROUND - h * 0.9
                d.polygon([(cx - 10, body_top), (cx, self.GROUND - h), (cx + 10, body_top)], fill=(220, 230, 245))
                d.rectangle([x0, body_top, x1, self.GROUND], fill=(70, 100, 150))
                d.rectangle([x0, body_top, cx, self.GROUND], fill=(55, 80, 125))
                yy = body_top + 14
                while yy < self.GROUND - 10:
                    for xx in range(int(x0) + 12, int(x1) - 10, 22):
                        d.rectangle([xx, yy, xx + 10, yy + 8], fill=(255, 220, 140, 170))
                    yy += 22
            else:
                d.rounded_rectangle([x0, self.GROUND - h, x1, self.GROUND + 20], 18, fill=tuple(it.get("color", [90, 140, 220])))
            py = self.GROUND - h; off = 0
            lt_pos = (W - 50, self.TOP + 10)
        else:
            x = 50
            while x < W - 50:
                d.line([(x, self.TOP), (min(x + 22, W - 50), self.TOP)], fill=(255, 255, 255, 110), width=3); x += 38
            img.paste(lay, (0, off), lay)
            lt_pos = (W - 50, self.TOP + 10)
        img.paste(self.ground, (0, self.GROUND))
        d = ImageDraw.Draw(img, "RGBA")
        self.header(d, i)
        lf = font(F_MED, 30); lt = f"{self.ref['label']} · {tr_num(self.ref['value'])} {self.d['unit']}"
        d.text((lt_pos[0] - d.textlength(lt, font=lf), lt_pos[1]), lt, font=lf, fill=(255, 255, 255, 150))
        # zirve işareti + etiket
        if t > 0.3:
            a = clamp((t - 0.3) / 0.25); yy = py + (off if self.visual == "mountain" else 0)
            ring = 40 + 30 * ease(a)
            d.ellipse([cx - ring, yy - ring * 0.32, cx + ring, yy + ring * 0.32], outline=(255, 196, 61, int(220 * a)), width=5)
            top = yy - 105 * ease(a)
            d.line([(cx, yy), (cx, top)], fill=(255, 196, 61, int(255 * a)), width=6)
            d.ellipse([cx - 16, top - 16, cx + 16, top + 16], fill=(235, 238, 245, int(255 * a)))
            nf = font(F_BLACK, 44); tw = d.textlength(it["name"], font=nf)
            bx = [cx - tw / 2 - 22, top - 92, cx + tw / 2 + 22, top - 30]
            d.rounded_rectangle(bx, 26, fill=(255, 196, 61, int(255 * a)))
            d.text((cx - tw / 2, top - 87), it["name"], font=nf, fill=INK + (int(255 * a),))
        # bilgi kartı
        cy = 1395; ca = ease(t / 0.25)
        card = [50, cy + 40 * (1 - ca), W - 50, cy + 300 + 40 * (1 - ca)]
        d.rounded_rectangle(card, 28, fill=(14, 22, 42, int(225 * ca)), outline=(255, 255, 255, int(40 * ca)), width=2)
        y0 = card[1]
        d.text((90, y0 + 10), str(it["rank"]), font=font(F_BLACK, 170), fill=ACCENT)
        nx = 90 + d.textlength(str(it["rank"]), font=font(F_BLACK, 170)) + 40
        d.text((nx, y0 + 42), it["name"], font=font(F_BLACK, 72 if len(it["name"]) < 12 else 60), fill=(255, 255, 255))
        d.text((nx, y0 + 132), it["place"], font=font(F_MED, 40), fill=(200, 215, 240))
        d.text((90, y0 + 222), self.d.get("metric_label", ""), font=font(F_BOLD, 28), fill=(170, 185, 210))
        val = it["value"] * ease((t - 0.1) / 0.7)
        vs = f"{tr_num(val)} {self.d['unit']}"; vf = font(F_BLACK, 64)
        d.text((W - 90 - d.textlength(vs, font=vf), y0 + 190), vs, font=vf, fill=ACCENT)
        bx0, bx1, by = 90, W - 90, y0 + 268
        d.rounded_rectangle([bx0, by, bx1, by + 10], 5, fill=(60, 72, 98))
        fill_w = (bx1 - bx0) * (val / self.ref["value"])
        if fill_w > 10: d.rounded_rectangle([bx0, by, bx0 + fill_w, by + 10], 5, fill=ACCENT)
        return img

    def outro(self, t, dur):
        o = self.d["outro"]
        img = self.base(); img.paste(self.ground, (0, self.GROUND))
        d = ImageDraw.Draw(img, "RGBA")
        text_c(d, 150, o["top"], font(F_BLACK, 68), stroke=5)
        text_c(d, 240, o["big"], font(F_BLACK, 150), fill=ACCENT, stroke=6)
        a = clamp((t - 0.3) / 0.5)
        text_c(d, 420, o["sub"], font(F_BOLD, 46), fill=(255, 255, 255, int(255 * a)))
        n = len(self.items); gw = (W - 80) / n; span = (self.GROUND - 560)
        for k, it in enumerate(self.items[::-1]):
            g = ease((t - 0.2 - k * 0.07) / 0.6)
            ph = span * it["value"] / self.ref["value"] * g
            x0 = 40 + k * gw; xc = x0 + gw / 2
            col = ACCENT if it["rank"] == 1 else (225, 235, 250)
            if self.visual == "circle":
                rr = min(gw / 2 - 3, 300) * (it["value"] / self.ref["value"]) * g
                rr = max(rr, 3 * g)
                d.ellipse([xc - rr, self.GROUND - 40 - 2 * rr, xc + rr, self.GROUND - 40], fill=col)
            elif self.visual in ("tower", "bar"):
                d.rectangle([x0 + 8, self.GROUND - ph, x0 + gw - 8, self.GROUND], fill=col)
            else:
                d.polygon([(x0 + 4, self.GROUND), (xc, self.GROUND - ph), (x0 + gw - 4, self.GROUND)], fill=col)
            if g > 0.9:
                ft = font(F_BOLD, 34); s = str(it["rank"])
                d.text((xc - d.textlength(s, font=ft) / 2, self.GROUND + 16), s, font=ft, fill=(255, 255, 255))
        if t > dur - 3.2:
            b = clamp((t - (dur - 3.2)) / 0.4); y0 = 1430
            d.rounded_rectangle([90, y0, W - 90, y0 + 200], 30, fill=(255, 196, 61, int(255 * b)))
            text_c(d, y0 + 30, "Sıradaki ne olsun?", font(F_BLACK, 62), fill=INK + (int(255 * b),))
            text_c(d, y0 + 118, "Yoruma yaz, videosunu yapalım!", font(F_BOLD, 42), fill=INK + (int(255 * b),))
        return img

# ---------------------------------------------------------------- akış
def pick_next():
    q = sorted(glob.glob(os.path.join(ROOT, "content", "queue", "*.json")))
    return q[0] if q else None

def build(path, dry=False, keep_queue=False):
    data = json.load(open(path, encoding="utf-8"))
    if data.get("template") == "explainer":
        import explainer
        return explainer.build(data, path, dry=dry, keep_queue=keep_queue)
    vid = data["id"]
    work = os.path.join(ROOT, "build", vid); os.makedirs(work, exist_ok=True)
    out_dir = os.path.join(ROOT, "output"); os.makedirs(out_dir, exist_ok=True)
    tpl = Ranking(data)

    # 1) bölümler ve seslendirme
    segs = [("intro", None, data["intro_say"])]
    segs += [("item", i, it["say"]) for i, it in enumerate(data["items"])]
    segs += [("outro", None, data["outro"]["say"])]
    voice, rate = os.environ.get("VOICE_OVERRIDE") or CFG.get("voice", "tr-TR-AhmetNeural"), CFG.get("rate", "+10%")
    pad, sr = 0.05, 44100
    timeline, words, audio, t0 = [], [], [], 0.0
    for k, (kind, idx, say) in enumerate(segs):
        wav, dur, ws = synthesize(say, os.path.join(work, f"seg{k:02d}"), voice, rate, dry)
        seg_dur = dur + pad + (2.4 if kind == "outro" else 0.0)
        if kind == "item": seg_dur = max(seg_dur, 1.9)
        timeline.append((kind, idx, t0, seg_dur))
        for j, (w, s) in enumerate(ws):
            e = ws[j + 1][1] if j + 1 < len(ws) else dur
            words.append((w, t0 + s, t0 + e))
        with wave.open(wav) as wf:
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32)
        fl = min(int(0.012 * sr), len(pcm) // 4)  # birleşme yerinde tık sesini önleyen kısa geçiş
        if fl > 0:
            ramp = np.linspace(0, 1, fl, dtype=np.float32)
            pcm[:fl] *= ramp; pcm[-fl:] *= ramp[::-1]
        pcm = pcm.astype(np.int16)
        audio.append(pcm); audio.append(np.zeros(int((seg_dur - dur) * sr), dtype=np.int16))
        t0 += seg_dur
    total = t0
    voice_wav = os.path.join(work, "voice.wav")
    with wave.open(voice_wav, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(np.concatenate(audio).tobytes())

    # ses netleştirme: gürültü azaltma, netlik EQ, sıkıştırma, -14 LUFS
    fx = CFG.get("voice_fx", True)
    if fx:
        clean = os.path.join(work, "voice_clean.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", voice_wav, "-af",
                        "highpass=f=70,adeclick=w=55:o=75,lowpass=f=9500,equalizer=f=250:t=q:w=1:g=-1.5,equalizer=f=7000:t=q:w=1:g=-2,"
                        "acompressor=threshold=-22dB:ratio=2:attack=15:release=200,loudnorm=I=-16:TP=-2:LRA=11",
                        "-ar", str(sr), clean], check=True)
        voice_wav = clean
    if CFG.get("music") == "generated":  # telifsiz, kodla üretilen fon müziği
        import music, zlib
        mixed = os.path.join(work, "voice_music.wav")
        voice_wav = music.mix(voice_wav, mixed, seed=zlib.crc32(vid.encode()) % 10000)

    # 2) kareler
    chunks = build_chunks(words)
    out = os.path.join(out_dir, f"{vid}.mp4")
    music = CFG.get("music")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-i", voice_wav]
    if music and music != "generated" and os.path.exists(os.path.join(ROOT, music)):
        cmd += ["-stream_loop", "-1", "-i", os.path.join(ROOT, music), "-filter_complex",
                "[2:a]volume=0.12[m];[1:a][m]amix=inputs=2:duration=first[a]", "-map", "0:v", "-map", "[a]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    nfr = int(total * FPS)
    for fi in range(nfr):
        t = fi / FPS
        kind, idx, s0, sd = next(x for x in timeline if x[2] <= t < x[2] + x[3]) if t < total else timeline[-1]
        lt = t - s0
        im = tpl.intro(lt, sd) if kind == "intro" else tpl.item(idx, lt, sd) if kind == "item" else tpl.outro(lt, sd)
        cap_y = 1290
        if kind != "outro" or t < s0 + sd - 3.2:
            draw_caption(im, chunks, t, cap_y)
        if lt < 0.22 and fi > 0:  # geçiş efekti
            k = 1 - lt / 0.22
            z = 1 + 0.07 * k * k
            cw, ch = int(W / z), int(H / z)
            im = im.convert("RGB").crop(((W - cw) // 2, (H - ch) // 2, (W + cw) // 2, (H + ch) // 2)).resize((W, H), Image.BILINEAR)
            im = Image.blend(im, Image.new("RGB", (W, H), (255, 255, 255)), 0.28 * k * k)
        p.stdin.write(im.convert("RGB").tobytes())
        if fi % (FPS * 10) == 0: print(f"  kare {fi}/{nfr}", flush=True)
    p.stdin.close(); p.wait()
    if p.returncode: raise RuntimeError("ffmpeg hata verdi")
    with open(os.path.join(out_dir, f"{vid}.txt"), "w", encoding="utf-8") as f:
        f.write(data.get("post_caption", ""))
    if not keep_queue and os.sep + "queue" + os.sep in path:
        done = os.path.join(ROOT, "content", "done"); os.makedirs(done, exist_ok=True)
        shutil.move(path, os.path.join(done, os.path.basename(path)))
    print(f"TAMAM: {out} ({total:.1f} sn)")
    return out

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file"); ap.add_argument("--dry", action="store_true")
    ap.add_argument("--keep-queue", action="store_true")
    a = ap.parse_args()
    path = a.file or pick_next()
    if not path: print("Kuyrukta konu yok."); sys.exit(0)
    data = json.load(open(path, encoding="utf-8"))
    out = build(path, dry=a.dry, keep_queue=a.keep_queue)
    if out and not a.dry:
        try:
            import cover
            jpg = cover.render(data, out[:-4] + ".jpg", video=out)
            if jpg: cover.prepend(out, jpg)
        except Exception as e:
            print("::warning::Kapak üretilemedi:", e)
