"""Anlatımla uyumlu, kodla çizilen animasyon sahneleri (telifsiz, ücretsiz).

Her sahne türü: render(t, dur, p) -> PIL.Image (1080x1920, RGB)
Konu dosyasında bir sahneye "anim": {"type": "orbit", ...} eklenirse arka plan klibi yerine bu çizilir.

Türler:
  orbit      : Dünya + yörüngede dönen cisim (iz, yükseklik etiketi, sayaç)
  fall_curve : yakın plan; cisim yana giderken düşüyor, yol yüzeye paralel kıvrılıyor (hız/yerçekimi okları)
  newton     : Newton'un top atışı: yavaş -> düşer, hızlı -> uzağa düşer, çok hızlı -> yörünge
  sunrise    : Dünya etrafında tur, gündüz/gece tarafı, gün doğumu sayacı
  float      : düşen kutu içinde süzülen astronot (ikisi birlikte düşüyor)
  bars       : karşılaştırma çubukları (ör. yerçekimi %100 / %90)
"""
import math, random
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
YEL = (255, 196, 61); WHITE = (255, 255, 255); RED = (255, 90, 80); BLUE = (90, 190, 255); GREEN = (110, 220, 140)
_FONT = {}

def font(size, bold=True):
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(root, "assets", "fonts", "InterDisplay-Black.otf" if bold else "InterDisplay-Bold.otf")
    k = (p, size)
    if k not in _FONT: _FONT[k] = ImageFont.truetype(p, size)
    return _FONT[k]

def ease(x): x = max(0.0, min(1.0, x)); return 1 - (1 - x) ** 3
def clamp(x): return max(0.0, min(1.0, x))

# ------------------------------------------------------------------ ortak katmanlar (bir kez çizilir)
_CACHE = {}

def space_bg():
    if "bg" not in _CACHE:
        y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
        top = np.array([4, 6, 18], np.float32); bot = np.array([10, 18, 44], np.float32)
        img = (top * (1 - y)[..., None] + bot * y[..., None]).repeat(W, axis=1).astype(np.uint8)
        rng = np.random.default_rng(7)
        for _ in range(420):
            x, yy = int(rng.integers(0, W)), int(rng.integers(0, H))
            b = int(rng.integers(90, 255)); r = 1 if rng.random() < 0.85 else 2
            cv2.circle(img, (x, yy), r, (b, b, min(255, b + 20)), -1, cv2.LINE_AA)
        _CACHE["bg"] = img
    return _CACHE["bg"].copy()

