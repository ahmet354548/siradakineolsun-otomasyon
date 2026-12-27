"""'Neden?' anlatım şablonu: gerçek klipler + üstte sarı vurgulu karaoke altyazı,
büyük vurgu rakamları, etiketler ve kaynak satırı.

Konu dosyası örneği: content/queue/...json içinde "template": "explainer"
  hook_lines: ["UÇAK PENCERELERİ", "NEDEN", "YUVARLAK?"]   (açılış başlığı, sarı satırlar için "*" ile başlat)
  scenes: [{say, highlight:[kelime..], search:"pexels arama", callout:{big, small}, chip, source}]
"""
import json, os, random, shutil, subprocess, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from make_video import (W, H, FPS, CFG, ROOT, font, ease, clamp, text_c, F_BLACK, F_BOLD, F_MED,
                        ACCENT, INK, synthesize)
from pexels import find_media, CREDITS, PIXABAY_USERS

HANDLE = CFG.get("account", "@siradakineolsun")
CAP_Y = 250          # altyazı merkezi (üst)
CALLOUT_Y = 1180     # büyük vurgu
SRC_Y = 1700         # kaynak satırı

def _norm(w):
    return "".join(ch for ch in w.lower().replace("İ", "i").replace("I", "ı") if ch.isalnum() or ch in "%")

# ------------------------------------------------------------------ arka plan klipleri
class ClipReader:
    """Bir klibi 1080x1920'ye kırpıp kare kare okur; kısa ise döngüye sokar. Yoksa hareketli degrade."""
    def __init__(self, path, dur, seed):
        self.path, self.dur, self.seed = path, dur, seed
        self.proc = None; self.i = 0
        if path and path.lower().endswith((".jpg", ".jpeg", ".png")):
            r = random.Random(seed); zin = r.random() < 0.6
            n = int((dur + 0.5) * FPS)
            z = f"min(1+0.0009*on,1.25)" if zin else f"max(1.25-0.0009*on,1.0)"
            vf = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
                  f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)+{r.randint(-60,60)}*on/{n}':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},"
                  f"eq=saturation=1.05:contrast=1.03")
            self.proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-loop", "1", "-i", path, "-t", f"{dur + 0.5:.2f}",
                                          "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        elif path:
            vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},"
                  f"zoompan=z='min(1+0.0006*on,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},eq=saturation=1.08:contrast=1.04")
            self.proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-stream_loop", "-1", "-i", path, "-t", f"{dur + 0.5:.2f}",
                                          "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        else:
            r = random.Random(seed)
            self.c1 = np.array([r.randint(10, 40), r.randint(20, 60), r.randint(60, 120)])
            self.c2 = np.array([r.randint(40, 90), r.randint(60, 120), r.randint(120, 190)])

    def frame(self):
        self.i += 1
        if self.proc:
            buf = self.proc.stdout.read(W * H * 3)
            if len(buf) == W * H * 3:
                self.last = Image.frombuffer("RGB", (W, H), buf); return self.last.copy()
            return self.last.copy() if hasattr(self, "last") else Image.new("RGB", (W, H), (20, 30, 50))
        t = self.i / FPS
        y = np.linspace(0, 1, H)[:, None, None]
        k = 0.5 + 0.5 * np.sin(t * 0.6 + self.seed)
        arr = (self.c1 * (1 - y) + self.c2 * y * (0.8 + 0.2 * k)).repeat(W, axis=1).clip(0, 255).astype(np.uint8)
        return Image.fromarray(arr, "RGB")

    def close(self):
        if self.proc:
            self.proc.stdout.close(); self.proc.wait()

def _shade():
    """Üstte ve altta okunurluk için koyu geçiş."""
    a = np.zeros((H, 1), np.float32)
    y = np.arange(H)[:, None]
    a += np.clip(1 - y / 620, 0, 1) * 0.72
    a += np.clip((y - 1350) / 570, 0, 1) * 0.65
    alpha = (a * 255).astype(np.uint8).repeat(W, axis=1)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); lay.putalpha(Image.fromarray(alpha, "L"))
    return lay
SHADE = None

