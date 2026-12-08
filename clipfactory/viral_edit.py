"""Viral short editor — "Dobrik Mewtwo v5" house style, driven by a JSON spec.

    python viral_edit.py setup ASSETS_DIR          # download/synthesize sounds, emojis, fonts
    python viral_edit.py render SPEC.json          # render one clip

Structure: cold open (J-cut on the best reaction) -> freeze + shutter -> VHS rewind "N SECONDS
EARLIER" -> tight story (setup / dead air / repeats cut) -> twist (B&W + record scratch + sad
violin + skull) -> hard-cut reveal (flash + boom + anime wow) -> reaction -> end on the punchline
(loops into the cold open). Full-screen 9:16 reframe per shot, Ken Burns drift, punch-ins,
shake, emoji pops, progress bar, Montserrat Black captions, color grade, -14 LUFS mix.
Spec times: "t" = source seconds (story), "o" = output seconds (cold open).

Mac edition: emojis iPhone (Apple Color Emoji), fontsdir libass, fps configurable,
SFX MyInstants avec repli synthétisé, sources sans audio acceptées, gros mots censurés.
"""
import json
import math
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np

RATE_STR = "24000/1001"
RATE = 24000 / 1001
W, H = 1080, 1920
FW, FH = 3200, 1800

MYINSTANTS = {  # name -> path under https://www.myinstants.com/media/sounds/
    "vineboom": "vine-boom.mp3", "rewind": "dj-record-rewind-sound-effect.mp3",
    "scratch": "record-scratch.mp3", "huh": "huh-cat-meme.mp3",
    "animewow": "anime-wow-sound-effect.mp3", "shutter": "iphone-camera-shutter-fast.mp3",
    "cash": "cash-register-sound-fx_HgrEcyp.mp3", "sadviolin": "meme-violin-sad-violin.mp3",
    "whoosh": "transition-whoosh.mp3", "whoosh2": "fast-whoosh.mp3", "omg": "oh-my-god-meme.mp3",
    "dundun": "dun-dun-dun-sound-effect-brass_8nFBccR.mp3", "bruh": "bruh-sound-effect_WstdzdM.mp3",
    "emotionaldamage": "emotional-damage-meme.mp3", "jackpot": "slot-machine-jackpot-sound-effect.mp3",
}
SYNTH_FALLBACK = {"vineboom": "synth_boom", "rewind": "synth_whoosh", "scratch": "synth_pop",
                  "huh": "synth_pop", "animewow": "synth_ding", "shutter": "synth_pop", "cash": "synth_ding",
                  "sadviolin": "synth_riser", "whoosh": "synth_whoosh", "whoosh2": "synth_whoosh",
                  "omg": "synth_boom", "dundun": "synth_boom", "bruh": "synth_pop",
                  "emotionaldamage": "synth_boom", "jackpot": "synth_ding"}
EMOJIS = ["1f480", "1f62d", "1f525", "1f92f", "1f633", "1f4b8", "1f697", "1f440", "1f602", "1f6a8",
          "1f3b0", "1f9e0", "1f4c8", "1f631", "1f60e", "1f3c3", "1f62e", "1f973", "1f4af", "1f921"]
CENSOR = {r"\bfuck": "f*ck", r"\bshit": "sh*t", r"\bbitch": "b*tch", r"\bputain": "p*tain",
          r"\bmerde": "m*rde", r"\bnigg\w*": "***", r"\bcunt": "c*nt"}


