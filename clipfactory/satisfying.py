"""Scènes « satisfaisantes » 100 % générées en code (zéro vidéo réutilisée) pour la moitié basse
des shorts split-screen : aucun risque de « contenu non original » ni de son coupé.

    sable    sable cinétique multicolore tranché au couteau, les tranches basculent et s'effritent
    squishy  gelée kawaii écrasée par une presse hydraulique (elle éclate toutes les 4 pressions)
    balle    balle qui rebondit en musique dans des anneaux néon et s'échappe un anneau après l'autre

Chaque scène dessine dans un repère 1080 x h (h = hauteur de la moitié basse) ; le canvas peut être
mis à l'échelle (4K). step(dt) avance la simulation, draw(canvas) dessine, audio(dur) rend le son
ASMR synthétisé (libre de droits) aligné sur les événements de la simulation.

    python satisfying.py preview sable out.mp4 [durée] [seed] [fps]
"""
import math
import subprocess
import sys

import numpy as np
import skia
from scipy.signal import butter, lfilter, sosfilt

SR = 48000
SCENES = ("sable", "squishy", "balle")


# ============================== petits outils ==============================
def rgb(hexs):
    h = hexs.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float)


def C(c, a=255):
    c = np.clip(np.asarray(c, float), 0, 255)
    return skia.Color(int(c[0]), int(c[1]), int(c[2]), int(np.clip(a, 0, 255)))


def light(c, k):   # k>0 éclaircit vers le blanc, k<0 assombrit
    c = np.asarray(c, float)
    return c + (255 - c) * k if k >= 0 else c * (1 + k)