# ------------------------------------------------------------------ yazı katmanları
def draw_karaoke(d, words, t, hl):
    """words: [(kelime, başlangıç, bitiş)] aktif cümle grubu; sarı vurgu + söylenmemiş kelimeler soluk."""
    f = font(F_BLACK, 66)
    lines, cur = [], []
    for w in words:
        test = " ".join(x[0] for x in cur + [w])
        if cur and d.textlength(test, font=f) > W - 150: lines.append(cur); cur = [w]
        else: cur.append(w)
    if cur: lines.append(cur)
    lh = 84; y = CAP_Y - len(lines) * lh / 2
    for ln in lines:
        total = d.textlength(" ".join(x[0] for x in ln), font=f); x = (W - total) / 2
        for (word, s, e) in ln:
            yellow = _norm(word) in hl
            base = ACCENT if yellow else (255, 255, 255)
            a = 255 if t >= s - 0.02 else 110
            pop = 1.0
            d.text((x, y), word, font=f, fill=base + (a,), stroke_width=5, stroke_fill=(0, 0, 0, min(220, a + 60)))
            x += d.textlength(word + " ", font=f)
        y += lh

def draw_callout(img, d, c, lt):
    if not c: return
    p = ease(lt / 0.35)
    big = c.get("big", ""); small = c.get("small", "")
    sz = int(190 * (0.7 + 0.3 * p))
    fb = font(F_BLACK, sz)
    col = tuple(c.get("color", ACCENT))
    a = int(255 * clamp(lt / 0.2))
    text_c(d, CALLOUT_Y - sz * 0.6, big, fb, fill=col + (a,), stroke=8, sf=(0, 0, 0, a))
    if small:
        text_c(d, CALLOUT_Y + sz * 0.55, small, font(F_BLACK, 42), fill=(255, 255, 255, a), stroke=4, sf=(0, 0, 0, a))

def draw_chip(d, chip, lt, y=1330):
    if not chip: return
    a = clamp((lt - 0.15) / 0.25)
    f = font(F_BLACK, 36); tw = d.textlength(chip, font=f)
    x0 = (W - tw) / 2 - 26; dy = 20 * (1 - ease(a))
    d.rounded_rectangle([x0, y + dy, x0 + tw + 52, y + 64 + dy], 14, fill=(12, 14, 22, int(215 * a)), outline=ACCENT + (int(255 * a),), width=3)
    d.text((x0 + 26, y + 12 + dy), chip, font=f, fill=(255, 255, 255, int(255 * a)))

def draw_hook(d, lines, lt):
    p = ease(lt / 0.4)
    sz = 104; y = 170
    for k, ln in enumerate(lines):
        yellow = ln.startswith("*"); s = ln.lstrip("*")
        f = font(F_BLACK, int(sz * (0.8 + 0.2 * p)))
        a = int(255 * clamp((lt - k * 0.08) / 0.25))
        text_c(d, y, s, f, fill=(ACCENT if yellow else (255, 255, 255)) + (a,), stroke=8, sf=(0, 0, 0, a))
        y += sz * 1.08

def draw_footer(d, src):
    if src:
        f = font(F_MED, 24); text_c(d, SRC_Y, src, f, fill=(230, 235, 245, 200), stroke=2, sf=(0, 0, 0, 160))
    text_c(d, SRC_Y + 36, HANDLE, font(F_BOLD, 26), fill=(255, 255, 255, 170), stroke=2, sf=(0, 0, 0, 150))