# ============================== setup ==============================
def _render_emoji(code, out_png):
    """iPhone-style emoji from Apple Color Emoji (macOS), else Noto, else Twemoji."""
    from PIL import Image, ImageDraw, ImageFont
    ch = "".join(chr(int(c, 16)) for c in code.split("-"))
    for font_path, size in (("/System/Library/Fonts/Apple Color Emoji.ttc", 160),
                            ("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109)):
        if not Path(font_path).exists():
            continue
        try:
            font = ImageFont.truetype(font_path, size)
            im = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((size // 3, size // 3), ch, font=font, embedded_color=True)
            bb = im.getbbox()
            if not bb:
                continue
            im = im.crop(bb)
            side = max(im.size)
            sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            sq.paste(im, ((side - im.size[0]) // 2, (side - im.size[1]) // 2))
            sq.resize((512, 512), Image.LANCZOS).save(out_png)
            return "apple" if "Apple" in font_path else "noto"
        except Exception:
            continue
    svg = Path(str(out_png)[:-4] + ".svg")
    try:
        subprocess.run(["curl", "-sSLf", "--max-time", "30", "-o", str(svg),
                        f"https://raw.githubusercontent.com/twitter/twemoji/master/assets/svg/{code}.svg"],
                       check=True)
        import cairosvg
        cairosvg.svg2png(url=str(svg), write_to=str(out_png), output_width=512, output_height=512)
        return "twemoji"
    except Exception:
        tmp = Path(str(out_png)[:-4] + "_72.png")
        subprocess.run(["curl", "-sSLf", "--max-time", "30", "-o", str(tmp),
                        f"https://raw.githubusercontent.com/twitter/twemoji/master/assets/72x72/{code}.png"],
                       check=False)
        if tmp.exists():
            Image.open(tmp).convert("RGBA").resize((512, 512), Image.LANCZOS).save(out_png)
            return "twemoji72"
    return None


def setup(assets):
    a = Path(assets)
    for d in ("sfx", "emoji", "fonts", "models"):
        (a / d).mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path(__file__).parent))
    import sfx as synth                                   # synthesized, royalty-free extras
    for name, fn, kw in [("synth_whoosh", synth.whoosh, {}), ("synth_pop", synth.pop, {}),
                         ("synth_boom", synth.boom, {}), ("synth_ding", synth.ding, {}),
                         ("synth_riser", synth.riser, {}), ("synth_riser_long", synth.riser, {"dur": 2.5})]:
        synth.write(a / "sfx" / f"{name}.wav", fn(**kw))
    for name, path in MYINSTANTS.items():
        wav, mp3 = a / "sfx" / f"{name}.wav", a / "sfx" / f"{name}.mp3"
        if wav.exists() and wav.stat().st_size > 2000:
            continue
        ok = subprocess.run(["curl", "-sSLf", "--max-time", "30", "-o", str(mp3),
                             f"https://www.myinstants.com/media/sounds/{path}"]).returncode == 0
        if ok:
            ok = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp3), "-af",
                                 "silenceremove=start_periods=1:start_threshold=-45dB,"
                                 "aformat=sample_rates=48000:channel_layouts=stereo", str(wav)]).returncode == 0
        mp3.unlink(missing_ok=True)
        if not ok:   # offline / moved: royalty-free synthesized stand-in
            (wav).write_bytes((a / "sfx" / f"{SYNTH_FALLBACK[name]}.wav").read_bytes())
            print("sfx fallback:", name, "->", SYNTH_FALLBACK[name])
    styles = {}
    for code in EMOJIS:
        png = a / "emoji" / f"{code}.png"
        if not png.exists():
            styles[code] = _render_emoji(code, png)
    print("emojis:", sorted(set(v for v in styles.values() if v)) or "déjà là")
    for wt in ("Black", "ExtraBold"):
        f = a / "fonts" / f"Montserrat-{wt}.ttf"
        if not f.exists():
            subprocess.run(["curl", "-sSLf", "--max-time", "30", "-o", str(f),
                            f"https://raw.githubusercontent.com/JulietaUla/Montserrat/master/fonts/ttf/Montserrat-{wt}.ttf"],
                           check=True)
    yunet = a / "models" / "yunet.onnx"
    if not yunet.exists():
        subprocess.run(["curl", "-sSLf", "--max-time", "60", "-o", str(yunet),
                        "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
                        "face_detection_yunet/face_detection_yunet_2023mar.onnx"], check=True)
    if sys.platform.startswith("linux"):
        fonts = Path.home() / ".fonts"
        fonts.mkdir(exist_ok=True)
        for f in (a / "fonts").glob("*.ttf"):
            (fonts / f.name).write_bytes(f.read_bytes())
        subprocess.run(["fc-cache", "-f"], check=False)
    print("assets ready in", a)


# ============================== render ==============================
def _has_audio(src):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", src], capture_output=True, text=True)
    return bool(r.stdout.strip())


def render(spec_path):
    import cv2
    global FW, FH, RATE, RATE_STR

    sp = Path(spec_path).resolve()
    spec = json.load(open(sp))
    FW, FH = spec.get("decode", [FW, FH])     # 3200x1800 for 4K sources, 1920x1080 for HD
    RATE_STR = str(spec.get("fps", RATE_STR))
    RATE = float(Fraction(RATE_STR))
    rel = lambda p: str((sp.parent / p).resolve())      # noqa: E731
    src, out = rel(spec["src"]), rel(spec["out"])
    assets = Path(rel(spec.get("assets", "assets")))
    work = Path(rel(spec.get("work", "work")))
    work.mkdir(parents=True, exist_ok=True)

    co = spec.get("cold_open")
    segs = [tuple(s) for s in spec["segments"]]
    if spec.get("tighten") and _has_audio(src):   # jump-cut every silence longer than `tighten` seconds
        max_gap = float(spec["tighten"])
        tight = []
        for a, b, spd in segs:
            if spd != 1:
                tight.append((a, b, spd))
                continue
            log = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", src,
                                  "-vn", "-af", f"silencedetect=noise=-38dB:d={max_gap}", "-f", "null", "-"],
                                 capture_output=True, text=True).stderr
            starts = [a + float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
            ends = [a + float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", log)]
            cur = a
            for s0, s1 in zip(starts, ends):
                if s0 - cur > 0.15 and b - s1 > 0.15:
                    tight.append((cur, s0 + 0.08, spd))
                    cur = s1 - 0.06
            tight.append((cur, b, spd))
        segs = [s for s in tight if s[1] - s[0] > 0.15]
        print("tighten:", len(spec["segments"]), "->", len(segs), "segments")
    if co:
        a_v = tuple(co["video"])
        t_f = a_v[1] - a_v[0]
        t_r = t_f + co.get("freeze", 0.3)
        t_m = t_r + t_f / co.get("rewind_speed", 3)
    else:
        a_v, t_f = None, 0.0
        t_r = t_m = 0.0
    total = t_m + sum((b - a) / s for a, b, s in segs)

    def S(s):
        t = t_m
        for a, b, spd in segs:
            if s <= b:
                return t + (max(s, a) - a) / spd
            t += (b - a) / spd
        return t

    def out_to_src(t):
        t -= t_m
        for a, b, spd in segs:
            d = (b - a) / spd
            if t <= d:
                return a + t * spd
            t -= d
        return segs[-1][1]

    def T(ev):
        return ev["o"] if "o" in ev else S(ev["t"])

    shots = spec["shots"]
    cy_default = spec.get("cy", 0.4)

    def reframe(s):
        shot = shots[-1]
        for sh in shots:
            if sh[0] <= s < sh[1]:
                shot = sh
                break
        a, b, k, kfs = shot
        k0 = k1 = kfs[0]
        for i in range(len(kfs) - 1):
            if kfs[i][0] <= s <= kfs[i + 1][0]:
                k0, k1 = kfs[i], kfs[i + 1]
                break
        else:
            if s > kfs[-1][0]:
                k0 = k1 = kfs[-1]
        u = min(max((s - k0[0]) / max(k1[0] - k0[0], 1e-6), 0), 1)
        u = u * u * (3 - 2 * u)
        return (k0[1] + (k1[1] - k0[1]) * u, k0[2] + (k1[2] - k0[2]) * u, k,
                min(max((s - a) / (b - a), 0), 1))

    punch = [(T(p), p["amp"], p.get("shake", 0.0)) for p in spec.get("punch", [])]
    flash = [(T(f), f.get("amp", 0.9)) for f in spec.get("flash", [])]
    if co:
        flash += [(t_f, 0.85), (t_m, 0.5)]
    bw = [(S(a), S(b)) for a, b in spec.get("bw", [])]
    emoji_img = {}
    for e in spec.get("emoji", []):
        img = cv2.imread(str(assets / "emoji" / f"{e['code']}.png"), cv2.IMREAD_UNCHANGED)
        if img is not None and img.ndim == 3 and img.shape[2] == 4:
            emoji_img[e["code"]] = cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)
    emoji = [(T(e), e["code"], e["x"], e["y"], e.get("size", 280), e.get("dur", 1.3))
             for e in spec.get("emoji", []) if e["code"] in emoji_img]

    def env(t, t0, attack=0.07, hold=0.45, release=0.3):
        if t < t0 - 0.02:
            return 0.0
        if t < t0 + attack:
            return min(max((t - t0 + 0.02) / attack, 0), 1)
        if t < t0 + attack + hold:
            return 1.0
        return max(0.0, 1 - (t - t0 - attack - hold) / release)

    def zoom_at(t):
        return 1 + max([amp * env(t, t0) for t0, amp, _ in punch] + [0])

    def shake_at(t):
        sx = sy = 0.0
        for t0, _, amp in punch:
            if amp and t0 <= t < t0 + 0.6:
                d = math.exp(-(t - t0) * 7)
                sx += amp * d * (math.sin(2 * math.pi * 23 * t + 1.3) + 0.5 * math.sin(2 * math.pi * 37 * t))
                sy += amp * d * (math.cos(2 * math.pi * 19 * t + 0.4) + 0.5 * math.sin(2 * math.pi * 31 * t + 2))
        return sx, sy

    def fill(frame, cx, cy, z, sx, sy):
        ch = FH / z
        cw = min(ch * 9 / 16, FW)
        ch = cw * 16 / 9
        x0 = min(max(cx * FW - cw / 2 + sx * cw, 0), FW - cw)
        y0 = min(max(cy * FH - ch / 2 + sy * ch, 0), FH - ch)
        return cv2.resize(frame[int(y0):int(y0 + ch), int(x0):int(x0 + cw)], (W, H),
                          interpolation=cv2.INTER_CUBIC)

    def wide(frame, cx, k, z, sx, sy):
        bg = cv2.resize(fill(frame, cx, 0.5, 1.0, 0, 0), (W // 8, H // 8), interpolation=cv2.INTER_AREA)
        bg = (cv2.resize(cv2.GaussianBlur(bg, (0, 0), 5), (W, H)) * 0.6).astype(np.uint8)
        s = W * k * z / FW
        cw, ch = W / s, min(FH, H / s)
        x0 = min(max(cx * FW - cw / 2 + sx * cw, 0), FW - cw)
        y0 = min(max((FH - ch) / 2 + sy * ch, 0), FH - ch)
        fg = cv2.resize(frame[int(y0):int(y0 + ch), int(x0):int(x0 + cw)], (W, int(ch * s)),
                        interpolation=cv2.INTER_AREA)
        y = max((H - fg.shape[0]) // 2 - 150, 0)
        bg[y:y + fg.shape[0]] = fg[:H - y]
        return bg

    def compose(frame, s, t, extra=0.0):
        cx, zm, k, prog = reframe(s)
        z = zm * (1 + 0.05 * prog + extra) * zoom_at(t)
        sx, sy = shake_at(t)
        return wide(frame, cx, k, z, sx, sy) if k else fill(frame, cx, cy_default, z, sx, sy)

    def overlay(base, rgba, cx, cy, size):
        em = cv2.resize(rgba, (size, size), interpolation=cv2.INTER_AREA)
        x0, y0 = cx - size // 2, cy - size // 2
        x1, y1, x2, y2 = max(x0, 0), max(y0, 0), min(x0 + size, W), min(y0 + size, H)
        if x2 <= x1 or y2 <= y1:
            return base
        e = em[y1 - y0:y2 - y0, x1 - x0:x2 - x0].astype(np.float32)
        al = e[:, :, 3:4] / 255.0
        base[y1:y2, x1:x2] = (base[y1:y2, x1:x2] * (1 - al) + e[:, :, :3] * al).astype(np.uint8)
        return base

    def post(img, t):
        for a, b in bw:
            if a - 0.06 <= t <= b + 0.06:
                g = min(1, (t - a + 0.06) / 0.12, (b + 0.06 - t) / 0.12)
                gray = cv2.cvtColor(cv2.convertScaleAbs(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY), alpha=1.15,
                                                        beta=-12), cv2.COLOR_GRAY2RGB)
                img = cv2.addWeighted(img, 1 - g, gray, g, 0)
        for t0, code, x, y, size, dur in emoji:
            if t0 <= t < t0 + dur:
                u = t - t0
                sc = (min(u / 0.1, 1) * 1.18 - 0.18 * min(max((u - 0.1) / 0.12, 0), 1)) * min(1, (t0 + dur - t) / 0.12)
                if size * sc > 8:
                    img = overlay(img, emoji_img[code], x, int(y + 10 * math.sin(u * 9)), int(size * sc))
        a = max([s0 * math.exp(-(t - t0) * 14) for t0, s0 in flash if t0 <= t < t0 + 0.4] + [0])
        if a > 0.01:
            img = cv2.addWeighted(img, 1 - a, np.full_like(img, 255), a, 0)
        img[0:12, :int(W * t / total)] = (255, 214, 0)
        return img

    def vhs(img, i):
        f = img.astype(np.int16)
        o = np.empty_like(f)
        o[:, :, 0] = np.roll(f[:, :, 0], 12, axis=1)
        o[:, :, 1] = f[:, :, 1]
        o[:, :, 2] = np.roll(f[:, :, 2], -12, axis=1)
        o[::4] = (o[::4] * 0.7).astype(np.int16)
        band = (i * 140) % H
        o[band:band + 70] = np.roll(o[band:band + 70], 40, axis=1) + 35
        o += np.random.default_rng(i).normal(0, 14, o.shape[:2])[:, :, None].astype(np.int16)
        o = o * 0.55 + o.mean(axis=2, keepdims=True) * 0.45
        return np.clip(o, 0, 255).astype(np.uint8)

    def decode(start, dur):
        p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", src,
                              "-t", f"{dur:.3f}", "-vf", f"fps={RATE_STR},scale={FW}:{FH}", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        i, n = 0, FW * FH * 3
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            yield start + i / RATE, np.frombuffer(buf, np.uint8).reshape(FH, FW, 3)
            i += 1
        p.kill()

    v_raw = work / "v_raw.mp4"
    enc = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", RATE_STR, "-i", "-",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p",
                            str(v_raw)], stdin=subprocess.PIPE)
    n_out = 0

    def emit(img):
        nonlocal n_out
        enc.stdin.write(np.ascontiguousarray(img).tobytes())
        n_out += 1

    if co:   # cold open, freeze, rewind
        frames_a, it = [], decode(a_v[0], t_f + 0.2)
        cur = next(it)
        for n in range(round(t_f * RATE)):
            t = n / RATE
            try:
                while cur[0] + 0.5 / RATE < a_v[0] + t:
                    cur = next(it)
            except StopIteration:
                pass
            img = compose(cur[1], a_v[0] + t, t, extra=0.06)
            frames_a.append(img.copy())
            emit(post(img, t))
        last = frames_a[-1]
        nf = round((t_r - t_f) * RATE)
        for n in range(nf):
            zf = 1 + 0.08 * (n + 1) / max(nf, 1)
            big = cv2.resize(last, (int(W * zf), int(H * zf)))
            y0, x0 = (big.shape[0] - H) // 2, (big.shape[1] - W) // 2
            emit(post(big[y0:y0 + H, x0:x0 + W].copy(), t_f + n / RATE))
        rev = frames_a[::-1][::co.get("rewind_speed", 3)]
        for n in range(round((t_m - t_r) * RATE)):
            emit(post(vhs(rev[min(n, len(rev) - 1)], n), t_r + n / RATE))

    it = decode(segs[0][0], segs[-1][1] - segs[0][0] + 0.2)
    cur = next(it)
    for n in range(n_out, round(total * RATE)):
        t = n / RATE
        s = out_to_src(t)
        try:
            while cur[0] + 0.5 / RATE < s:
                cur = next(it)
        except StopIteration:
            pass
        emit(post(compose(cur[1], s, t), t))
    enc.stdin.close()
    enc.wait()

    # ---------------- captions ----------------
    words = []
    for seg in json.load(open(rel(spec["transcript"])))["segments"]:
        for w in seg["words"]:
            tok = w["w"].strip()
            if tok and tok[0] in ",.!?%'-" and words:
                words[-1]["w"] += tok
                words[-1]["e"] = w["e"]
            elif tok:
                words.append({"w": tok, "s": w["s"], "e": w["e"]})
    for a, b, repl in spec.get("fixes", []):
        toks = repl.split()
        st = (b - a) / len(toks)
        words = sorted([w for w in words if not (a <= w["s"] < b)] +
                       [{"w": x, "s": a + i * st, "e": a + (i + 1) * st} for i, x in enumerate(toks)],
                       key=lambda w: w["s"])
    for w in words:   # swears censored in captions only
        for pat, rep in CENSOR.items():
            w["w"] = re.sub(pat, rep, w["w"], flags=re.I)
    timed = []
    if co:
        a0 = co["audio_start"]
        timed += [{"w": w["w"], "s": w["s"] - a0, "e": min(w["e"] - a0, t_f)}
                  for w in words if a0 <= w["s"] and w["e"] <= a0 + t_f + 0.05]
    timed += [{"w": w["w"], "s": S(w["s"]), "e": S(w["e"])}
              for w in words if any(a <= w["s"] < b for a, b, _ in segs)]
    hype = {x.lower() for x in spec.get("emphasis", [])} | {"holy", "wow", "insane", "crazy", "biggest"}
    emph = lambda x: "$" in x or "€" in x or bool(re.search(r"\d", x)) or re.sub(r"[^\w$€-]", "", x.lower()) in hype  # noqa

    chunks, cur_c = [], []
    for i, w in enumerate(timed):
        cur_c.append(w)
        nxt = timed[i + 1] if i + 1 < len(timed) else None
        if (len(cur_c) >= 3 or w["w"][-1:] in ".?!," or nxt is None or nxt["s"] - w["e"] > 0.5
                or (co and w["s"] < t_f <= nxt["s"])):
            chunks.append(cur_c)
            cur_c = []

    def ts(t):
        t = min(max(t, 0), total)
        h, r = divmod(t, 3600)
        m, s = divmod(r, 60)
        return f"{int(h)}:{int(m):02d}:{s:05.2f}"

    esc = lambda x: x.replace("{", "(").replace("}", ")").replace("\\", "")  # noqa: E731
    YEL, GRN, WHT = "&H0000E5FF&", "&H0039FF14&", "&H00FFFFFF&"
    ass = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "",
           "[V4+ Styles]",
           "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
           "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
           "Alignment, MarginL, MarginR, MarginV, Encoding",
           "Style: Cap,Montserrat Black,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,8,4,5,40,40,0,1",
           f"Style: Head,Montserrat Black,{spec.get('header_size', 60)},&H00000000,&H00000000,&H00FFFFFF,&H00000000,"
           "0,0,0,0,100,100,0,0,3,16,0,8,40,40,0,1",
           "Style: Big,Montserrat Black,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,7,5,5,40,40,0,1",
           "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
           f"Dialogue: 6,{ts(0)},{ts(total)},Head,,0,0,0,,{{\\an8\\pos(540,190)\\fscx88\\fscy88"
           f"\\t(0,120,\\fscx106\\fscy106)\\t(120,220,\\fscx100\\fscy100)}}{spec['header']}"]
    if co:
        ass += [f"Dialogue: 7,{ts(t_r)},{ts(t_m)},Big,,0,0,0,,{{\\an5\\pos(540,960)\\fscx90\\fscy90"
                f"\\t(0,120,\\fscx105\\fscy105)}}{co.get('rewind_text', 'MOMENTS EARLIER')}",
                f"Dialogue: 7,{ts(t_r)},{ts(t_m)},Big,,0,0,0,,{{\\an5\\pos(540,800)\\p1\\1c&HFFFFFF&\\bord5"
                "\\3c&H000000&}m 0 45 l 55 0 55 90 m 60 45 l 115 0 115 90{\\p0}"]
    for ci, ch in enumerate(chunks):
        c0 = ch[0]["s"]
        c1 = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else ch[-1]["e"] + 0.3
        c1 = min(max(c1, ch[-1]["e"]), ch[-1]["e"] + 0.6)
        if co and c0 < t_f <= c1:
            c1 = t_f
        tilt = (-2, 2, 0)[ci % 3]
        for wi, w in enumerate(ch):
            w0 = c0 if wi == 0 else w["s"]
            w1 = ch[wi + 1]["s"] if wi + 1 < len(ch) else c1
            if w1 <= w0:
                continue
            parts = []
            for wj, ww in enumerate(ch):
                tok = esc(ww["w"].upper())
                if emph(ww["w"]):
                    sc = "118" if wj == wi else "110"
                    parts.append(f"{{\\c{GRN}\\fscx{sc}\\fscy{sc}}}{tok}{{\\c{WHT}\\fscx100\\fscy100}}")
                elif wj == wi:
                    parts.append(f"{{\\c{YEL}}}{tok}{{\\c{WHT}}}")
                else:
                    parts.append(tok)
            anim = "\\fscx65\\fscy65\\t(0,80,\\fscx112\\fscy112)\\t(80,160,\\fscx100\\fscy100)" if wi == 0 else ""
            ass.append(f"Dialogue: 5,{ts(w0)},{ts(w1)},Cap,,0,0,0,,{{\\an5\\pos(540,1290)\\frz{tilt}{anim}}}"
                       + " ".join(parts))
    (work / "captions.ass").write_text("\n".join(ass), encoding="utf-8")

    # ---------------- audio ----------------
    a_lo = max(min([segs[0][0]] + ([co["audio_start"], a_v[0]] if co else [])) - 1, 0)
    a_hi = max([segs[-1][1]] + ([co["audio_start"] + t_f] if co else [])) + 1
    src_wav = work / "src_audio.wav"
    if _has_audio(src):
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{a_lo:.3f}", "-i", src,
                        "-t", f"{a_hi - a_lo:.3f}", "-vn", "-ac", "2", "-ar", "48000", str(src_wav)], check=True)
    else:
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=48000:cl=stereo", "-t", f"{a_hi - a_lo:.3f}", str(src_wav)], check=True)
    tr = lambda a, b: f"atrim=start={a - a_lo:.3f}:end={b - a_lo:.3f},asetpts=PTS-STARTPTS"  # noqa: E731
    dlg, labels = [], []
    if co:
        a0 = co["audio_start"]
        sp_r = co.get("rewind_speed", 3)
        dlg += [f"[0:a]{tr(a0, a0 + t_f)}[da]",
                f"aevalsrc=0|0:d={t_r - t_f:.3f}:s=48000:c=stereo[df]",
                f"[0:a]{tr(a0, a0 + t_f)},areverse,atempo=2.0,atempo={sp_r / 2:.3f},volume=0.35[dr]"]
        labels += ["[da]", "[df]", "[dr]"]
    for i, (a, b, spd) in enumerate(segs):
        dlg.append(f"[0:a]{tr(a, b)}" + (f",atempo={spd}" if spd != 1 else "") + f"[dm{i}]")
        labels.append(f"[dm{i}]")
    comp = (",acompressor=threshold=0.05:ratio=3:attack=5:release=150:makeup=2"
            if spec.get("compress", True) else "")
    dlg.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1{comp}[dialog]")
    sfx = [(T(x), x["file"], x.get("vol", 0.5), x.get("trim")) for x in spec.get("sfx", [])]
    if co:
        sfx += [(0.0, "synth_whoosh", 0.25, None), (t_f, "shutter", 0.8, None),
                (t_r, "rewind", 0.7, 0.8), (t_m, "whoosh", 0.45, 1.2)]
    sfx = [x for x in sfx if (assets / "sfx" / f"{x[1]}.wav").exists()]
    inputs, mix, mlab = ["-i", str(src_wav)], [], ["[dialog]"]
    for k, (t, name, vol, trim) in enumerate(sfx, start=1):
        inputs += ["-i", str(assets / "sfx" / f"{name}.wav")]
        cut = f",atrim=0:{trim},afade=t=out:st={max(trim - 0.3, 0)}:d=0.3" if trim else ""
        mix.append(f"[{k}:a]aformat=sample_rates=48000:channel_layouts=stereo{cut},"
                   f"adelay=delays={int(max(t, 0) * 1000)}:all=1,volume={vol}[s{k}]")
        mlab.append(f"[s{k}]")
    mix.append(f"{''.join(mlab)}amix=inputs={len(mlab)}:normalize=0:duration=first,"
               "aformat=sample_rates=48000[mix]")
    pre_wav, mix_wav = work / "audio_pre.wav", work / "audio_mix.wav"
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex",
                    ";".join(dlg + mix), "-map", "[mix]", "-t", f"{total:.3f}", "-c:a", "pcm_f32le",
                    str(pre_wav)], check=True)
    # measured two-pass loudness: gain to -14 LUFS, then a true-peak-safe limiter
    meas = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(pre_wav), "-af", "ebur128", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", meas)
    lufs = float(found[-1]) if found else -14.0
    gain = min(-14 - lufs, 30.0)
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(pre_wav), "-af",
                    f"volume={gain:.2f}dB,alimiter=limit=0.84:level=false", "-c:a", "pcm_s16le",
                    str(mix_wav)], check=True)

    # ---------------- grade + mux ----------------
    pops = [(S(a), S(b)) for a, b in spec.get("sat_pops", [])]
    sat = "1.22" + "".join(f"+0.35*between(t,{a:.2f},{b:.2f})" for a, b in pops)
    fq = lambda p: str(p).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")  # noqa: E731
    vf = (f"eq=saturation='{sat}':contrast=1.07:gamma=0.97:eval=frame,vignette=angle=PI/5,"
          f"unsharp=5:5:0.45,ass=filename='{fq(work / 'captions.ass')}':fontsdir='{fq(assets / 'fonts')}'")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(v_raw), "-i", str(mix_wav),
                    "-vf", vf, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                    "-movflags", "+faststart", out], check=True)
    print(f"ok {out} {total:.2f}s frames={n_out} captions={len(chunks)} sfx={len(sfx)}")


if __name__ == "__main__":
    if sys.argv[1] == "setup":
        setup(sys.argv[2])
    else:
        render(sys.argv[2])
