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
    grains = _bp(imp, 1400, 6000)
    hiss = _bp(rng.normal(0, 0.05, n), 600, 3200)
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
            self.th = float(self.rng.uniform(30, 40))
            self.xc = self.xr - self.th
            if self.xc < 40:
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

    def chunk_poly(self, hw, hh, brk_top, brk_bot):
        """Contour friable d'un morceau (bords longs presque nets, cassures en dents irrégulières)."""
        r = self.rng
        pts = []

        def walk(n, amp):
            v = np.cumsum(r.normal(0, amp * 0.45, n))
            v -= np.linspace(v[0], v[-1], n)
            return np.abs(v) + np.abs(r.normal(0, amp * 0.25, n))

        n = max(int(2 * hh / 7), 4)
        for x0, y0, x1, y1, amp, inward in ((-hw, -hh, -hw, hh, 0.9, (1, 0)), (-hw, hh, hw, hh, 7 if brk_bot else 1.6, (0, -1)),
                                            (hw, hh, hw, -hh, 0.9, (-1, 0)), (hw, -hh, -hw, -hh, 7 if brk_top else 1.6, (0, 1))):
            m = n if x0 == x1 else max(int(2 * hw / 5), 4)
            d = walk(m, amp)
            for k in range(m):
                u = k / m
                pts.append((x0 + (x1 - x0) * u + inward[0] * d[k], y0 + (y1 - y0) * u + inward[1] * d[k]))
        return pts

    def crumble(self, f):
        """La tranche se pose et se casse en 2 à 4 gros morceaux friables qui s'écartent un peu."""
        wdt = f["xb"] - f["xa"]
        c, s = math.cos(f["th"]), math.sin(f["th"])
        k = int(self.rng.integers(4, 7))
        cuts = (np.arange(1, k) / k + self.rng.uniform(-0.35, 0.35, k - 1) / k) * self.bh
        edges = np.concatenate([[0], cuts, [self.bh]])
        for i in range(k):
            y, L = edges[i], edges[i + 1] - edges[i]
            lx, ly = -wdt / 2, -(y + L / 2)
            x = f["px"] + lx * c - ly * s
            yy = f["py"] + lx * s + ly * c
            rx, ry = x - f["px"], yy - f["py"]
            spread = (i - (k - 1) / 2) * 45
            self.pieces.append({"ya": self.bh - y - L, "yb": self.bh - y, "xa": f["xa"], "xb": f["xb"],
                                "x": x, "y": yy, "a": f["th"],
                                "vx": -f["w"] * ry * 0.22 + spread * s + self.rng.normal(0, 20),
                                "vy": f["w"] * rx * 0.22 - spread * c + self.rng.normal(-30, 25),
                                "w": f["w"] * 0.35 + self.rng.normal(0, 1.2),
                                "poly": self.chunk_poly(wdt / 2, L / 2, i < k - 1, i > 0)})
        for _ in range(int(wdt * self.bh / 260)):
            u, v = self.rng.uniform(0, 1), self.rng.uniform(0, 1)
            lx, ly = -wdt * u, -self.bh * v
            self.parts.append([f["px"] + lx * c - ly * s, f["py"] + lx * s + ly * c,
                               self.rng.normal(30, 80), self.rng.normal(-200, 90), self.rng.uniform(1.3, 2.6),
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
            hl_, hr_ = float(self.pile[lo]), float(self.pile[min(hi, npile - 1)])
            a = a - 0.8 * math.atan2(hr_ - hl_, max(hi - lo, 1)) + self.rng.normal(0, 0.06)
            y = self.floor - base - ey
            p["x"], p["y"], p["a"] = x, y, a
            self.draw_piece(self.pile_surf.getCanvas(), p, shadow=True)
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
                if p[6] == 1 or self.rng.random() < 0.55:
                    continue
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
        c.drawRect(skia.Rect(0, 0, w, fl - 80), skia.Paint(Shader=skia.GradientShader.MakeRadial(
            (self.bx + 330, self.top - 40), 620, [C((255, 255, 255), 130), C((255, 255, 255), 0)])))
        gp = skia.Paint(Shader=self.grain.makeShader(skia.TileMode.kRepeat, skia.TileMode.kRepeat, skia.SamplingOptions()))
        gp.setBlendMode(skia.BlendMode.kOverlay)
        gp.setAlphaf(0.18)
        c.drawRect(skia.Rect(0, fl - 80, w, h), gp)
        c.drawRect(skia.Rect(0, fl - 82, w, fl - 78), skia.Paint(Color=C(light(tt, 0.45), 170)))
        oy = self.drop_y if self.phase == "drop" else 0.0
        if self.phase != "drop" or self.drop_y >= 0:
            X1 = self.bx + self.xr
            c.drawPath(poly([(self.bx, fl), (X1, fl), (X1 + 150, fl - 34), (self.bx + 150, fl - 34)]),
                       skia.Paint(Color=C((60, 35, 40), 55), AntiAlias=True, MaskFilter=blur(16)))
        c.drawOval(skia.Rect(self.bx - 16, fl - 14, self.bx + self.xr + 60, fl + 10),
                   skia.Paint(Color=C((40, 25, 30), 80), AntiAlias=True, MaskFilter=blur(10)))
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
        if self.pile.any() and (self.phase != "drop" or self.pile_fade < 1):
            hm = np.convolve(self.pile, np.ones(9) / 9, mode="same")
            hm = np.maximum(hm * 0.78 - 10, 0)
            xs = np.arange(0, len(hm), 4)
            pts = [(float(xs[0]), self.floor)] + [(float(x), float(self.floor - hm[x])) for x in xs] + \
                  [(float(xs[-1]), self.floor)]
            mean = np.mean(self.pal, 0)
            a = 255 if self.phase != "drop" else int(255 * (1 - self.pile_fade))
            c.drawPath(poly(pts), skia.Paint(Color=C(light(mean, -0.24), a), AntiAlias=True, MaskFilter=blur(6)))
        if self.pile.any() or self.pile_fade < 1:
            self.blit(c, self.pile_surf, int(255 * (1 - self.pile_fade)) if self.phase == "drop" else 255)
        if self.phase != "drop":
            self.draw_knife(c)
        if cutting:
            self.draw_block(c, self.xc, self.xr, right_face=True)
        for f in self.falling:
            self.draw_slice(c, f)
        for p in self.pieces:
            self.draw_piece(c, p)
        pp = skia.Paint(AntiAlias=True)
        for p in self.parts:
            pp.setColor(C(p[5]))
            c.drawCircle(float(p[0]), float(p[1]), float(p[4]), pp)
        c.drawRect(skia.Rect(0, 0, w, h), skia.Paint(Shader=skia.GradientShader.MakeRadial(
            (w * 0.45, h * 0.55), w * 0.8, [C((0, 0, 0), 0), C((40, 20, 20), 55)], [0.55, 1])))

    def draw_piece(self, c, p, shadow=False):
        hw, hh = (p["xb"] - p["xa"]) / 2, (p["yb"] - p["ya"]) / 2
        s = self.s
        path = poly(p["poly"])
        c.save()
        c.translate(float(p["x"]), float(p["y"]))
        c.rotate(math.degrees(p["a"]))
        if shadow:
            c.save()
            c.translate(2.5, -3.0)
            c.drawPath(path, skia.Paint(Color=C((50, 30, 35), 70), AntiAlias=True, MaskFilter=blur(2.5)))
            c.restore()
        c.save()
        c.clipPath(path, doAntiAlias=True)
        c.drawImageRect(self.tex, skia.Rect(p["xa"] * s, p["ya"] * s, p["xb"] * s, p["yb"] * s),
                        skia.Rect(-hw, -hh, hw, hh), skia.SamplingOptions(skia.FilterMode.kLinear))
        c.drawRect(skia.Rect(-hw, -hh, hw, hh), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(-hw, 0), (hw, 0)], [C((255, 255, 255), 70), C((255, 255, 255), 0), C((40, 20, 30), 55)], [0, 0.4, 1])))
        c.restore()
        c.restore()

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
                [(xs, y0), (xs + D[0], y1)], [C((255, 255, 255), 38), C((255, 255, 255), 0)]))
            c.drawPath(poly([(xs, y0), (xs + D[0], y0 + D[1]), (xs + D[0], y1 + D[1]), (xs, y1)]), gl)

    def draw_block(self, c, xa, xb, right_face=True):
        if xb - xa < 0.5:
            return
        X0, X1, D = self.bx + xa, self.bx + xb, self.D
        self.faces_paint(poly([(X0, self.top), (X1, self.top), (X1 + D[0], self.top + D[1]),
                               (X0 + D[0], self.top + D[1])]), self.pal[0], c, 0.24)
        if right_face:
            self.band_faces(c, xb, X1, -0.17, fresh=xb < self.bw - 1)
        s = self.s
        c.drawImageRect(self.tex, skia.Rect(xa * s, 0, xb * s, self.bh * s), skia.Rect(X0, self.top, X1, self.floor),
                        skia.SamplingOptions(skia.FilterMode.kLinear))
        c.drawRect(skia.Rect(X0, self.floor - 40, X1, self.floor), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, self.floor - 40), (0, self.floor)], [C((30, 15, 25), 0), C((30, 15, 25), 55)])))
        c.drawRect(skia.Rect(X0, self.top, X1, self.top + 3), skia.Paint(Color=C((255, 255, 255), 120)))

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
        """Couteau vu de biais : lame acier brossé, dos sombre, biseau clair, fil brillant, manche noir riveté."""
        x, yb = self.knife_x, self.knife_y
        D = self.D * 2.3
        L = 380
        blade = poly([(x, yb), (x + D[0], yb + D[1]), (x + D[0], yb + D[1] - L), (x, yb - L)])
        c.drawPath(blade, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
            [(x, yb - L), (x, yb)], [C((112, 120, 132)), C((196, 203, 212)), C((228, 233, 239))], [0, 0.55, 1])))
        c.save()
        c.clipPath(blade, doAntiAlias=True)
        c.drawPaint(skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(x, yb), (x + D[0], yb + D[1] - L * 0.6)],
            [C((255, 255, 255), 0), C((255, 255, 255), 120), C((255, 255, 255), 0), C((255, 255, 255), 0),
             C((255, 255, 255), 70), C((255, 255, 255), 0)], [0.18, 0.3, 0.38, 0.6, 0.7, 0.8])))
        c.drawPath(poly([(x, yb), (x + D[0], yb + D[1]), (x + D[0], yb + D[1] - 30), (x, yb - 30)]),
                   skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
                       [(x, yb - 30), (x, yb)], [C((250, 252, 255), 150), C((255, 255, 255), 235)])))
        c.drawLine(x, yb - 30, x + D[0], yb + D[1] - 30, skia.Paint(Color=C((120, 128, 140), 140), StrokeWidth=1.2,
                                                                    AntiAlias=True))
        c.restore()
        c.drawPath(blade, skia.Paint(Color=C((70, 76, 88), 210), Style=skia.Paint.kStroke_Style, StrokeWidth=1.6,
                                     AntiAlias=True))
        c.drawLine(x, yb - L, x, yb - 30, skia.Paint(Color=C((60, 66, 76)), StrokeWidth=3.2, AntiAlias=True))
        c.drawLine(x, yb, x + D[0], yb + D[1], skia.Paint(Color=C((255, 255, 255)), StrokeWidth=2.4, AntiAlias=True))
        hy = yb - L
        handle = poly([(x - 8, hy + 6), (x + D[0] + 8, hy + D[1] + 6), (x + D[0] + 8, hy + D[1] - 420), (x - 8, hy - 420)])
        c.drawPath(handle, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
            [(x, 0), (x + D[0], 0)], [C((34, 32, 36)), C((84, 80, 88)), C((44, 42, 46)), C((20, 19, 22))],
            [0, 0.35, 0.6, 1])))
        for k in (0.3, 0.7):
            rx, ry = x + D[0] * k, hy + D[1] * k - 70
            c.drawCircle(rx, ry, 6, skia.Paint(Color=C((190, 194, 200)), AntiAlias=True))
            c.drawCircle(rx - 1.5, ry - 1.5, 2.2, skia.Paint(Color=C((255, 255, 255)), AntiAlias=True))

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
    """Gelée pilotée par un ressort amorti (forme toujours lisse, gigote vraiment) : la presse écrase,
    relâche -> la gelée s'étire, rebondit, ondule ; toutes les 4 pressions elle éclate."""
    name = "squishy"
    prewarm_s = 0.9
    PERIOD = 1.6

    def __init__(self, w=1080, h=960, seed=0, scale=1.0):
        super().__init__(w, h, seed, scale)
        self.floor = h * 0.885
        self.R = 228.0
        self.kinds = ["circle", "mochi", "squircle", "heart"]
        self.nk = 0
        self.stain = self.layer()
        self.drops = []
        self.cycle = 0
        self.cyc_t = 0.0
        self.flash = 0.0
        self.col = None
        self.bg = [rgb(c) for c in JELLY_BGS[int(self.rng.integers(len(JELLY_BGS)))]]
        self.press_k = float(self.rng.uniform(0.36, 0.5))
        self.burst_t = -9.0
        self.spawn(first=True)
        self.plate_y = self.rest_plate()
        self.plate_v = 0.0

    # ---------- forme ----------
    def spawn(self, first=False):
        kind = self.kinds[self.nk % len(self.kinds)]
        self.nk += 1
        prev = self.col
        while True:
            col = rgb(JELLY_COLORS[int(self.rng.integers(len(JELLY_COLORS)))])
            if prev is None or np.abs(col - prev).sum() > 60:
                break
        self.col, self.kind = col, kind
        t = np.linspace(0, 2 * np.pi, 120, endpoint=False)
        if kind == "heart":
            x = 16 * np.sin(t) ** 3
            y = -(13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
        elif kind == "squircle":
            x = np.sign(np.cos(t)) * np.abs(np.cos(t)) ** 0.5
            y = np.sign(np.sin(t)) * np.abs(np.sin(t)) ** 0.5
        else:
            x, y = np.cos(t), np.sin(t)
        y = (y - y.min()) / np.ptp(y) * 2 - 1           # y dans [-1, 1] (haut = -1)
        x = x / (np.abs(x).max())
        self.Q = np.stack([x, y], 1)
        self.H0 = 2 * self.R * {"circle": 1.0, "mochi": 0.78, "squircle": 0.9, "heart": 0.95}[kind]
        self.W0 = self.H0 * {"circle": 1.0, "mochi": 1.38, "squircle": 1.0, "heart": 1.12}[kind]
        self.s, self.sv = 1.0, 0.0
        self.wob, self.wph = 0.0, 0.0
        self.alive = True
        self.contact = False
        if first:
            self.y, self.vy, self.falling = self.floor, 0.0, False
        else:
            self.y, self.vy, self.falling = -40.0, 0.0, True

    def rest_plate(self):
        return self.floor - self.H0 - 120

    def outline(self):
        s = self.s
        comp = float(np.clip((1 - s) / 0.75, -0.4, 1.0))
        sx = s ** -0.62
        kt = 0.01 + 2.6 * max(comp, 0)
        kb = 0.55 + 2.4 * max(comp, 0)
        q = self.Q
        yn = q[:, 1]
        yf = np.where(yn < 0, np.tanh(kt * yn) / np.tanh(kt), np.tanh(kb * yn) / np.tanh(kb))
        bulge = 0.09 * max(comp, 0)
        x = q[:, 0] * self.W0 / 2 * sx * (1 + bulge * (1 - yf ** 2))
        yy = yf * self.H0 / 2 * s
        x = x + self.wob * math.sin(self.wph) * (-yf) * self.H0 * 0.25
        cy = self.y - self.H0 * s / 2
        return np.stack([x + self.w / 2, yy + cy], 1)

    # ---------- simulation ----------
    def plate_target(self, tau):
        up = self.rest_plate()
        pop = (self.cycle % 4) == 3
        lo = self.floor - self.H0 * (0.1 if pop else self.press_k)
        if tau < 0.45:
            u = tau / 0.45
            return up + (lo - up) * (u * u * (3 - 2 * u)) ** 1.3
        if tau < 0.8:
            return lo + (0 if pop else 5 * math.sin((tau - 0.45) * 18))
        if tau < 1.1:
            return lo + (up - lo) * ease_out((tau - 0.8) / 0.3)
        return up

    def step(self, dt):
        self.t += dt
        waiting = not self.alive or self.falling or self.t < getattr(self, "hold_until", 0.0)
        if not waiting:
            self.cyc_t += dt
            if self.cyc_t >= self.PERIOD:
                self.cyc_t -= self.PERIOD
                self.cycle += 1
                self.press_k = float(self.rng.uniform(0.34, 0.5))
        if not self.alive and self.t - self.burst_t > 0.5:
            self.spawn()                                  # la suivante tombe tout de suite
        if not self.alive or self.falling:
            # la presse remonte hors champ pour laisser tomber la nouvelle gelée
            tgt = -140.0 if (not self.alive and self.t - self.burst_t > 0.25) or self.falling else self.plate_y
            newy = self.plate_y + (tgt - self.plate_y) * min(dt * 9, 1)
        elif self.t < getattr(self, "hold_until", 0.0):
            newy = self.plate_y + (self.rest_plate() - self.plate_y) * min(dt * 7, 1)
        else:
            newy = self.plate_target(self.cyc_t)
        self.plate_v = (newy - self.plate_y) / max(dt, 1e-6)
        self.plate_y = newy
        if self.alive:
            n = 4
            for _ in range(n):
                self.sub(dt / n)
        self.update_drops(dt)
        self.flash = max(self.flash - dt * 6, 0.0)

    def sub(self, dt):
        if self.falling:
            self.vy += 3000 * dt
            self.y += self.vy * dt
            if self.y >= self.floor:
                self.y = self.floor
                self.sv -= self.vy * 0.0016
                self.vy = 0.0
                self.falling = False
                self.wob, self.wph = 0.05, 0.0
                self.hold_until = self.t + 0.55
                self.cyc_t = 0.0
                self.cycle += 1
                self.ev("boing")
        self.sv += (520 * (1 - self.s) - 11 * self.sv) * dt
        self.sv = float(np.clip(self.sv, -14, 14))
        self.s = float(np.clip(self.s + self.sv * dt, 0.05, 1.6))
        top = self.y - self.H0 * self.s
        touching = self.plate_y > top and not self.falling
        if touching:
            ns = max((self.y - self.plate_y) / self.H0, 0.05)
            self.sv = (ns - self.s) / dt
            self.s = ns
            if not self.contact:
                self.ev("squelch", dur=0.42)
        elif self.contact:
            self.ev("release")
            self.wob, self.wph = 0.07, 0.0
        self.contact = touching
        self.wob *= math.exp(-4.5 * dt)
        self.wph += 10.5 * dt
        if (self.cycle % 4) == 3 and self.s < 0.2:
            self.burst()

    def burst(self):
        self.alive = False
        self.contact = False
        self.burst_t = self.t
        cx = self.w / 2
        for _ in range(70):
            a = self.rng.uniform(-math.pi * 0.95, -math.pi * 0.05)
            sp = self.rng.uniform(350, 1500)
            self.drops.append([cx + self.rng.normal(0, 90), self.floor - self.rng.uniform(5, 40), math.cos(a) * sp * 1.25,
                               math.sin(a) * sp, self.rng.uniform(7, 24), self.col.copy()])
        sc = self.stain.getCanvas()
        sc.drawOval(skia.Rect(cx - 340, self.floor - 24, cx + 340, self.floor + 24),
                    skia.Paint(Color=C(light(self.col, -0.05), 170), AntiAlias=True, MaskFilter=blur(4)))
        self.flash = 0.55
        self.ev("pop")

    def update_drops(self, dt):
        keep = []
        sc = self.stain.getCanvas()
        for d in self.drops:
            d[3] += 2800 * dt
            d[0] += d[2] * dt
            d[1] += d[3] * dt
            if d[1] >= self.floor and d[3] > 0:
                r = d[4]
                sc.drawOval(skia.Rect(d[0] - r * 1.9, self.floor - r * 0.42, d[0] + r * 1.9, self.floor + r * 0.42),
                            skia.Paint(Color=C(d[5], 185), AntiAlias=True))
                continue
            if -60 < d[0] < self.w + 60:
                keep.append(d)
        self.drops = keep

    # ---------- dessin ----------
    def draw(self, c):
        w, h, fl = self.w, self.h, self.floor
        wt, wb, tt, tb = self.bg
        c.drawRect(skia.Rect(0, 0, w, fl), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, 0), (0, fl)], [C(wt), C(wb)])))
        c.drawRect(skia.Rect(0, 0, w, fl), skia.Paint(Shader=skia.GradientShader.MakeRadial(
            (w / 2, fl - 260), 560, [C((255, 255, 255), 120), C((255, 255, 255), 0)])))
        c.drawRect(skia.Rect(0, fl, w, h), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, fl), (0, h)], [C(tt), C(tb)])))
        c.drawRect(skia.Rect(0, fl - 1.5, w, fl + 1.5), skia.Paint(Color=C(light(tt, 0.6), 200)))
        if self.alive:
            self.draw_reflection(c)
        self.blit(c, self.stain)
        if self.alive and self.cyc_t > 1.5:
            self.stain.getCanvas().drawPaint(skia.Paint(Color=skia.Color(0, 0, 0, 6),
                                                        BlendMode=skia.BlendMode.kDstOut))
        if self.alive:
            self.draw_jelly(c)
        for d in self.drops:
            x, y, r, dc = float(d[0]), float(d[1]), float(d[4]), d[5]
            c.drawCircle(x, y, r, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeRadial(
                (x - r * 0.3, y - r * 0.35), r * 1.3, [C(light(dc, 0.5)), C(dc), C(light(dc, -0.25))],
                [0, 0.45, 1])))
            c.drawCircle(x - r * 0.35, y - r * 0.4, r * 0.22, skia.Paint(Color=C((255, 255, 255), 210), AntiAlias=True))
        self.draw_press(c)
        if self.flash > 0:
            c.drawRect(skia.Rect(0, 0, w, h), skia.Paint(Color=C((255, 255, 255), 255 * self.flash)))
        vg = skia.GradientShader.MakeRadial((w / 2, h * 0.55), w * 0.85, [C((0, 0, 0), 0), C((0, 0, 0), 45)], [0.6, 1])
        c.drawRect(skia.Rect(0, 0, w, h), skia.Paint(Shader=vg))

    def draw_reflection(self, c):
        P = self.outline()
        path = smooth_path(P)
        c.save()
        c.clipRect(skia.Rect(0, self.floor, self.w, self.h))
        c.translate(0, 2 * self.floor)
        c.scale(1, -1)
        c.drawPath(path, skia.Paint(Color=C(self.col, 60), AntiAlias=True, MaskFilter=blur(3)))
        c.restore()
        tt = self.bg[2]
        c.drawRect(skia.Rect(0, self.floor, self.w, self.h), skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [(0, self.floor), (0, self.floor + 110)], [C(tt, 0), C(tt, 235)])))

    def draw_jelly(self, c):
        P = self.outline()
        x0, x1 = float(P[:, 0].min()), float(P[:, 0].max())
        y0, y1 = float(P[:, 1].min()), float(P[:, 1].max())
        bw, bh = x1 - x0, y1 - y0
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        col = self.col
        lift = self.floor - y1
        c.drawOval(skia.Rect(cx - bw * 0.52, self.floor - 14, cx + bw * 0.52, self.floor + 12),
                   skia.Paint(Color=C(light(col, -0.55), int(np.clip(110 - lift * 0.3, 15, 110))), AntiAlias=True,
                              MaskFilter=blur(13)))
        path = smooth_path(P)
        c.drawPath(path, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
            [(cx, y0), (cx, y1)], [C(light(col, 0.32)), C(col), C(light(col, -0.12))], [0, 0.55, 1])))
        c.save()
        c.clipPath(path, doAntiAlias=True)
        m = skia.Matrix()
        m.setScale(bw / 2, bh / 2)
        m.postTranslate(cx, cy)
        rim = skia.GradientShader.MakeRadial((0, 0), 1.0, [C(col, 0), C(col, 0), C(light(col, -0.38), 200)],
                                             [0, 0.72, 1.0], skia.TileMode.kClamp, 0, m)
        c.drawPaint(skia.Paint(Shader=rim, AntiAlias=True))
        c.drawOval(skia.Rect(cx - bw * 0.05, y1 - bh * 0.42, cx + bw * 0.46, y1 - bh * 0.02),
                   skia.Paint(Color=C(light(col, 0.55), 110), AntiAlias=True, MaskFilter=blur(bh * 0.08 + 4)))
        c.restore()
        c.save()
        c.translate(cx - bw * 0.2, y0 + bh * 0.2)
        c.rotate(-24)
        c.drawOval(skia.Rect(-bw * 0.17, -bh * 0.07, bw * 0.17, bh * 0.07),
                   skia.Paint(Color=C((255, 255, 255), 215), AntiAlias=True, MaskFilter=blur(2.5)))
        c.restore()
        c.drawCircle(cx + bw * 0.02, y0 + bh * 0.12, max(bh * 0.028, 3),
                     skia.Paint(Color=C((255, 255, 255), 230), AntiAlias=True))
        c.drawPath(path, skia.Paint(Color=C(light(col, -0.45), 90), Style=skia.Paint.kStroke_Style,
                                    StrokeWidth=2, AntiAlias=True))
        # visage
        s = self.s
        sx = s ** -0.62
        fy = cy + bh * 0.06
        ink = skia.Paint(Color=C((45, 25, 48)), AntiAlias=True)
        squint = s < 0.7
        ex = self.R * 0.3 * min(sx, 1.6)
        for side in (-1, 1):
            exx = cx + side * ex
            if squint:
                st = skia.Paint(Color=C((45, 25, 48)), AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=7.5,
                                StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)
                k = 15
                p = skia.Path()
                p.moveTo(exx - side * k, fy - k * 0.75)
                p.lineTo(exx + side * k * 0.55, fy)
                p.lineTo(exx - side * k, fy + k * 0.75)
                c.drawPath(p, st)
            else:
                rx, ry = 16.5 * sx ** 0.4, 23 * min(s, 1.25)
                c.drawOval(skia.Rect(exx - rx, fy - ry, exx + rx, fy + ry), ink)
                c.drawCircle(exx - rx * 0.32, fy - ry * 0.42, rx * 0.4, skia.Paint(Color=C((255, 255, 255)),
                                                                                   AntiAlias=True))
            bxx = cx + side * ex * 1.62
            c.drawOval(skia.Rect(bxx - 24, fy + 22 - 10, bxx + 24, fy + 22 + 10),
                       skia.Paint(Color=C((255, 110, 145), 105), AntiAlias=True, MaskFilter=blur(5)))
        my = fy + 30 * min(s, 1.1)
        if squint:
            c.drawOval(skia.Rect(cx - 13, my - 13 * s - 4, cx + 13, my + 13 * s + 4), ink)
        else:
            st = skia.Paint(Color=C((45, 25, 48)), AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=5.5,
                            StrokeCap=skia.Paint.kRound_Cap)
            p = skia.Path()
            p.moveTo(cx - 14, my - 3)
            p.quadTo(cx - 7, my + 8, cx, my - 1)
            p.quadTo(cx + 7, my + 8, cx + 14, my - 3)
            c.drawPath(p, st)

    def draw_press(self, c):
        y = self.plate_y
        cx = self.w / 2
        steel = [C((96, 104, 116)), C((238, 242, 247)), C((160, 168, 180)), C((84, 90, 102))]
        c.drawRect(skia.Rect(cx - 46, -20, cx + 46, y - 70), skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeLinear(
            [(cx - 46, 0), (cx + 46, 0)], steel, [0, 0.33, 0.7, 1])))
        c.drawRoundRect(skia.Rect(cx - 82, y - 96, cx + 82, y - 62), 8, 8, skia.Paint(
            AntiAlias=True, Shader=skia.GradientShader.MakeLinear([(0, y - 96), (0, y - 62)],
                                                                  [C((120, 126, 138)), C((70, 74, 84))])))
        c.drawRoundRect(skia.Rect(cx - 360, y - 64, cx + 360, y), 14, 14, skia.Paint(
            AntiAlias=True, Shader=skia.GradientShader.MakeLinear([(0, y - 64), (0, y)],
                                                                  [C((246, 248, 251)), C((190, 197, 208)),
                                                                   C((118, 124, 136))], [0, 0.6, 1])))
        c.drawRect(skia.Rect(cx - 350, y - 61, cx + 350, y - 58), skia.Paint(Color=C((255, 255, 255), 220)))
        c.drawRect(skia.Rect(cx - 356, y - 5, cx + 356, y), skia.Paint(Color=C((70, 74, 84), 160)))
        for bx in (-310, 310):
            c.drawCircle(cx + bx, y - 32, 8, skia.Paint(Color=C((130, 136, 148)), AntiAlias=True))
            c.drawCircle(cx + bx - 2, y - 34, 3, skia.Paint(Color=C((235, 238, 244)), AntiAlias=True))

    def sound(self, buf, t, kind, kw, rng):
        if kind == "squelch":
            _add(buf, t, snd_squelch(rng, kw["dur"], 1.0), 0.75)
        elif kind == "release":
            _add(buf, t, snd_squelch(rng, 0.22, 1.7), 0.45)
            _add(buf, t + 0.02, snd_boing(float(rng.uniform(300, 380)), 0.35), 0.18)
        elif kind == "pop":
            _add(buf, t, snd_pop(rng), 0.95)
        elif kind == "boing":
            _add(buf, t, snd_boing(float(rng.uniform(180, 240))), 0.5)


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
        self.frags = []
        self.hits = []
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
        self.br = 17.0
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
        self.trail.append((self.ball.copy(), self.bhue, self.t))
        self.trail = [p for p in self.trail if self.t - p[2] < 0.42]
        for s in self.sparks:
            s[3] += 900 * dt
            s[0] += s[2] * dt
            s[1] += s[3] * dt
            s[5] -= dt / s[6]
        self.sparks = [s for s in self.sparks if s[5] > 0]
        for f in self.frags:
            f["vy"] += 900 * dt
            f["x"] += f["vx"] * dt
            f["y"] += f["vy"] * dt
            f["rot"] += f["spin"] * dt
            f["life"] -= dt / 1.1
        self.frags = [f for f in self.frags if f["life"] > 0]
        for hh in self.hits:
            hh[2] += dt
        self.hits = [hh for hh in self.hits if hh[2] < 0.28]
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
            self.hits.append([p[0], p[1], 0.0, rg["hue"]])
            for _ in range(6):
                a = math.atan2(-n[1], -n[0]) + self.rng.normal(0, 0.6)
                sp = self.rng.uniform(140, 360)
                self.sparks.append([p[0], p[1], math.cos(a) * sp, math.sin(a) * sp, rg["hue"], 1.0, 0.28, 2.6])

    def break_ring(self, i):
        rg = self.rings[i]
        rg["alive"] = False
        nf = int(np.clip(rg["r"] / 16, 8, 26))
        span = 2 * math.pi - rg["gap"]
        for i in range(nf):
            a = rg["rot"] + rg["gap"] / 2 + span * (i + 0.5) / nf
            half = math.degrees(span / nf / 2) * 0.82
            x, y = self.cx + math.cos(a) * rg["r"], self.cy + math.sin(a) * rg["r"]
            sp = self.rng.uniform(160, 460)
            self.frags.append({"x": x, "y": y, "vx": math.cos(a) * sp, "vy": math.sin(a) * sp - 150, "rot": a,
                               "spin": self.rng.normal(0, 4), "r": rg["r"], "half": half, "hue": rg["hue"],
                               "life": self.rng.uniform(0.8, 1.1)})
        for _ in range(40):
            a = self.rng.uniform(0, 2 * np.pi)
            x, y = self.cx + math.cos(a) * rg["r"], self.cy + math.sin(a) * rg["r"]
            sp = self.rng.uniform(80, 380)
            self.sparks.append([x, y, math.cos(a) * sp, math.sin(a) * sp - 100, rg["hue"], 1.0,
                                self.rng.uniform(0.5, 0.9), 2.4])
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
            a = max(min(s[5], 1), 0)
            r = s[7] * (0.5 + 0.5 * a)
            c.drawCircle(float(s[0]), float(s[1]), r * 2.6, skia.Paint(Color=C(col, 70 * a), AntiAlias=True))
            c.drawCircle(float(s[0]), float(s[1]), r, skia.Paint(Color=C(light(col, 0.5), 255 * a), AntiAlias=True))
        for f in self.frags:
            col = hsv(f["hue"], 0.85, 1)
            a = max(min(f["life"], 1), 0)
            c.save()
            c.translate(float(f["x"]), float(f["y"]))
            c.rotate(math.degrees(f["rot"]))
            oval = skia.Rect(-f["r"], -f["r"], f["r"], f["r"])
            c.translate(-f["r"], 0)
            c.drawArc(oval, -f["half"], 2 * f["half"], False, skia.Paint(Color=C(col, 90 * a), StrokeWidth=16,
                                                                       Style=skia.Paint.kStroke_Style, AntiAlias=True,
                                                                       StrokeCap=skia.Paint.kRound_Cap))
            c.drawArc(oval, -f["half"], 2 * f["half"], False, skia.Paint(Color=C(light(col, 0.4), 255 * a), StrokeWidth=6,
                                                                       Style=skia.Paint.kStroke_Style, AntiAlias=True,
                                                                       StrokeCap=skia.Paint.kRound_Cap))
            c.restore()
        for x, y, age, hue in self.hits:
            k = age / 0.28
            c.drawCircle(float(x), float(y), 6 + 34 * ease_out(k), skia.Paint(
                Color=C(light(hsv(hue, 0.6, 1), 0.3), 220 * (1 - k)), Style=skia.Paint.kStroke_Style,
                StrokeWidth=3.5 * (1 - k) + 0.5, AntiAlias=True))
        n = len(self.trail)
        bgc = np.array([7, 7, 14], float)
        for i in range(1, n):
            (p0, _, _), (p1, hue, _) = self.trail[i - 1], self.trail[i]
            k = i / n
            col = bgc + (hsv(hue, 0.8, 1) - bgc) * (k ** 1.4) * 0.85
            c.drawLine(float(p0[0]), float(p0[1]), float(p1[0]), float(p1[1]),
                       skia.Paint(Color=C(col), StrokeWidth=self.br * 1.7 * k ** 0.7, AntiAlias=True,
                                  StrokeCap=skia.Paint.kRound_Cap))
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