# ------------------------------------------------------------------ akış
def build(data, path, dry=False, keep_queue=False):
    global SHADE
    SHADE = SHADE or _shade()
    vid = data["id"]
    work = os.path.join(ROOT, "build", vid); os.makedirs(work, exist_ok=True)
    out_dir = os.path.join(ROOT, "output"); os.makedirs(out_dir, exist_ok=True)
    voice, rate = os.environ.get("VOICE_OVERRIDE") or CFG.get("voice", "tr-TR-AhmetNeural"), CFG.get("rate", "+0%")
    sr, pad = 44100, 0.05
    scenes = data["scenes"]
    hl_all = set(_norm(w) for sc in scenes for w in sc.get("highlight", []))

    # 1) seslendirme
    timeline, words, audio, t0 = [], [], [], 0.0
    for k, sc in enumerate(scenes):
        wav, dur, ws = synthesize(sc["say"], os.path.join(work, f"sc{k:02d}"), voice, rate, dry)
        seg = dur + pad + (1.2 if k == len(scenes) - 1 else 0)
        seg = max(seg, 1.4)
        timeline.append((k, t0, seg))
        if sc.get("show"):  # ekranda farklı yazım (ör. rakamla), zamanlamayı orantılı dağıt
            disp = sc["show"].split(); lens = [len(x) + 1 for x in disp]; tot = sum(lens); acc = 0; ws = []
            for x, l in zip(disp, lens): ws.append((x, dur * 0.97 * acc / tot)); acc += l
        sent = []
        for j, (w, s) in enumerate(ws):
            e = ws[j + 1][1] if j + 1 < len(ws) else dur
            sent.append((w, t0 + s, t0 + e))
        words.append(sent)
        with wave.open(wav) as wf:
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32)
        fl = min(int(0.012 * sr), len(pcm) // 4)
        if fl > 0:
            ramp = np.linspace(0, 1, fl, dtype=np.float32); pcm[:fl] *= ramp; pcm[-fl:] *= ramp[::-1]
        audio.append(pcm.astype(np.int16)); audio.append(np.zeros(int((seg - dur) * sr), np.int16))
        t0 += seg
    total = t0
    voice_wav = os.path.join(work, "voice.wav")
    with wave.open(voice_wav, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(np.concatenate(audio).tobytes())
    if CFG.get("voice_fx", True):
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

    # 2) klipler
    used = set(); clips = []
    for k, sc in enumerate(scenes):
        q = None if sc.get("anim") else sc.get("search")
        p = None if dry or not q else find_media(q, seed=k, used=used)
        if q and not p and not dry and len(q.split()) > 1:
            p = find_media(" ".join(q.split()[:2]), seed=k + 50, used=used)  # daha genel arama
        clips.append(p)

    # 3) kareler
    out = os.path.join(out_dir, f"{vid}.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", voice_wav, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    fi = 0
    for (k, s0, sd) in timeline:
        sc = scenes[k]
        if sc.get("anim"):
            import anim
            reader = anim.AnimReader(sc["anim"], sd)
        else:
            reader = ClipReader(clips[k], sd, k)
        nfr = int(round((s0 + sd) * FPS)) - fi
        for _ in range(nfr):
            t = fi / FPS; lt = t - s0
            im = reader.frame().convert("RGBA")
            im.alpha_composite(SHADE)
            d = ImageDraw.Draw(im, "RGBA")
            if k == 0 and data.get("hook_lines"):
                draw_hook(d, data["hook_lines"], lt)
            else:
                draw_karaoke(d, words[k], t, hl_all)
            draw_callout(im, d, sc.get("callout"), lt)
            draw_chip(d, sc.get("chip"), lt)
            draw_footer(d, sc.get("source") or data.get("source"))
            if k == len(scenes) - 1:
                b = clamp((lt - 0.3) / 0.3)
                y0 = 1380
                d.rounded_rectangle([110, y0, W - 110, y0 + 190], 30, fill=ACCENT + (int(250 * b),))
                text_c(d, y0 + 28, "Sıradaki ne olsun?", font(F_BLACK, 60), fill=INK + (int(255 * b),))
                text_c(d, y0 + 112, "Yoruma yaz, videosunu yapalım!", font(F_BOLD, 40), fill=INK + (int(255 * b),))
            frame = im.convert("RGB")
            if lt < 0.18 and k > 0:  # sahne geçişi
                q = 1 - lt / 0.18; z = 1 + 0.06 * q * q
                cw, ch = int(W / z), int(H / z)
                frame = frame.crop(((W - cw) // 2, (H - ch) // 2, (W + cw) // 2, (H + ch) // 2)).resize((W, H), Image.BILINEAR)
            pr.stdin.write(frame.tobytes()); fi += 1
            if fi % (FPS * 10) == 0: print(f"  kare {fi}/{int(total * FPS)}", flush=True)
        reader.close()
    pr.stdin.close(); pr.wait()
    if pr.returncode: raise RuntimeError("ffmpeg hata verdi")
    cap = data.get("post_caption", "")
    if PIXABAY_USERS:
        cap += "\n\nGörüntüler: Pixabay (" + ", ".join(u for u in dict.fromkeys(PIXABAY_USERS) if u) + ")"
    if CREDITS:
        cap += "\n\nGörseller: Wikimedia Commons – " + "; ".join(dict.fromkeys(CREDITS))
    with open(os.path.join(out_dir, f"{vid}.txt"), "w", encoding="utf-8") as f:
        f.write(cap)
    if not keep_queue and os.sep + "queue" + os.sep in path:
        done = os.path.join(ROOT, "content", "done"); os.makedirs(done, exist_ok=True)
        shutil.move(path, os.path.join(done, os.path.basename(path)))
    print(f"TAMAM: {out} ({total:.1f} sn)")
    return out