def ease_io(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def ease_out(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ease_in(x):
    x = min(max(x, 0.0), 1.0)
    return x ** 3


def poly(pts):
    p = skia.Path()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    p.close()
    return p


def smooth_path(pts):
    """Courbe fermée lisse passant près des points (quadratiques par les milieux)."""
    n = len(pts)
    p = skia.Path()
    m0 = (pts[-1] + pts[0]) / 2
    p.moveTo(float(m0[0]), float(m0[1]))
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        m = (a + b) / 2
        p.quadTo(float(a[0]), float(a[1]), float(m[0]), float(m[1]))
    p.close()
    return p


def blur(sigma):
    return skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, sigma)


def hsv(h, s, v):
    i = int(h * 6) % 6
    f = h * 6 - int(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    r, g, b = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]
    return np.array([r, g, b]) * 255


def grain_image(rng, n=256, amp=38):
    g = np.clip(128 + rng.normal(0, amp, (n, n)), 0, 255).astype(np.uint8)
    a = np.dstack([g, g, g, np.full_like(g, 255)])
    return skia.Image.fromarray(np.ascontiguousarray(a), colorType=skia.kRGBA_8888_ColorType)


# ------------------------------ audio ------------------------------
def _bp(x, lo, hi, order=2):
    sos = butter(order, [lo / (SR / 2), min(hi / (SR / 2), 0.99)], btype="band", output="sos")
    return sosfilt(sos, x)


def _lp(x, f, order=2):
    sos = butter(order, min(f / (SR / 2), 0.99), btype="low", output="sos")
    return sosfilt(sos, x)


def _hp(x, f, order=2):
    sos = butter(order, f / (SR / 2), btype="high", output="sos")
    return sosfilt(sos, x)


def _add(buf, t, x, vol=1.0):
    i = int(t * SR)
    if i >= len(buf) or i + len(x) <= 0:
        return
    if i < 0:
        x, i = x[-i:], 0
    n = min(len(x), len(buf) - i)
    buf[i:i + n] += x[:n] * vol


def _env(n, a=0.01, r=0.1):
    e = np.ones(n)
    na, nr = int(a * SR), int(r * SR)
    if na:
        e[:na] = np.linspace(0, 1, na)
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def snd_crunch(rng, dur, density=500):
    """Sable cinétique coupé : nuage de micro-grains + souffle doux."""
    n = int(dur * SR)
    imp = np.zeros(n)
    k = int(density * dur)
    pos = rng.integers(0, n, k)
    imp[pos] = rng.uniform(0.2, 1.0, k) * rng.choice([-1, 1], k)
    grains = _bp(imp, 1800, 7500)
    hiss = _bp(rng.normal(0, 0.05, n), 900, 4200)
    t = np.arange(n) / SR
    env = np.clip(t / 0.05, 0, 1) * (0.75 + 0.25 * np.sin(np.pi * t / dur)) * _env(n, 0, 0.05)
    x = (grains * 1.2 + hiss) * env
    return x / (np.abs(x).max() + 1e-9)


def snd_thud(rng, f=70, dur=0.18):
    t = np.arange(int(dur * SR)) / SR
    x = np.sin(2 * np.pi * (f * t + 30 * (1 - np.exp(-t * 25)) / 25)) * np.exp(-t * 22)
    x += _lp(rng.normal(0, 0.4, len(t)), 900) * np.exp(-t * 40)
    return x / (np.abs(x).max() + 1e-9)


def snd_squelch(rng, dur, bright=1.0):
    """Gelée écrasée : bruit humide à résonance qui ondule + petites bulles."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    noise = rng.normal(0, 1, n)
    x = np.zeros(n)
    blk = 960
    fc = 420 * bright
    zi = None
    for i in range(0, n, blk):
        fc = float(np.clip(fc * np.exp(rng.normal(0, 0.12)), 220 * bright, 1100 * bright))
        b, a = butter(2, [fc * 0.7 / (SR / 2), fc * 1.4 / (SR / 2)], btype="band")
        seg = noise[i:i + blk]
        if zi is None or len(zi) != max(len(a), len(b)) - 1:
            zi = np.zeros(max(len(a), len(b)) - 1)
        y, zi = lfilter(b, a, seg, zi=zi)
        x[i:i + blk] = y
    for _ in range(int(dur * 28)):
        t0 = rng.uniform(0, max(dur - 0.03, 0.01))
        tt = np.arange(int(0.022 * SR)) / SR
        f0 = rng.uniform(350, 900) * bright
        bub = np.sin(2 * np.pi * (f0 * tt + 9000 * tt * tt)) * np.exp(-tt * 140)
        _add(x, t0, bub, rng.uniform(0.2, 0.7))
    env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 0.6
    x = x * env
    return x / (np.abs(x).max() + 1e-9)


def snd_pop(rng):
    t = np.arange(int(0.35 * SR)) / SR
    x = np.sin(2 * np.pi * (320 * t + 2500 * t * t)) * np.exp(-t * 30)
    x += _lp(rng.normal(0, 1, len(t)), 2400) * np.exp(-t * 18) * 0.8
    x += np.sin(2 * np.pi * 60 * t) * np.exp(-t * 14) * 0.7
    return x / (np.abs(x).max() + 1e-9)


def snd_boing(f=210, dur=0.55):
    t = np.arange(int(dur * SR)) / SR
    fr = f * (1 + 0.6 * np.exp(-t * 9)) * (1 + 0.07 * np.sin(2 * np.pi * 15 * t) * np.exp(-t * 3))
    x = np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-t * 5)
    return x * _env(len(t), 0.004, 0.05)


def snd_note(f, dur=1.1):
    """Marimba douce."""
    t = np.arange(int(dur * SR)) / SR
    x = (np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 6)
         + 0.4 * np.sin(2 * np.pi * 4.02 * f * t) * np.exp(-t * 40)) * np.exp(-t * 3.2)
    return x * _env(len(t), 0.002, 0.08)


def snd_shatter(rng, freqs):
    out = np.zeros(int(1.6 * SR))
    for i, f in enumerate(freqs):
        _add(out, i * 0.045, snd_note(f * 2, 1.4), 0.6)
    t = np.arange(int(0.5 * SR)) / SR
    sh = _hp(rng.normal(0, 1, len(t)), 5000) * np.exp(-t * 9)
    _add(out, 0, sh, 0.35)
    return out / (np.abs(out).max() + 1e-9)


def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12)


# ============================== base ==============================
class Scene:
    name = "base"
    prewarm_s = 2.0

    def __init__(self, w=1080, h=960, seed=0, scale=1.0):
        self.w, self.h, self.s = w, h, scale
        self.rng = np.random.default_rng(seed)
        self.t = 0.0
        self.t0 = 0.0
        self.events = []

    def ev(self, kind, **kw):
        self.events.append((self.t, kind, kw))

    def prewarm(self, seconds, fps=30):
        for _ in range(int(seconds * fps)):
            self.step(1 / fps)
        self.t0 = self.t
        self.events = []

    def layer(self):
        surf = skia.Surface(int(round(self.w * self.s)), int(round(self.h * self.s)))
        surf.getCanvas().scale(self.s, self.s)
        return surf

    def blit(self, c, surf, alpha=255):
        img = surf.makeImageSnapshot()
        c.save()
        c.scale(1 / self.s, 1 / self.s)
        p = skia.Paint(AntiAlias=True)
        p.setAlphaf(alpha / 255)
        c.drawImage(img, 0, 0, skia.SamplingOptions(), p)
        c.restore()

    def audio(self, dur):
        buf = np.zeros(int(dur * SR) + SR)
        rng = np.random.default_rng(99)
        for t, kind, kw in self.events:
            self.sound(buf, t - self.t0, kind, kw, rng)
        return buf[:int(dur * SR)]

    def sound(self, buf, t, kind, kw, rng):
        pass


# ============================== SABLE ==============================
SAND_PALETTES = [
    ["#ff8fab", "#ffc2d1", "#ffe08a", "#b9f2a1", "#8fdcff", "#b8a9ff"],
    ["#ff6b6b", "#ffa94d", "#ffd43b", "#69db7c", "#4dabf7", "#9775fa"],
    ["#f7a8c4", "#fde2ff", "#fff3b0", "#bde0fe", "#9ec5ff", "#cdb4db", "#ffafcc"],
    ["#2ec4b6", "#a8f0e8", "#ffbf69", "#ff9f1c", "#ffc6d9", "#d0a8ff"],
    ["#ffadad", "#ffd6a5", "#fdffb6", "#caffbf", "#9bf6ff", "#a0c4ff", "#bdb2ff"],
    ["#ff4d8d", "#ff9ec4", "#ffd1e3", "#c77dff", "#7b9cff", "#72efdd"],
]
SAND_BGS = [  # mur haut, mur bas, table haut, table bas
    ("#fdf0f6", "#f6dbe8", "#efe0d4", "#dcc7b5"),
    ("#eef4ff", "#d9e4fb", "#ece6df", "#d6cbbf"),
    ("#fff6e8", "#f6e2c6", "#e9ddd0", "#d2c1b0"),
    ("#f1fbf4", "#d7efe0", "#ebe3da", "#d4c6b8"),
]


class Sable(Scene):
    name = "sable"
    prewarm_s = 3.0

    def __init__(self, w=1080, h=960, seed=0, scale=1.0):
        super().__init__(w, h, seed, scale)
        self.floor = h * 0.86
        self.D = np.array([70.0, -44.0])
        self.bx = 58.0
        self.grain = grain_image(self.rng)
        self.pile_surf = self.layer()
        self.pile = np.zeros(int(w) + 8)
        self.parts = []          # grains : [x, y, vx, vy, r, couleur, type]
        self.pieces = []         # morceaux de tranche texturés
        self.falling = []
        self.pile_fade = 1.0
        self.new_block(first=True)

    # ---------- bloc ----------
    def new_block(self, first=False):
        r = self.rng
        self.pal = [rgb(c) for c in SAND_PALETTES[int(r.integers(len(SAND_PALETTES)))]]
        r.shuffle(self.pal)
        self.bg = [rgb(c) for c in SAND_BGS[int(r.integers(len(SAND_BGS)))]]
        self.bw = 640.0
        self.bh = float(round(self.h * 0.53))
        self.top = self.floor - self.bh
        self.xr = self.bw
        nl = len(self.pal)
        wts = r.uniform(0.7, 1.4, nl)
        cum = np.concatenate([[0], np.cumsum(wts) / wts.sum()]) * self.bh
        xs = np.arange(int(self.bw) + 1)
        self.bounds = np.zeros((nl + 1, len(xs)))
        self.bounds[nl] = self.bh
        for k in range(1, nl):
            amp, per, ph = r.uniform(4, 13), r.uniform(150, 340), r.uniform(0, 2 * np.pi)
            self.bounds[k] = cum[k] + amp * np.sin(2 * np.pi * xs / per + ph)
        for k in range(1, nl):
            self.bounds[k] = np.clip(self.bounds[k], self.bounds[k - 1] + 8, self.bh - 8 * (nl - k))
        s = self.s
        W, H = int(round(self.bw * s)), int(round(self.bh * s))
        xx = np.minimum((np.arange(W) / s).astype(int), len(xs) - 1)
        Y = (np.arange(H) / s)[:, None]
        idx = np.zeros((H, W), int)
        for k in range(1, nl):
            idx += (Y > self.bounds[k][xx][None, :])
        col = np.array(self.pal)[idx]
        g = r.normal(0, 1, (H, W))
        g = (g + np.roll(g, 1, 0) + np.roll(g, 1, 1)) / 3
        col *= (1 + 0.08 * g)[..., None]
        spk = r.random((H, W))
        col[spk < 0.03] *= 0.85
        col[spk > 0.97] = col[spk > 0.97] * 0.78 + 255 * 0.22
        col = np.clip(col * np.linspace(1.03, 0.92, H)[:, None, None], 0, 255).astype(np.uint8)
        rgba = np.dstack([col, np.full((H, W), 255, np.uint8)])
        self.tex = skia.Image.fromarray(np.ascontiguousarray(rgba), colorType=skia.kRGBA_8888_ColorType)
        self.idx_small = np.zeros((int(self.bh) + 1, len(xs)), np.uint8)
        Ys = np.arange(int(self.bh) + 1)[:, None]
        for k in range(1, nl):
            self.idx_small += (Ys > self.bounds[k][None, :]).astype(np.uint8)
        self.phase = "idle" if first else "drop"
        self.drop_y, self.drop_v, self.land_t = (0.0 if first else -self.h * 0.95), 0.0, 1e9
        self.cut_t = 0.0
        self.cut_sent = self.slice_sent = False
        self.xc = self.xr
        self.knife_x = self.bx + self.xr - 22
        self.knife_y = self.top - 110

    def layer_at(self, lx, ly):
        lx = int(np.clip(lx, 0, self.idx_small.shape[1] - 1))
        ly = int(np.clip(ly, 0, self.idx_small.shape[0] - 1))
        return self.pal[self.idx_small[ly, lx]]

    def surface_y(self, x):
        return self.floor - self.pile[int(np.clip(x, 0, len(self.pile) - 1))]

    # ---------- simulation ----------
    def step(self, dt):
        self.t += dt
        if self.phase == "drop":
            if self.drop_y < 0:
                self.drop_v += 5200 * dt
                self.drop_y = min(self.drop_y + self.drop_v * dt, 0.0)
                if self.drop_y >= 0:
                    self.ev("thud", f=55, vol=1.0)
                    self.land_t = self.t
            elif self.t - self.land_t > 0.4:
                self.phase = "idle"
            self.pile_fade = min(self.pile_fade + dt / 0.45, 1.0)
            if self.pile_fade >= 1.0 and self.pile.any():
                self.pile_surf.getCanvas().clear(skia.ColorTRANSPARENT)
                self.pile[:] = 0
        elif self.phase == "idle":
            self.th = float(self.rng.uniform(20, 30))
            self.xc = self.xr - self.th
            if self.xc < 30:
                self.finish_block()
            else:
                self.phase, self.cut_t = "cut", 0.0
                self.period = float(self.rng.uniform(1.05, 1.3))
                self.kx0 = self.knife_x
        elif self.phase == "cut":
            self.cut_t += dt
            self.update_knife()
        self.update_falling(dt)
        self.update_pieces(dt)
        self.update_parts(dt)

    def update_knife(self):
        tau = self.cut_t
        raised = self.top - 110
        t1, t2, t3, t4 = 0.14, 0.70, 0.78, 1.02
        if tau < t1:
            self.knife_x = self.kx0 + (self.bx + self.xc - self.kx0) * ease_io(tau / t1)
            self.knife_y = raised
        elif tau < t2:
            if not self.cut_sent:
                self.ev("cut", dur=t2 - t1)
                self.cut_sent = True
            u = (tau - t1) / (t2 - t1)
            self.knife_y = raised + (self.floor - raised) * (0.45 * u + 0.55 * ease_io(u))
            if self.knife_y > self.top:
                for _ in range(np.random.poisson(110 * (1 / 60))):
                    d = self.rng.uniform(0, 1)
                    self.parts.append([self.bx + self.xc + 3 + self.D[0] * d, self.top + self.D[1] * d,
                                       self.rng.uniform(20, 200), self.rng.uniform(-320, -90),
                                       self.rng.uniform(1.3, 2.6), self.pal[0] * self.rng.uniform(0.9, 1.05), 1])
        elif tau < t3:
            self.knife_y = self.floor
            self.knife_x = self.bx + self.xc + 5 * ease_out((tau - t2) / (t3 - t2))
            if not self.slice_sent:
                self.falling.append({"xa": self.xc, "xb": self.xr, "th": 0.0, "w": 0.8,
                                     "px": self.bx + self.xr, "py": self.floor})
                self.xr = self.xc
                self.slice_sent = True
        elif tau < t4:
            self.knife_y = self.floor + (raised - self.floor) * ease_out((tau - t3) / (t4 - t3))
        else:
            self.knife_y = raised
        if tau >= self.period:
            self.phase = "idle"
            self.cut_sent = self.slice_sent = False

    def finish_block(self):
        for _ in range(int(self.xr * self.bh / 70)):
            lx, ly = self.rng.uniform(0, self.xr), self.rng.uniform(0, self.bh)
            self.parts.append([self.bx + lx, self.top + ly, self.rng.uniform(-80, 120), self.rng.uniform(-160, 0),
                               self.rng.uniform(2, 3.6), self.layer_at(lx, ly), 2])
        self.ev("crumble", n=1.0)
        self.pile_fade = 0.0
        self.new_block()

    def slice_poly(self, f):
        wdt = f["xb"] - f["xa"]
        loc = np.array([[-wdt, -self.bh], [0, -self.bh], [0, 0], [-wdt, 0]], float)
        c, s = math.cos(f["th"]), math.sin(f["th"])
        return loc @ np.array([[c, s], [-s, c]]) + np.array([f["px"], f["py"]])

    def update_falling(self, dt):
        keep = []
        for f in self.falling:
            f["w"] += 3 * 4300 / (2 * self.bh) * math.sin(f["th"] + 0.05) * dt
            f["th"] += f["w"] * dt
            pts = self.slice_poly(f)
            hit = f["th"] > 1.5 or (f["th"] > 0.15 and any(p[1] >= self.surface_y(p[0]) - 1 for p in pts[:2]))
            if hit:
                self.crumble(f)
            else:
                keep.append(f)
        self.falling = keep

    def crumble(self, f):
        """La tranche percute la pile et se casse en morceaux texturés + quelques grains."""
        wdt = f["xb"] - f["xa"]
        c, s = math.cos(f["th"]), math.sin(f["th"])
        y = 0.0
        while y < self.bh - 1:
            L = min(float(self.rng.uniform(70, 150)), self.bh - y)
            if self.bh - y - L < 40:
                L = self.bh - y
            lx, ly = -wdt / 2, -(y + L / 2)
            x = f["px"] + lx * c - ly * s
            yy = f["py"] + lx * s + ly * c
            rx, ry = x - f["px"], yy - f["py"]
            self.pieces.append({"ya": self.bh - y - L, "yb": self.bh - y, "xa": f["xa"], "xb": f["xb"],
                                "x": x, "y": yy, "a": f["th"],
                                "vx": -f["w"] * ry * 0.3 + self.rng.normal(0, 70),
                                "vy": f["w"] * rx * 0.3 + self.rng.normal(-60, 60),
                                "w": f["w"] * 0.5 + self.rng.normal(0, 3)})
            y += L
        for _ in range(int(wdt * self.bh / 220)):
            u, v = self.rng.uniform(0, 1), self.rng.uniform(0, 1)
            lx, ly = -wdt * u, -self.bh * v
            self.parts.append([f["px"] + lx * c - ly * s, f["py"] + lx * s + ly * c,
                               self.rng.normal(40, 90), self.rng.normal(-160, 90), self.rng.uniform(1.4, 2.8),
                               self.layer_at(f["xa"] + wdt * (1 - u), self.bh * (1 - v)), 0])
        self.ev("crumble", n=0.8)

    def update_pieces(self, dt):
        keep = []
        bx1 = self.bx + self.xr
        for p in self.pieces:
            p["vy"] += 2600 * dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["a"] += p["w"] * dt
            hw, hh = (p["xb"] - p["xa"]) / 2, (p["yb"] - p["ya"]) / 2
            ca, sa = abs(math.cos(p["a"])), abs(math.sin(p["a"]))
            ex, ey = hw * ca + hh * sa, hw * sa + hh * ca
            if p["x"] > self.w + 80:
                continue
            lo, hi = int(max(p["x"] - ex, 0)), int(min(p["x"] + ex, len(self.pile) - 1)) + 1
            base = float(self.pile[lo:hi].max()) if hi > lo else 0.0
            if p["y"] + ey < self.floor - base:
                keep.append(p)
                continue
            # posé : on le couche à plat (léger angle), il glisse si la pente est trop forte
            a = math.pi / 2 + self.rng.normal(0, 0.1)          # toujours couché à plat, côté long au sol
            ca, sa = abs(math.cos(a)), abs(math.sin(a))
            ex, ey = hw * ca + hh * sa, hw * sa + hh * ca
            x = max(p["x"], bx1 + ex + 2)
            if x - ex > self.w - 4:
                continue
            npile = len(self.pile)
            cap = self.bh * 0.42                               # la pile ne monte pas au-dessus de ~40 % du bloc
            for _ in range(24):
                lo = int(np.clip(x - ex, 0, npile - 2))
                hi = int(np.clip(x + ex, lo + 1, npile - 1)) + 1
                base = float(np.percentile(self.pile[lo:hi], 60)) if hi > lo else 0.0
                hl = self.pile[max(lo - 6, 0)]
                hr = self.pile[min(hi + 6, len(self.pile) - 1)]
                if base - min(hl, hr) <= ey * 0.7 and base < cap:
                    break
                nx = x - ex * 0.6 if (hl < hr and x - ex * 1.6 > bx1) else x + ex * 0.6
                if nx - ex < bx1 + 2 or nx > self.w + 60:
                    break
                x = nx
            y = self.floor - base - ey
            pc = self.pile_surf.getCanvas()
            pc.save()
            pc.translate(float(x), float(y))
            pc.rotate(math.degrees(a))
            pc.drawRect(skia.Rect(-hw + 1.5, -hh + 2.5, hw + 1.5, hh + 2.5),
                        skia.Paint(Color=C((40, 25, 30), 60), AntiAlias=True, MaskFilter=blur(2)))
            s = self.s
            pc.drawImageRect(self.tex, skia.Rect(p["xa"] * s, p["ya"] * s, p["xb"] * s, p["yb"] * s),
                             skia.Rect(-hw, -hh, hw, hh), skia.SamplingOptions(skia.FilterMode.kLinear))
            pc.restore()
            self.pile[lo:hi] = np.maximum(self.pile[lo:hi], base + 2 * ey * 0.55)
        self.pieces = keep

    def update_parts(self, dt):
        alive = []
        pc = self.pile_surf.getCanvas()
        bx1 = self.bx + self.xr
        pp = skia.Paint(AntiAlias=True)
        for p in self.parts:
            p[3] += 2600 * dt
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            x, y, rr = p[0], p[1], p[4]
            if p[6] == 1 and self.phase != "drop" and self.bx - 2 <= x <= bx1 + 2 and y >= self.top - 1:
                continue
            if x < -20 or x > self.w + 20:
                continue
            if y + rr >= self.surface_y(x):
                xi = int(np.clip(x, 0, len(self.pile) - 4))
                if xi <= bx1 and self.phase != "drop":
                    xi = int(bx1 + rr + 1)
                yy = self.floor - self.pile[xi] - rr * 0.5
                pp.setColor(C(p[5] * self.rng.uniform(0.9, 1.06)))
                pc.drawCircle(float(xi + self.rng.uniform(-1, 1)), float(yy), float(rr), pp)
                ri = int(rr * 1.5) + 1
                lo, hi = max(xi - ri, 0), min(xi + ri + 1, len(self.pile))
                dx = (np.arange(lo, hi) - xi) / ri
                self.pile[lo:hi] += np.clip(1 - dx * dx, 0, 1) * rr * 0.25
                continue
            alive.append(p)
        self.parts = alive

    # ---------- dessin ----------
    def draw(self, c):
        w, h, fl = self.w, self.h, self.floor
        wt, wb, tt, tb = self.bg
        c.drawRect(skia.Rect(0, 0, w, fl), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, 0), (0, fl)], [C(wt), C(wb)])))
        c.drawRect(skia.Rect(0, fl - 80, w, h), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, fl - 80), (0, h)], [C(tt), C(tb)])))
        c.drawRect(skia.Rect(0, fl - 82, w, fl - 78), skia.Paint(Color=C(light(tt, 0.45), 170)))
        oy = self.drop_y if self.phase == "drop" else 0.0
        c.drawOval(skia.Rect(self.bx - 16, fl - 18, self.bx + self.xr + 80, fl + 12),
                   skia.Paint(Color=C((40, 25, 30), 70), AntiAlias=True, MaskFilter=blur(14)))
        c.save()
        c.translate(0, oy)
        if self.phase == "drop" and self.drop_y >= 0:
            k = self.t - self.land_t
            sq = 1 - 0.06 * math.exp(-k * 9) * math.cos(k * 38)
            c.translate(0, fl)
            c.scale(1 + (1 - sq) * 0.5, sq)
            c.translate(0, -fl)
        cutting = self.phase == "cut" and self.cut_t >= 0.14 and not self.slice_sent
        self.draw_block(c, 0, self.xc if cutting else self.xr, right_face=not cutting)
        c.restore()
        if self.pile.any() or self.pile_fade < 1:
            self.blit(c, self.pile_surf, int(255 * (1 - self.pile_fade)) if self.phase == "drop" else 255)
        if self.phase != "drop":
            self.draw_knife(c)
        if cutting:
            self.draw_block(c, self.xc, self.xr, right_face=True)
        for f in self.falling:
            self.draw_slice(c, f)
        s = self.s
        for p in self.pieces:
            hw, hh = (p["xb"] - p["xa"]) / 2, (p["yb"] - p["ya"]) / 2
            c.save()
            c.translate(float(p["x"]), float(p["y"]))
            c.rotate(math.degrees(p["a"]))
            c.drawImageRect(self.tex, skia.Rect(p["xa"] * s, p["ya"] * s, p["xb"] * s, p["yb"] * s),
                            skia.Rect(-hw, -hh, hw, hh), skia.SamplingOptions(skia.FilterMode.kLinear))
            c.restore()
        pp = skia.Paint(AntiAlias=True)
        for p in self.parts:
            pp.setColor(C(p[5]))
            c.drawCircle(float(p[0]), float(p[1]), float(p[4]), pp)

    def faces_paint(self, path, col, c, k=0.0):
        c.drawPath(path, skia.Paint(Color=C(light(col, k)), AntiAlias=True))
        gp = skia.Paint(AntiAlias=True, Shader=self.grain.makeShader(skia.TileMode.kRepeat, skia.TileMode.kRepeat,
                                                                     skia.SamplingOptions()))
        gp.setBlendMode(skia.BlendMode.kOverlay)
        gp.setAlphaf(0.35)
        c.drawPath(path, gp)

    def band_faces(self, c, lx, xs, k=-0.1, fresh=False):
        D = self.D
        lxi = int(np.clip(lx, 0, self.bounds.shape[1] - 1))
        for i in range(len(self.pal)):
            y0, y1 = self.top + self.bounds[i][lxi], self.top + self.bounds[i + 1][lxi]
            self.faces_paint(poly([(xs, y0), (xs + D[0], y0 + D[1]), (xs + D[0], y1 + D[1]), (xs, y1)]),
                             self.pal[i], c, k)
        if fresh:
            y0, y1 = self.top, self.floor
            gl = skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
                [(xs, y0), (xs + D[0], y1)], [C((255, 255, 255), 80), C((255, 255, 255), 0)]))
            c.drawPath(poly([(xs, y0), (xs + D[0], y0 + D[1]), (xs + D[0], y1 + D[1]), (xs, y1)]), gl)

    def draw_block(self, c, xa, xb, right_face=True):
        if xb - xa < 0.5:
            return
        X0, X1, D = self.bx + xa, self.bx + xb, self.D
        self.faces_paint(poly([(X0, self.top), (X1, self.top), (X1 + D[0], self.top + D[1]),
                               (X0 + D[0], self.top + D[1])]), self.pal[0], c, 0.14)
        if right_face:
            self.band_faces(c, xb, X1, -0.1, fresh=xb < self.bw - 1)
        s = self.s
        c.drawImageRect(self.tex, skia.Rect(xa * s, 0, xb * s, self.bh * s), skia.Rect(X0, self.top, X1, self.floor),
                        skia.SamplingOptions(skia.FilterMode.kLinear))
        c.drawRect(skia.Rect(X0, self.top, X1, self.top + 2.5), skia.Paint(Color=C((255, 255, 255), 80)))

    def draw_slice(self, c, f):
        P = self.slice_poly(f)          # 0 haut-gauche, 1 haut-droit, 2 bas-droit (pivot), 3 bas-gauche
        D = self.D
        for (i, j), kind in {(0, 1): "top", (1, 2): "right", (2, 3): "bottom", (3, 0): "left"}.items():
            a, b = P[i], P[j]
            e = b - a
            if np.array([e[1], -e[0]]) @ D <= 0:
                continue
            if kind in ("top", "bottom"):
                self.faces_paint(poly([a, b, b + D, a + D]), self.pal[0] if kind == "top" else self.pal[-1], c,
                                 0.12 if kind == "top" else -0.15)
            else:
                lxi = int(np.clip(f["xb"] if kind == "right" else f["xa"], 0, self.bounds.shape[1] - 1))
                tp, bp = (a, b) if kind == "right" else (b, a)
                for k in range(len(self.pal)):
                    q0 = tp + (bp - tp) * self.bounds[k][lxi] / self.bh
                    q1 = tp + (bp - tp) * self.bounds[k + 1][lxi] / self.bh
                    self.faces_paint(poly([q0, q1, q1 + D, q0 + D]), self.pal[k], c, -0.1)
        c.save()
        c.translate(f["px"], f["py"])
        c.rotate(math.degrees(f["th"]))
        wdt, s = f["xb"] - f["xa"], self.s
        c.drawImageRect(self.tex, skia.Rect(f["xa"] * s, 0, f["xb"] * s, self.bh * s),
                        skia.Rect(-wdt, -self.bh, 0, 0), skia.SamplingOptions(skia.FilterMode.kLinear))
        c.restore()

    def draw_knife(self, c):
        """Lame plate (vue de biais) : acier brossé, biseau clair, fil brillant, manche noir en haut."""
        x, yb = self.knife_x, self.knife_y
        D = self.D * 2.3
        L = 1000
        blade = poly([(x, yb), (x + D[0], yb + D[1]), (x + D[0], yb + D[1] - L), (x, yb - L)])
        c.drawPath(blade, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
            [(x, yb - 380), (x, yb)], [C((128, 136, 148)), C((206, 212, 220)), C((236, 240, 245))], [0, 0.6, 1])))
        c.save()
        c.clipPath(blade, doAntiAlias=True)
        c.drawPaint(skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(x, yb - 300), (x + D[0], yb + D[1] - 120)],
            [C((255, 255, 255), 0), C((255, 255, 255), 120), C((255, 255, 255), 0)], [0.35, 0.5, 0.65])))
        c.drawPath(poly([(x, yb), (x + D[0], yb + D[1]), (x + D[0], yb + D[1] - 22), (x, yb - 22)]),
                   skia.Paint(Color=C((248, 250, 252), 220), AntiAlias=True))
        c.restore()
        c.drawLine(x, yb, x + D[0], yb + D[1], skia.Paint(Color=C((255, 255, 255)), StrokeWidth=2.5, AntiAlias=True))
        c.drawLine(x, yb - L, x, yb, skia.Paint(Color=C((95, 102, 115), 220), StrokeWidth=2, AntiAlias=True))
        hy = yb - 430
        c.drawPath(poly([(x - 6, hy), (x + D[0] + 6, hy + D[1]), (x + D[0] + 6, hy + D[1] - 600), (x - 6, hy - 600)]),
                   skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
                       [(x, 0), (x + D[0], 0)], [C((40, 40, 46)), C((78, 78, 88)), C((28, 28, 32))], [0, 0.4, 1])))

    # ---------- son ----------
    def sound(self, buf, t, kind, kw, rng):
        if kind == "cut":
            _add(buf, t, snd_crunch(rng, kw["dur"]), 0.55)
        elif kind == "crumble":
            n = int(0.35 * SR)
            _add(buf, t, snd_crunch(rng, 0.35, 900) * np.exp(-np.arange(n) / SR * 7), 0.45 * kw["n"] + 0.2)
            _add(buf, t, snd_thud(rng, 62, 0.15), 0.4)
        elif kind == "thud":
            _add(buf, t, snd_thud(rng, kw.get("f", 60), 0.25), kw.get("vol", 0.8))


# ============================== SQUISHY ==============================
JELLY_COLORS = ["#ff7eb6", "#7ee0ff", "#b78cff", "#7dffb0", "#ffb86b", "#ff6b81", "#ffe66d", "#8fa8ff"]
JELLY_BGS = [("#fff1f7", "#ffd9ea", "#f5e6ee", "#e8cfdb"), ("#eefaff", "#d4eefc", "#e3eef5", "#c9dbe6"),
             ("#f6f0ff", "#e4d8ff", "#ece6f6", "#d6cbe8"), ("#fffbea", "#ffefc2", "#f3ecdc", "#e2d6bd")]


def rest_shape(kind, R, n):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    if kind == "heart":
        x = 16 * np.sin(t) ** 3
        y = -(13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
        pts = np.stack([x, y], 1)
        pts = pts / (np.abs(pts).max(0).mean()) * R * 0.98
    elif kind == "square":
        x = np.sign(np.cos(t)) * np.abs(np.cos(t)) ** 0.5
        y = np.sign(np.sin(t)) * np.abs(np.sin(t)) ** 0.5
        pts = np.stack([x, y], 1) * R * 0.9
    elif kind == "mochi":
        pts = np.stack([np.cos(t) * 1.22, np.sin(t) * 0.8], 1) * R
    else:
        pts = np.stack([np.cos(t), np.sin(t)], 1) * R
    pts -= pts.mean(0)
    return pts


def area(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)


class Squishy(Scene):
    name = "squishy"
    prewarm_s = 1.2

    def __init__(self, w=1080, h=960, seed=0, scale=1.0):
        super().__init__(w, h, seed, scale)
        self.floor = h * 0.88
        self.R = 235.0
        self.N = 48
        self.stain = self.layer()
        self.drops = []
        self.plate_y = -40.0
        self.plate_v = 0.0
        self.cycle = 0
        self.cyc_t = 0.0
        self.contact = False
        self.burst_at = None
        self.alive = False
        self.shapes = ["circle", "heart", "mochi", "square"]
        self.bg = [rgb(c) for c in JELLY_BGS[int(self.rng.integers(len(JELLY_BGS)))]]
        self.spawn(first=True)

    def spawn(self, first=False):
        r = self.rng
        self.kind = self.shapes[(self.cycle // 4) % len(self.shapes)] if not first else "circle"
        self.col = rgb(JELLY_COLORS[int(r.integers(len(JELLY_COLORS)))])
        self.Q = rest_shape(self.kind, self.R, self.N)
        self.A0 = area(self.Q)
        ymax = self.Q[:, 1].max()
        c0 = np.array([self.w / 2, self.floor - ymax - (0 if first else self.h * 0.9)])
        self.P = self.Q + c0
        self.V = np.zeros_like(self.P)
        self.alive = True
        self.landed = first
        self.rest_w = np.ptp(self.Q[:, 0])
        self.rest_h = np.ptp(self.Q[:, 1])
        self.theta = 0.0

    def plate_target(self, tau):
        """Hauteur du bas de la presse selon la phase du cycle (3 s)."""
        up = 40.0 - 120
        pop = (self.cycle % 4) == 3
        gap = 2 * self.R * (0.1 if pop else self.press_k)
        lo = self.floor - gap
        if tau < 0.55:
            return up + (lo - up) * ease_io(tau / 0.55)
        if tau < 1.0:
            return lo + 6 * math.sin((tau - 0.55) * 14) * (0 if pop else 1)
        if tau < 1.4:
            return lo + (up - lo) * ease_out((tau - 1.0) / 0.4)
        return up

    def step(self, dt):
        self.t += dt
        if not hasattr(self, "press_k"):
            self.press_k = float(self.rng.uniform(0.34, 0.5))
        self.cyc_t += dt
        if self.cyc_t >= 2.4:
            self.cyc_t -= 2.4
            self.cycle += 1
            self.press_k = float(self.rng.uniform(0.32, 0.52))
            if not self.alive:
                self.spawn()
        newy = self.plate_target(self.cyc_t)
        self.plate_v = (newy - self.plate_y) / max(dt, 1e-6)
        self.plate_y = newy
        if self.alive:
            sub = 6
            for _ in range(sub):
                self.substep(dt / sub)
            top = self.P[:, 1].min()
            touching = self.plate_y >= top - 1.5
            if touching and not self.contact and self.plate_v > 0:
                self.ev("squelch", dur=0.6, b=1.0)
            if not touching and self.contact and self.plate_v < 0:
                self.ev("release")
            self.contact = touching
            if (self.cycle % 4) == 3 and np.ptp(self.P[:, 1]) < 2 * self.R * 0.24:
                self.burst()
        self.update_drops(dt)

    def substep(self, dt):
        P, V, Q = self.P, self.V, self.Q
        prev = P.copy()
        V[:, 1] += 2600 * dt
        P += V * dt
        for _ in range(2):
            c = P.mean(0)
            d = P - c
            a = np.sum(d[:, 0] * Q[:, 0] + d[:, 1] * Q[:, 1])
            b = np.sum(d[:, 1] * Q[:, 0] - d[:, 0] * Q[:, 1])
            th = math.atan2(b, a)
            cs, sn = math.cos(th), math.sin(th)
            G = Q @ np.array([[cs, sn], [-sn, cs]]) + c
            P += 0.11 * (G - P)
            self.theta = th
            A = area(P)
            gx = 0.5 * (np.roll(P[:, 1], -1) - np.roll(P[:, 1], 1))
            gy = 0.5 * (np.roll(P[:, 0], 1) - np.roll(P[:, 0], -1))
            den = np.sum(gx * gx + gy * gy) + 1e-9
            lam = -(A - self.A0) / den
            P[:, 0] += 0.9 * lam * gx
            P[:, 1] += 0.9 * lam * gy
        fl = P[:, 1] > self.floor
        if fl.any():
            P[fl, 1] = self.floor
            P[fl, 0] = prev[fl, 0] + (P[fl, 0] - prev[fl, 0]) * 0.55
            if not self.landed:
                self.landed = True
                self.ev("boing")
        pl = P[:, 1] < self.plate_y
        if pl.any() and self.plate_y > -10:
            P[pl, 1] = self.plate_y
        P[:, 0] = np.clip(P[:, 0], 6, self.w - 6)
        V = (P - prev) / dt
        vcm = V.mean(0)
        rel = (V - vcm) * 0.994
        sp = np.hypot(rel[:, 0], rel[:, 1])[:, None]
        rel = np.where(sp > 1800, rel * 1800 / np.maximum(sp, 1e-6), rel)
        if vcm[1] < 0 and P[:, 1].max() > self.floor - 6:   # ne décolle pas du sol en se relâchant
            vcm[1] *= 0.35
        vcm[0] *= 0.99
        self.V = rel + vcm
        self.P = P

    def burst(self):
        self.alive = False
        self.contact = False
        c = self.P.mean(0)
        for _ in range(240):
            a = self.rng.uniform(-math.pi, 0)
            sp = self.rng.uniform(300, 1500)
            x, y = c[0] + self.rng.normal(0, 70), self.floor - self.rng.uniform(5, 50)
            self.drops.append([x, y, math.cos(a) * sp * 1.3, math.sin(a) * sp * 0.9 - 250,
                               self.rng.uniform(5, 19), 1.0])
        self.flash = 1.0
        sc = self.stain.getCanvas()
        sc.drawOval(skia.Rect(c[0] - 330, self.floor - 26, c[0] + 330, self.floor + 26),
                    skia.Paint(Color=C(self.col, 150), AntiAlias=True, MaskFilter=blur(3)))
        self.ev("pop")

    def update_drops(self, dt):
        keep = []
        sc = self.stain.getCanvas()
        for d in self.drops:
            d[3] += 2600 * dt
            d[0] += d[2] * dt
            d[1] += d[3] * dt
            if d[1] >= self.floor and d[3] > 0:
                r = d[4]
                sc.drawOval(skia.Rect(d[0] - r * 1.8, self.floor - r * 0.45, d[0] + r * 1.8, self.floor + r * 0.45),
                            skia.Paint(Color=C(self.col, 170), AntiAlias=True))
                continue
            if -50 < d[0] < self.w + 50 and d[1] < self.h + 50:
                keep.append(d)
        self.drops = keep

    def draw(self, c):
        w, h, fl = self.w, self.h, self.floor
        wt, wb, tt, tb = self.bg
        c.drawRect(skia.Rect(0, 0, w, fl), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, 0), (0, fl)], [C(wt), C(wb)])))
        c.drawRect(skia.Rect(0, fl - 60, w, h), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, fl - 60), (0, h)], [C(tt), C(tb)])))
        c.drawRect(skia.Rect(0, fl - 62, w, fl - 58), skia.Paint(Color=C(light(tt, 0.5), 170)))
        # taches qui sèchent doucement
        a = 255 if self.alive or self.drops else 255
        self.blit(c, self.stain, a)
        if self.cyc_t > 1.8 and self.alive:
            self.stain.getCanvas().drawPaint(skia.Paint(Color=skia.Color(0, 0, 0, 10),
                                                        BlendMode=skia.BlendMode.kDstOut))
        if self.alive:
            self.draw_jelly(c)
        dp = skia.Paint(AntiAlias=True)
        for d in self.drops:
            dp.setColor(C(self.col))
            c.drawCircle(float(d[0]), float(d[1]), float(d[4]), dp)
            dp.setColor(C((255, 255, 255), 170))
            c.drawCircle(float(d[0] - d[4] * 0.3), float(d[1] - d[4] * 0.35), float(d[4] * 0.28), dp)
        self.draw_press(c)
        fl_ = getattr(self, "flash", 0.0)
        if fl_ > 0:
            c.drawRect(skia.Rect(0, 0, w, h), skia.Paint(Color=C((255, 255, 255), 180 * fl_)))
            self.flash = max(fl_ - 0.12, 0.0)

    def draw_jelly(self, c):
        P = self.P
        cen = P.mean(0)
        R = self.R
        cs, sn = math.cos(-self.theta), math.sin(-self.theta)
        loc = (P - cen) @ np.array([[cs, -sn], [sn, cs]]).T
        sx = max(np.ptp(loc[:, 0]) / self.rest_w, 0.3)
        sy = max(np.ptp(loc[:, 1]) / self.rest_h, 0.2)
        bw = np.ptp(P[:, 0])
        hgt = self.floor - P[:, 1].max()
        sa = int(np.clip(90 - hgt * 0.25, 10, 90))
        c.drawOval(skia.Rect(cen[0] - bw * 0.55, self.floor - 16, cen[0] + bw * 0.55, self.floor + 14),
                   skia.Paint(Color=C((60, 30, 50), sa), AntiAlias=True, MaskFilter=blur(12)))
        c.drawOval(skia.Rect(cen[0] - bw * 0.42, self.floor - 10, cen[0] + bw * 0.42, self.floor + 18),
                   skia.Paint(Color=C(light(self.col, 0.3), 90), AntiAlias=True, MaskFilter=blur(16)))
        path = smooth_path(P)
        col = self.col
        g = skia.GradientShader.MakeRadial(
            (float(cen[0] - 0.35 * R * sx), float(cen[1] - 0.45 * R * sy)), float(1.7 * R * max(sx, sy)),
            [C(light(col, 0.6)), C(col), C(light(col, -0.28))], [0.0, 0.5, 1.0])
        c.drawPath(path, skia.Paint(Shader=g, AntiAlias=True))
        c.save()
        c.clipPath(path, doAntiAlias=True)
        c.drawPath(path, skia.Paint(Color=C(light(col, -0.35), 150), Style=skia.Paint.kStroke_Style,
                                    StrokeWidth=26, AntiAlias=True, MaskFilter=blur(10)))
        c.restore()

        def at(ox, oy):
            v = np.array([ox * R * sx, oy * R * sy])
            r = np.array([[math.cos(self.theta), -math.sin(self.theta)],
                          [math.sin(self.theta), math.cos(self.theta)]])
            return cen + r @ v

        c.save()
        hl = at(-0.36, -0.48)
        c.translate(float(hl[0]), float(hl[1]))
        c.rotate(-28 + math.degrees(self.theta))
        c.drawOval(skia.Rect(-0.24 * R * sx, -0.11 * R * sy, 0.24 * R * sx, 0.11 * R * sy),
                   skia.Paint(Color=C((255, 255, 255), 200), AntiAlias=True, MaskFilter=blur(3.5)))
        c.restore()
        d2 = at(-0.08, -0.66)
        c.drawCircle(float(d2[0]), float(d2[1]), float(0.05 * R), skia.Paint(Color=C((255, 255, 255), 220),
                                                                              AntiAlias=True))
        # visage kawaii
        squint = sy < 0.74
        ink = skia.Paint(Color=C((40, 25, 45)), AntiAlias=True)
        for side in (-1, 1):
            e = at(0.3 * side, -0.02)
            if squint:
                st = skia.Paint(Color=C((40, 25, 45)), AntiAlias=True, Style=skia.Paint.kStroke_Style,
                                StrokeWidth=7, StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)
                k = 16
                pth = skia.Path()
                pth.moveTo(float(e[0] - side * k), float(e[1] - k * 0.8))
                pth.lineTo(float(e[0] + side * k * 0.6), float(e[1]))
                pth.lineTo(float(e[0] - side * k), float(e[1] + k * 0.8))
                c.drawPath(pth, st)
            else:
                rx, ry = 0.075 * R * sx ** 0.5, 0.1 * R * sy
                c.drawOval(skia.Rect(float(e[0] - rx), float(e[1] - ry), float(e[0] + rx), float(e[1] + ry)), ink)
                c.drawCircle(float(e[0] - rx * 0.3), float(e[1] - ry * 0.4), float(rx * 0.38),
                             skia.Paint(Color=C((255, 255, 255)), AntiAlias=True))
            b = at(0.5 * side, 0.16)
            c.drawOval(skia.Rect(float(b[0] - 22 * sx), float(b[1] - 11 * sy), float(b[0] + 22 * sx),
                                 float(b[1] + 11 * sy)),
                       skia.Paint(Color=C((255, 120, 150), 110), AntiAlias=True, MaskFilter=blur(4)))
        m = at(0, 0.17)
        if squint:
            c.drawOval(skia.Rect(float(m[0] - 13 * sx), float(m[1] - 15 * sy), float(m[0] + 13 * sx),
                                 float(m[1] + 15 * sy)), ink)
        else:
            st = skia.Paint(Color=C((40, 25, 45)), AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=5.5,
                            StrokeCap=skia.Paint.kRound_Cap)
            pth = skia.Path()
            pth.moveTo(float(m[0] - 14 * sx), float(m[1] - 3))
            pth.quadTo(float(m[0] - 7 * sx), float(m[1] + 8 * sy), float(m[0]), float(m[1] - 1))
            pth.quadTo(float(m[0] + 7 * sx), float(m[1] + 8 * sy), float(m[0] + 14 * sx), float(m[1] - 3))
            c.drawPath(pth, st)

    def draw_press(self, c):
        y = self.plate_y
        cx = self.w / 2
        rod = skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
            [(cx - 48, 0), (cx + 48, 0)], [C((120, 128, 140)), C((236, 240, 246)), C((150, 158, 170)), C((90, 96, 108))],
            [0, 0.35, 0.7, 1]))
        c.drawRect(skia.Rect(cx - 48, -10, cx + 48, y - 54), rod)
        pl = skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
            [(0, y - 60), (0, y)], [C((244, 246, 250)), C((178, 186, 198)), C((110, 116, 128))], [0, 0.55, 1]))
        c.drawRoundRect(skia.Rect(cx - 360, y - 60, cx + 360, y), 12, 12, pl)
        c.drawRect(skia.Rect(cx - 352, y - 57, cx + 352, y - 54), skia.Paint(Color=C((255, 255, 255), 200)))
        c.drawRoundRect(skia.Rect(cx - 70, y - 82, cx + 70, y - 58), 8, 8,
                        skia.Paint(Color=C((96, 102, 114)), AntiAlias=True))

    def sound(self, buf, t, kind, kw, rng):
        if kind == "squelch":
            _add(buf, t, snd_squelch(rng, kw["dur"], kw.get("b", 1.0)), 0.7)
        elif kind == "release":
            _add(buf, t, snd_squelch(rng, 0.28, 1.6), 0.45)
        elif kind == "pop":
            _add(buf, t, snd_pop(rng), 0.9)
        elif kind == "boing":
            _add(buf, t, snd_boing(float(rng.uniform(180, 260))), 0.5)


# ============================== BALLE ==============================
CHORDS = [[57, 60, 64, 67, 69, 72, 76], [53, 57, 60, 65, 69, 72, 77], [48, 55, 60, 64, 67, 72, 76],
          [55, 59, 62, 67, 71, 74, 79]]          # Am7, F, C, G : progression originale, arpèges montants


class Balle(Scene):
    name = "balle"
    prewarm_s = 0.4

    def __init__(self, w=1080, h=960, seed=0, scale=1.0):
        super().__init__(w, h, seed, scale)
        self.cx, self.cy = w / 2, h * 0.5
        self.n_bounce = 0
        self.sparks = []
        self.trail = []
        self.waves = []
        self.new_round(first=True)

    def new_round(self, first=False):
        r = self.rng
        self.base_hue = float(r.uniform(0, 1))
        K = 14
        rmax = min(self.h * 0.47, 440)
        self.rings = []
        for i in range(K):
            rad = 78 + i * (rmax - 78) / (K - 1)
            self.rings.append({"r": rad, "rot": float(r.uniform(0, 2 * np.pi)),
                               "w": (0.55 + 0.07 * i) * (1 if i % 2 == 0 else -1),
                               "gap": math.radians(float(r.uniform(50, 62))),
                               "hue": (self.base_hue + i * 0.055) % 1, "flash": 0.0, "born": self.t + i * 0.05,
                               "alive": True})
        self.cur = 0
        self.ring_t = self.t
        self.ball = np.array([self.cx, self.cy], float)
        a = r.uniform(0, 2 * np.pi)
        self.vel = np.array([math.cos(a), math.sin(a)]) * 520.0
        self.br = 14.0
        self.bhue = self.base_hue
        self.escaped_at = None
        self.trail = []

    def step(self, dt):
        self.t += dt
        for rg in self.rings:
            rg["rot"] += rg["w"] * dt
            rg["flash"] = max(rg["flash"] - dt * 3.5, 0)
        if self.cur < len(self.rings) and self.t - self.ring_t > 2.2:   # rythme : le trou s'élargit doucement
            rg = self.rings[self.cur]
            rg["gap"] = min(rg["gap"] + math.radians(14) * dt, math.radians(150))
        sub = 8
        for _ in range(sub):
            self.substep(dt / sub)
        self.trail.append((self.ball.copy(), self.bhue))
        self.trail = self.trail[-22:]
        for s in self.sparks:
            s[3] += 900 * dt
            s[0] += s[2] * dt
            s[1] += s[3] * dt
            s[5] -= dt / s[6]
        self.sparks = [s for s in self.sparks if s[5] > 0]
        for wv in self.waves:
            wv[1] += dt
        self.waves = [wv for wv in self.waves if wv[1] < 0.6]
        if self.escaped_at is not None and self.t - self.escaped_at > 1.1:
            self.new_round()

    def substep(self, dt):
        self.vel[1] += 1150 * dt
        self.ball += self.vel * dt
        if self.cur >= len(self.rings):
            if self.escaped_at is None:
                self.escaped_at = self.t
            return
        rg = self.rings[self.cur]
        if self.t < rg["born"]:
            return
        d = self.ball - np.array([self.cx, self.cy])
        dist = float(np.hypot(*d))
        R = rg["r"] - 4
        if dist + self.br < R:
            return
        ang = math.atan2(d[1], d[0]) - rg["rot"]
        ang = (ang + math.pi) % (2 * math.pi) - math.pi
        in_gap = abs(ang) < rg["gap"] / 2
        if in_gap:
            if dist - self.br > rg["r"] + 6:
                self.break_ring(self.cur)
                self.cur += 1
                self.ring_t = self.t
            return
        n = d / max(dist, 1e-6)
        self.ball = np.array([self.cx, self.cy]) + n * (R - self.br)
        vn = float(self.vel @ n)
        if vn > 0:
            self.vel -= 2 * vn * n
            tang = np.array([-n[1], n[0]])
            self.vel += tang * rg["w"] * rg["r"] * 0.3
            jit = self.rng.normal(0, 0.16)
            cj, sj = math.cos(jit), math.sin(jit)
            self.vel = np.array([self.vel[0] * cj - self.vel[1] * sj, self.vel[0] * sj + self.vel[1] * cj])
            sp = float(np.hypot(*self.vel))
            sp2 = float(np.clip(sp * 1.02, 680, 1300))
            self.vel *= sp2 / max(sp, 1e-6)
            rg["flash"] = 1.0
            self.bhue = (self.bhue + 0.045) % 1
            chord = CHORDS[(self.n_bounce // 8) % 4]
            pat = [0, 2, 4, 6, 5, 3, 1, 4]
            self.ev("note", m=chord[pat[self.n_bounce % 8]])
            self.n_bounce += 1
            p = self.ball + n * self.br
            for _ in range(7):
                a = math.atan2(-n[1], -n[0]) + self.rng.normal(0, 0.7)
                sp = self.rng.uniform(120, 380)
                self.sparks.append([p[0], p[1], math.cos(a) * sp, math.sin(a) * sp, rg["hue"], 1.0, 0.35, 2.5])

    def break_ring(self, i):
        rg = self.rings[i]
        rg["alive"] = False
        for _ in range(110):
            a = self.rng.uniform(0, 2 * np.pi)
            rel = (a - rg["rot"] + math.pi) % (2 * math.pi) - math.pi
            if abs(rel) < rg["gap"] / 2:
                continue
            x, y = self.cx + math.cos(a) * rg["r"], self.cy + math.sin(a) * rg["r"]
            sp = self.rng.uniform(90, 420)
            self.sparks.append([x, y, math.cos(a) * sp + self.rng.normal(0, 40), math.sin(a) * sp - 120,
                                rg["hue"], 1.0, self.rng.uniform(0.7, 1.3), 4.0])
        self.waves.append([rg["r"], 0.0, rg["hue"]])
        chord = CHORDS[(self.n_bounce // 8) % 4]
        self.ev("break", ms=[chord[0] + 12, chord[2] + 12, chord[4] + 12])

    def draw(self, c):
        w, h = self.w, self.h
        c.drawRect(skia.Rect(0, 0, w, h), skia.Paint(Color=C((7, 7, 14))))
        glow = hsv(self.bhue, 0.8, 0.35)
        c.drawRect(skia.Rect(0, 0, w, h), skia.Paint(Shader=skia.GradientShader.MakeRadial(
            (self.cx, self.cy), h * 0.65, [C(glow, 90), C((7, 7, 14), 0)])))
        for rg in self.rings:
            if not rg["alive"]:
                continue
            age = self.t - rg["born"]
            if age < 0:
                continue
            sc = ease_out(age / 0.25) * (1 + 0.15 * math.exp(-age * 12))
            rad = rg["r"] * sc
            col = hsv(rg["hue"], 0.85, 1.0)
            fl = rg["flash"]
            oval = skia.Rect(self.cx - rad, self.cy - rad, self.cx + rad, self.cy + rad)
            start = math.degrees(rg["rot"] + rg["gap"] / 2)
            sweep = 360 - math.degrees(rg["gap"])
            for sw, al in ((26, 28), (15, 70)):        # halo néon sans flou (rapide)
                c.drawArc(oval, start, sweep, False, skia.Paint(Color=C(col, al * (1 + 0.8 * fl)),
                                                                Style=skia.Paint.kStroke_Style, StrokeWidth=sw,
                                                                AntiAlias=True, StrokeCap=skia.Paint.kRound_Cap))
            if fl > 0.05:
                c.drawArc(oval, start, sweep, False, skia.Paint(Color=C(col, 150 * fl), Style=skia.Paint.kStroke_Style,
                                                                StrokeWidth=16, AntiAlias=True, MaskFilter=blur(5),
                                                                StrokeCap=skia.Paint.kRound_Cap))
            c.drawArc(oval, start, sweep, False, skia.Paint(Color=C(light(col, 0.35 + 0.5 * fl)),
                                                            Style=skia.Paint.kStroke_Style, StrokeWidth=6.5,
                                                            AntiAlias=True, StrokeCap=skia.Paint.kRound_Cap))
        for r0, age, hue in self.waves:
            k = age / 0.6
            rad = r0 + 160 * ease_out(k)
            c.drawCircle(self.cx, self.cy, rad, skia.Paint(Color=C(hsv(hue, 0.6, 1), 200 * (1 - k)),
                                                           Style=skia.Paint.kStroke_Style, StrokeWidth=4 * (1 - k) + 1,
                                                           AntiAlias=True))
        for s in self.sparks:
            col = hsv(s[4], 0.75, 1)
            sp = math.hypot(s[2], s[3]) + 1e-6
            L = min(sp * 0.03, 14)
            c.drawLine(float(s[0]), float(s[1]), float(s[0] - s[2] / sp * L), float(s[1] - s[3] / sp * L),
                       skia.Paint(Color=C(light(col, 0.3), 255 * min(s[5], 1)), StrokeWidth=s[7], AntiAlias=True,
                                  StrokeCap=skia.Paint.kRound_Cap))
        n = len(self.trail)
        for i in range(1, n):
            (p0, _), (p1, hue) = self.trail[i - 1], self.trail[i]
            k = i / n
            c.drawLine(float(p0[0]), float(p0[1]), float(p1[0]), float(p1[1]),
                       skia.Paint(Color=C(hsv(hue, 0.8, 1), 170 * k), StrokeWidth=self.br * 1.6 * k,
                                  AntiAlias=True, StrokeCap=skia.Paint.kRound_Cap))
        bc = hsv(self.bhue, 0.7, 1)
        bx, by = float(self.ball[0]), float(self.ball[1])
        c.drawCircle(bx, by, self.br * 2.2, skia.Paint(Color=C(bc, 110), AntiAlias=True, MaskFilter=blur(12)))
        c.drawCircle(bx, by, self.br, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeRadial(
            (bx - self.br * 0.35, by - self.br * 0.35), self.br * 1.3, [C((255, 255, 255)), C(light(bc, 0.2)), C(bc)],
            [0, 0.35, 1])))

    def sound(self, buf, t, kind, kw, rng):
        if kind == "note":
            _add(buf, t, snd_note(midi(kw["m"])), 0.42)
        elif kind == "break":
            _add(buf, t, snd_shatter(rng, [midi(m) for m in kw["ms"]]), 0.5)


def make_scene(name, w=1080, h=960, seed=0, scale=1.0):
    cls = {"sable": Sable, "squishy": Squishy, "balle": Balle}[name]
    return cls(w, h, seed, scale)


# ============================== aperçu ==============================
def preview(name, out, dur=8.0, seed=1, fps=30, w=1080, h=960):
    sc = make_scene(name, w, h, seed)
    sc.prewarm(2.5, fps)
    arr = np.zeros((h, w, 4), np.uint8)
    surf = skia.Surface(arr)
    canvas = surf.getCanvas()
    enc = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
                            "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "20", "-pix_fmt", "yuv420p", out + ".v.mp4"], stdin=subprocess.PIPE)
    for _ in range(int(dur * fps)):
        sc.step(1 / fps)
        canvas.clear(skia.ColorWHITE)
        sc.draw(canvas)
        enc.stdin.write(arr.tobytes())
    enc.stdin.close()
    enc.wait()
    a = sc.audio(dur)
    a = a / (np.abs(a).max() + 1e-9) * 0.8
    import wave
    with wave.open(out + ".wav", "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((a * 32767).astype(np.int16).tobytes())
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", out + ".v.mp4", "-i", out + ".wav",
                    "-c:v", "copy", "-c:a", "aac", "-shortest", out], check=True)


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "preview":
        preview(sys.argv[2], sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else 8.0,
                int(sys.argv[5]) if len(sys.argv) > 5 else 1, int(sys.argv[6]) if len(sys.argv) > 6 else 30)
    else:
        print(__doc__)