def earth_layer(R, seed=3):
    """Dünya (RGBA): okyanus degrade + kıta lekeleri + atmosfer halesi. Döndürmek için kıtalar ayrı."""
    k = ("earth", R)
    if k in _CACHE: return _CACHE[k]
    S = 2 * R + 80; c = S // 2
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    d = np.sqrt((xx - c) ** 2 + (yy - c) ** 2)
    inside = d <= R
    # küre aydınlatması (sol üstten)
    nx, ny = (xx - c) / R, (yy - c) / R
    nz = np.sqrt(np.clip(1 - nx ** 2 - ny ** 2, 0, 1))
    light = np.clip(0.25 + 0.85 * (-0.55 * nx - 0.45 * ny + 0.7 * nz), 0.12, 1.15)
    ocean = np.stack([20 + 30 * light, 70 + 80 * light, 150 + 95 * light], -1)
    rgba = np.zeros((S, S, 4), np.float32)
    rgba[..., :3] = ocean; rgba[..., 3] = inside * 255
    # atmosfer halesi
    glow = np.clip(1 - (d - R) / 38, 0, 1) * (d > R - 2)
    halo = np.zeros((S, S, 4), np.float32)
    halo[..., 0] = 90; halo[..., 1] = 170; halo[..., 2] = 255; halo[..., 3] = glow ** 2 * 170
    out = np.where(inside[..., None], rgba, halo)
    # kıtalar: sabit doku (döndürülerek kaydırılacak)
    rng = random.Random(seed)
    land = np.zeros((S, S * 2), np.uint8)
    for _ in range(26):
        px, py = rng.randint(0, S * 2), rng.randint(int(c - R * 0.9), int(c + R * 0.9))
        pts = [(px + rng.randint(-R // 3, R // 3), py + rng.randint(-R // 4, R // 4)) for _ in range(9)]
        cv2.fillPoly(land, [cv2.convexHull(np.array(pts, np.int32))], 255, cv2.LINE_AA)
    land = cv2.GaussianBlur(land, (0, 0), 3)
    _CACHE[k] = (out.astype(np.uint8), land, light, inside, S)
    return _CACHE[k]

def draw_earth(img, cx, cy, R, rot=0.0, night=None):
    out, land, light, inside, S = earth_layer(R)
    e = out.copy().astype(np.float32)
    shift = int(rot * S) % (S * 2)
    lm = np.roll(land, -shift, axis=1)[:, :S].astype(np.float32) / 255 * inside
    landc = np.stack([40 + 70 * light, 110 + 80 * light, 60 + 40 * light], -1)
    e[..., :3] = e[..., :3] * (1 - lm[..., None]) + landc * lm[..., None]
    if night is not None:  # gece tarafı: açı (radyan), o yönden uzak taraf karanlık
        yy, xx = np.mgrid[0:S, 0:S].astype(np.float32); c = S // 2
        dot = ((xx - c) * math.cos(night) + (yy - c) * math.sin(night)) / R
        dark = np.clip((dot + 0.1) * 2.5, 0, 1) * inside * 0.78
        e[..., :3] *= (1 - dark[..., None])
    x0, y0 = int(cx - S // 2), int(cy - S // 2)
    _blend(img, e, x0, y0)

def _blend(img, rgba, x0, y0):
    h, w = rgba.shape[:2]
    X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if X1 <= X0 or Y1 <= Y0: return
    sub = rgba[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0]
    a = sub[..., 3:4].astype(np.float32) / 255
    img[Y0:Y1, X0:X1] = (img[Y0:Y1, X0:X1] * (1 - a) + sub[..., :3] * a).astype(np.uint8)

def glow_dot(img, x, y, r, col):
    for k, al in ((r * 3.2, 0.12), (r * 2.0, 0.22)):
        ov = img.copy(); cv2.circle(ov, (int(x), int(y)), int(k), col, -1, cv2.LINE_AA)
        cv2.addWeighted(ov, al, img, 1 - al, 0, img)
    cv2.circle(img, (int(x), int(y)), int(r), (255, 255, 255), -1, cv2.LINE_AA)
    cv2.circle(img, (int(x), int(y)), int(r * 0.65), col, -1, cv2.LINE_AA)

def station(img, x, y, ang, s=1.0):
    """Basit uzay istasyonu çizimi: gövde + güneş panelleri."""
    ca, sa = math.cos(ang), math.sin(ang)
    def P(px, py): return (int(x + (px * ca - py * sa) * s), int(y + (px * sa + py * ca) * s))
    for side in (-1, 1):
        pts = np.array([P(side * 18, -34), P(side * 46, -34), P(side * 46, 34), P(side * 18, 34)], np.int32)
        cv2.fillConvexPoly(img, pts, (70, 120, 210), cv2.LINE_AA)
        cv2.polylines(img, [pts], True, (170, 200, 255), 2, cv2.LINE_AA)
    body = np.array([P(-18, -9), P(18, -9), P(18, 9), P(-18, 9)], np.int32)
    cv2.fillConvexPoly(img, body, (225, 228, 235), cv2.LINE_AA)
    cv2.line(img, P(-46, 0), P(46, 0), (200, 205, 215), 3, cv2.LINE_AA)

def arrow(img, p0, p1, col, th=7, head=26):
    cv2.arrowedLine(img, (int(p0[0]), int(p0[1])), (int(p1[0]), int(p1[1])), col, th, cv2.LINE_AA,
                    tipLength=min(0.5, head / max(1.0, math.dist(p0, p1))))

def dashed_circle(img, cx, cy, r, col, seg=8, gap=6, th=2):
    n = int(2 * math.pi * r / (seg + gap))
    for i in range(n):
        a0 = i * 2 * math.pi / n; a1 = a0 + 2 * math.pi / n * seg / (seg + gap)
        cv2.ellipse(img, (int(cx), int(cy)), (int(r), int(r)), 0, math.degrees(a0), math.degrees(a1), col, th, cv2.LINE_AA)

def labels(im, items):
    """items: [(x, y, text, size, color, anchor)] anchor 'mm' orta."""
    d = ImageDraw.Draw(im)
    for x, y, txt, size, col, anc in items:
        d.text((x, y), txt, font=font(size), fill=col, anchor=anc, stroke_width=4, stroke_fill=(0, 0, 0))
    return im

# ------------------------------------------------------------------ sahne türleri
def orbit(t, dur, p):
    img = space_bg()
    cx, cy, R = W // 2, 1060, p.get("earth_r", 300)
    orr = R + p.get("gap", 120)
    draw_earth(img, cx, cy, R, rot=t * 0.02)
    dashed_circle(img, cx, cy, orr, (120, 150, 200))
    period = p.get("period", 6.0)
    a = -math.pi / 2 + 2 * math.pi * t / period
    # iz
    for k in range(40):
        aa = a - k * 0.035
        x0, y0 = cx + orr * math.cos(aa), cy + orr * math.sin(aa)
        x1, y1 = cx + orr * math.cos(aa - 0.035), cy + orr * math.sin(aa - 0.035)
        c = int(255 * (1 - k / 40))
        cv2.line(img, (int(x0), int(y0)), (int(x1), int(y1)), (c, int(c * 0.77), int(c * 0.24)), 5, cv2.LINE_AA)
    sx, sy = cx + orr * math.cos(a), cy + orr * math.sin(a)
    station(img, sx, sy, a + math.pi / 2, 0.9)
    items = []
    if p.get("altitude"):
        # yükseklik ölçüsü (sağ üstte sabit)
        ang = -math.pi / 4
        p0 = (cx + R * math.cos(ang), cy + R * math.sin(ang)); p1 = (cx + orr * math.cos(ang), cy + orr * math.sin(ang))
        cv2.line(img, (int(p0[0]), int(p0[1])), (int(p1[0]), int(p1[1])), YEL, 4, cv2.LINE_AA)
        for q in (p0, p1): cv2.circle(img, (int(q[0]), int(q[1])), 7, YEL, -1, cv2.LINE_AA)
        items.append((p1[0] + 30, (p0[1] + p1[1]) / 2, p["altitude"], 54, YEL, "lm"))
    im = Image.fromarray(img)
    if p.get("timer_min"):
        m = p["timer_min"] * clamp(t / max(0.1, dur - 0.4))
        items.append((W // 2, 1490, f"{int(m)} dk", 96, YEL, "mm"))
        items.append((W // 2, 1570, p.get("timer_label", "BİR TUR"), 40, WHITE, "mm"))
    return labels(im, items)

def fall_curve(t, dur, p):
    img = space_bg()
    # dev Dünya yayı alttan
    Rbig = 2600; cx, cy = W // 2, 1450 + Rbig
    draw_big_surface(img, cx, cy, Rbig)
    # cisim yay boyunca sağa gidiyor, yükseklik sabit
    h = 330
    a = -math.pi / 2 - 0.26 + 0.26 * ease(t / max(0.1, dur))
    sx, sy = cx + (Rbig + h) * math.cos(a), cy + (Rbig + h) * math.sin(a)
    # izlenen yol (kıvrılan)
    a0 = -math.pi / 2 - 0.26
    pts = [(cx + (Rbig + h) * math.cos(a0 + i * (a - a0) / 30), cy + (Rbig + h) * math.sin(a0 + i * (a - a0) / 30)) for i in range(31)]
    for i in range(30):
        cv2.line(img, tuple(map(int, pts[i])), tuple(map(int, pts[i + 1])), YEL, 5, cv2.LINE_AA)
    # düz gitseydi (kesikli teğet)
    tx, ty = -math.sin(a), math.cos(a)  # teğet (sağa)
    tx, ty = math.cos(a + math.pi / 2), math.sin(a + math.pi / 2)
    station(img, sx, sy, a + math.pi / 2, 1.1)
    show = clamp((t - 0.3) / 0.4)
    if show > 0:
        L = 220 * show
        arrow(img, (sx, sy), (sx + tx * L, sy + ty * L), YEL)
        gx, gy = cx - sx, cy - sy; gl = math.hypot(gx, gy)
        arrow(img, (sx, sy), (sx + gx / gl * L * 0.75, sy + gy / gl * L * 0.75), RED)
    im = Image.fromarray(img)
    items = []
    if show > 0.5:
        items += [(min(W - 230, sx + tx * 230 + 10), sy + ty * 230 - 50, p.get("v_label", "HIZ"), 42, YEL, "lm"),
                  (min(W - 300, sx + 40), sy + 190, p.get("g_label", "YERÇEKİMİ"), 42, RED, "lm")]
    return labels(im, items)

def draw_big_surface(img, cx, cy, R):
    k = ("surf", R, cy)
    if k not in _CACHE:
        lay = np.zeros((H, W, 4), np.uint8)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        inside = d <= R
        depth = np.clip((d - (R - 500)) / 500, 0, 1)
        lay[..., 0] = (20 + 40 * depth).astype(np.uint8); lay[..., 1] = (70 + 100 * depth).astype(np.uint8)
        lay[..., 2] = (140 + 110 * depth).astype(np.uint8); lay[..., 3] = inside * 255
        glow = np.clip(1 - (d - R) / 60, 0, 1) * (d > R)
        g = np.zeros_like(lay); g[..., 0] = 110; g[..., 1] = 190; g[..., 2] = 255; g[..., 3] = (glow ** 2 * 200).astype(np.uint8)
        _CACHE[k] = np.where(inside[..., None], lay, g)
    _blend(img, _CACHE[k], 0, 0)

def newton(t, dur, p):
    img = space_bg()
    cx, cy, R = W // 2, 1080, 280
    draw_earth(img, cx, cy, R, rot=0.1)
    # dağ ve top
    top = (cx, cy - R)
    cv2.fillConvexPoly(img, np.array([(cx - 60, cy - R + 25), (cx, cy - R - 70), (cx + 60, cy - R + 25)], np.int32), (110, 100, 90), cv2.LINE_AA)
    launch = (cx, cy - R - 70)
    speeds = p.get("labels", ["YAVAŞ", "HIZLI", "28.000 KM/SA"])
    phase = dur / 3
    items = []
    for i, frac in enumerate((0.18, 0.42, 1.0)):
        lt = t - i * phase
        if lt < 0: break
        prog = clamp(lt / (phase * 0.9))
        # yol: başlangıçta yatay, yörünge yarıçapına göre kıvrılır
        orr = R + 70
        if i < 2:
            # Dünya'ya çarpana kadar spiral iniş
            angs = np.linspace(0, frac * math.pi * prog, 60)
            rr = orr - (orr - R) * (angs / max(1e-6, frac * math.pi)) ** 2
        else:
            angs = np.linspace(0, 2 * math.pi * prog, 120); rr = np.full_like(angs, orr)
        pts = np.stack([cx + rr * np.sin(angs), cy - rr * np.cos(angs)], -1).astype(np.int32)
        col = [(200, 200, 210), BLUE, YEL][i]
        if len(pts) > 1: cv2.polylines(img, [pts], False, col, 5, cv2.LINE_AA)
        if prog < 1 or i == 2:
            glow_dot(img, pts[-1][0], pts[-1][1], 11, col)
        else:
            cv2.circle(img, tuple(pts[-1]), 10, col, -1, cv2.LINE_AA)
        if prog > 0.4:
            lx, ly = pts[len(pts) // 2] if i < 2 else (cx + orr + 40, cy)
            items.append((lx + (40 if i < 2 else 0), ly + (-10 if i < 2 else 0), speeds[i], 40 if i < 2 else 46, col, "lm"))
    return labels(Image.fromarray(img), items)

def sunrise(t, dur, p):
    img = space_bg()
    cx, cy, R = W // 2, 1060, 290
    orr = R + 110
    sun_dir = math.pi  # güneş solda
    draw_earth(img, cx, cy, R, rot=t * 0.02, night=0.0)
    # güneş ışınları solda
    for k in range(6):
        y = cy - 260 + k * 104
        cv2.line(img, (0, y), (130, y), (255, 210, 120), 3, cv2.LINE_AA)
    ov = img.copy(); cv2.circle(ov, (-30, cy), 150, (255, 190, 90), -1, cv2.LINE_AA); cv2.addWeighted(ov, 0.18, img, 0.82, 0, img)
    cv2.circle(img, (-30, cy), 85, (255, 225, 140), -1, cv2.LINE_AA)
    dashed_circle(img, cx, cy, orr, (120, 150, 200))
    n = p.get("count", 16)
    a = -math.pi / 2 + 2 * math.pi * n * ease(t / max(0.1, dur - 0.3)) / 4  # görsel olarak 4 tur, sayaç 16'ya kadar
    sx, sy = cx + orr * math.cos(a), cy + orr * math.sin(a)
    station(img, sx, sy, a + math.pi / 2, 0.8)
    cnt = int(n * ease(t / max(0.1, dur - 0.3)))
    return labels(Image.fromarray(img), [(W // 2, 1490, f"{cnt}", 120, YEL, "mm"), (W // 2, 1580, p.get("label", "GÜN DOĞUMU / GÜN"), 40, WHITE, "mm")])

def float_(t, dur, p):
    img = space_bg()
    # düşen kabin (birlikte aşağı kayıyor) — içinde süzülen astronot
    fall = (t * 60) % 220
    bx0, by0, bw, bh = 260, 640, 560, 720
    cv2.rectangle(img, (bx0, by0), (bx0 + bw, by0 + bh), (190, 200, 215), 6, cv2.LINE_AA)
    cv2.rectangle(img, (bx0 + 6, by0 + 6), (bx0 + bw - 6, by0 + bh - 6), (28, 36, 60), -1)
    # pencere
    cv2.circle(img, (bx0 + bw - 110, by0 + 120), 55, (60, 90, 150), -1, cv2.LINE_AA)
    cv2.circle(img, (bx0 + bw - 110, by0 + 120), 55, (190, 200, 215), 5, cv2.LINE_AA)
    # astronot: hafifçe süzülür ve döner
    ax, ay = bx0 + bw // 2 + 40 * math.sin(t * 1.1), by0 + bh // 2 + 50 * math.sin(t * 0.8)
    ang = 0.35 * math.sin(t * 0.7)
    def P(px, py): return (int(ax + px * math.cos(ang) - py * math.sin(ang)), int(ay + px * math.sin(ang) + py * math.cos(ang)))
    cv2.ellipse(img, P(0, 10), (60, 85), math.degrees(ang), 0, 360, (235, 238, 245), -1, cv2.LINE_AA)  # gövde
    cv2.circle(img, P(0, -105), 52, (235, 238, 245), -1, cv2.LINE_AA)  # kask
    cv2.ellipse(img, P(0, -105), (34, 26), math.degrees(ang), 0, 360, (60, 110, 190), -1, cv2.LINE_AA)  # vizör
    for sx, sy, ex, ey in ((-55, -20, -120, -70 + 20 * math.sin(t * 2)), (55, -20, 120, -60 - 20 * math.sin(t * 2)),
                           (-30, 90, -60, 180), (30, 90, 75, 170)):
        cv2.line(img, P(sx, sy), P(ex, ey), (235, 238, 245), 34, cv2.LINE_AA)
    # birlikte düşüş okları (iki yanda)
    for x in (bx0 - 70, bx0 + bw + 70):
        arrow(img, (x, 760), (x, 760 + 160 + 20 * math.sin(t * 3)), RED, th=6)
    return labels(Image.fromarray(img), [(W // 2, 1450, p.get("label", "İKİSİ BİRLİKTE DÜŞÜYOR"), 44, WHITE, "mm")])

def bars(t, dur, p):
    img = space_bg()
    items = p.get("items", [["YERDE", 100], ["400 KM'DE", 90]])
    mx = max(v for _, v in items)
    n = len(items); bw = 220; gap = 120; x0 = (W - (n * bw + (n - 1) * gap)) // 2; base = 1450; Hh = 700
    labs = []
    for i, (name, v) in enumerate(items):
        g = ease((t - 0.15 * i) / 0.8); h = Hh * v / mx * g
        x = x0 + i * (bw + gap)
        col = YEL if i == n - 1 else BLUE
        cv2.rectangle(img, (x, int(base - h)), (x + bw, base), col, -1, cv2.LINE_AA)
        labs += [(x + bw / 2, base - h - 50, f"%{int(v * g)}", 64, col, "mm"), (x + bw / 2, base + 50, name, 38, WHITE, "mm")]
    return labels(Image.fromarray(img), labs)

TYPES = {"orbit": orbit, "fall_curve": fall_curve, "newton": newton, "sunrise": sunrise, "float": float_, "bars": bars}

class AnimReader:
    def __init__(self, spec, dur):
        self.fn = TYPES[spec["type"]]; self.p = spec; self.dur = dur; self.i = 0
    def frame(self):
        t = self.i / 30.0; self.i += 1
        return self.fn(t, self.dur, self.p)
    def close(self): pass

if __name__ == "__main__":
    import sys
    for name in TYPES:
        im = TYPES[name](1.6, 4.0, {"altitude": "400 KM", "timer_min": 90})
        im.resize((270, 480)).save(f"/tmp/anim_{name}.png")
    print("ok")
