"""Split-screen « histoire + satisfaisant » : en haut le clip horizontal (anecdote, interview, story),
en bas une scène satisfaisante générée en code (satisfying.py), sous-titres mot par mot sur la jointure.
Le cerveau reste accroché à l'histoire, les yeux au contenu satisfaisant -> rétention.

    python split_edit.py render SPEC.json [--4k60] [--fps 60]

Spec (temps "t" = secondes de la SOURCE) :
{
  "src": "video.mp4", "transcript": "transcript.json", "out": "out.mp4", "assets": "assets", "work": "tmp",
  "segments": [[841.3, 846.3], [846.28, 848.55]],     # morceaux gardés, mis bout à bout (jump cuts)
  "split": 0.5,                                        # part de la hauteur pour le haut
  "top": {"zoom": 1.27, "cx": 0.5, "cy": 0.39,         # recadrage (cx peut être [[t, cx], ...])
          "safe": [0, 0, 0.975, 0.80]},                # zone autorisée (exclut sous-titres incrustés, logos)
  "scene": "sable" | "squishy" | "balle", "seed": 3, "scene_db": -11,
  "header": "IS SPACEX JUST\\NA MEMECOIN?", "emphasis": ["trillions", "meme"],
  "punch": [{"t": 843.3, "amp": 0.10}], "emoji": [{"t": 843.3, "code": "1f4b8"}],
  "sfx": [{"t": 843.3, "file": "cash", "vol": 0.5}, {"o": 0.0, "file": "whoosh", "vol": 0.4}]
}
"""
import json
import math
import re
import subprocess
import sys
import wave
from pathlib import Path

import cv2
import numpy as np
import skia

sys.path.insert(0, str(Path(__file__).parent))
import satisfying  # noqa: E402

W, H = 1080, 1920
SR = 48000
YEL, GRN, WHT = (255, 229, 0), (20, 255, 57), (255, 255, 255)
CENSOR = {r"\bfuck": "f*ck", r"\bshit": "sh*t", r"\bbitch": "b*tch", r"\bputain": "p*tain",
          r"\bmerde": "m*rde", r"\bnigg\w*": "***", r"\bcunt": "c*nt"}


def norm(w):
    return re.sub(r"[^\w'$€%-]", "", w.lower())


def load_wav(p):
    with wave.open(str(p)) as wf:
        n, ch, sr, sw = wf.getnframes(), wf.getnchannels(), wf.getframerate(), wf.getsampwidth()
        raw = wf.readframes(n)
    x = np.frombuffer(raw, {2: np.int16, 4: np.int32}[sw]).astype(np.float32) / (32768.0 if sw == 2 else 2 ** 31)
    x = x.reshape(-1, ch)
    if ch == 1:
        x = np.repeat(x, 2, 1)
    if sr != SR:
        idx = np.arange(0, len(x), sr / SR)
        x = x[np.minimum(idx.astype(int), len(x) - 1)]
    return x[:, :2]


def ffprobe_size(src):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0", str(src)], capture_output=True, text=True)
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def has_audio(src):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(src)], capture_output=True, text=True)
    return bool(r.stdout.strip())


def interp(keys, t):
    """keys = [[t, v], ...] ou nombre."""
    if not isinstance(keys, list):
        return float(keys)
    if len(keys) == 1:
        return float(keys[0][1])
    ts = [k[0] for k in keys]
    if t <= ts[0]:
        return float(keys[0][1])
    if t >= ts[-1]:
        return float(keys[-1][1])
    i = int(np.searchsorted(ts, t)) - 1
    (t0, v0), (t1, v1) = keys[i][:2], keys[i + 1][:2]
    u = (t - t0) / max(t1 - t0, 1e-6)
    u = u * u * (3 - 2 * u)
    return v0 + (v1 - v0) * u


def render(spec_path, k4=False, fps_override=None):
    spec = json.loads(Path(spec_path).read_text())
    src = spec["src"]
    assets = Path(spec.get("assets", "assets"))
    work = Path(spec.get("work", Path(spec["out"]).with_suffix("")))
    work.mkdir(parents=True, exist_ok=True)
    S = 2 if k4 else 1
    fps = int(fps_override or (60 if k4 else spec.get("fps", 30)))
    OW, OH = W * S, H * S
    TH = int(round(H * spec.get("split", 0.5)))         # hauteur du haut (repère 1080x1920)
    BH = H - TH
    segs = [list(map(float, s[:2])) for s in spec["segments"]]
    offs = np.concatenate([[0], np.cumsum([b - a for a, b in segs])])
    total = float(offs[-1])
    nfr = int(round(total * fps))

    def s2o(t):            # temps source -> temps de sortie (None si coupé)
        for (a, b), o in zip(segs, offs):
            if a - 0.05 <= t <= b + 0.05:
                return o + min(max(t - a, 0), b - a)
        return None

    def o2s(T):
        i = int(np.clip(np.searchsorted(offs, T, side="right") - 1, 0, len(segs) - 1))
        return segs[i][0] + (T - offs[i])

    def when(ev):
        if "o" in ev:
            return float(ev["o"])
        return s2o(float(ev["t"]))

    # ---------------- mots / sous-titres ----------------
    words = []
    tr = json.loads(Path(spec["transcript"]).read_text())
    allw = []
    for s in tr["segments"]:
        for w in s.get("words", []):
            core = w["w"].strip()
            if allw and core and (not w["w"].startswith(" ") or all(not ch.isalnum() for ch in core)):
                allw[-1] = dict(allw[-1], w=allw[-1]["w"] + core, e=w["e"])
            else:
                allw.append(dict(w))
    for si, (a, b) in enumerate(segs):
        for w in allw:
            mid = (w["s"] + w["e"]) / 2
            if a - 0.02 <= mid <= b + 0.02:
                txt = w["w"].strip()
                for pat, rep in CENSOR.items():
                    txt = re.sub(pat, rep, txt, flags=re.I)
                if txt:
                    words.append({"w": txt, "s": offs[si] + max(w["s"] - a, 0), "e": offs[si] + min(w["e"] - a, b - a),
                                  "seg": si})
    words.sort(key=lambda w: w["s"])
    emph = {norm(x) for x in spec.get("emphasis", [])}
    chunks, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if (len(cur) >= 3 or w["w"][-1:] in ".?!," or nxt is None or nxt["s"] - w["e"] > 0.5
                or nxt["seg"] != w["seg"] or len(" ".join(x["w"] for x in cur)) > 16):
            chunks.append(cur)
            cur = []
    timed = []
    for ci, ch in enumerate(chunks):
        c0 = ch[0]["s"]
        c1 = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else ch[-1]["e"] + 0.4
        c1 = min(max(c1, ch[-1]["e"]), ch[-1]["e"] + 0.6)
        timed.append((c0, c1, ch))

    # ---------------- ressources ----------------
    font_path = assets / "fonts" / "Montserrat-Black.ttf"
    tf = skia.Typeface.MakeFromFile(str(font_path)) if font_path.exists() else skia.Typeface("Arial", skia.FontStyle.Bold())
    emo_cache = {}

    def emoji_img(code):
        if code not in emo_cache:
            p = assets / "emoji" / f"{code}.png"
            if p.exists():
                a = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
                a = cv2.cvtColor(a, cv2.COLOR_BGRA2RGBA) if a.shape[2] == 4 else cv2.cvtColor(a, cv2.COLOR_BGR2RGBA)
                emo_cache[code] = skia.Image.fromarray(np.ascontiguousarray(a), colorType=skia.kRGBA_8888_ColorType)
            else:
                emo_cache[code] = None
        return emo_cache[code]

    # ---------------- recadrage du haut ----------------
    DW, DH = ffprobe_size(src)
    if max(DW, DH) > 2600:                     # 4K : on décode en 2560 pour la vitesse
        k = 2560 / max(DW, DH)
        DW, DH = int(DW * k) // 2 * 2, int(DH * k) // 2 * 2
    top = spec.get("top", {})
    zoom0 = float(top.get("zoom", 1.0))
    safe = top.get("safe", [0, 0, 1, 1])
    sx0, sy0, sx1, sy1 = safe[0] * DW, safe[1] * DH, safe[2] * DW, safe[3] * DH
    aspect = W / TH

    punches = [(when(p), float(p.get("amp", 0.1)), float(p.get("shake", 0.0))) for p in spec.get("punch", [])]
    punches = [p for p in punches if p[0] is not None]
    flashes = [when(f) for f in spec.get("flash", [])]
    flashes = [f for f in flashes if f is not None]

    def env(T, t0, a=0.06, hold=0.35, r=0.35):
        d = T - t0
        if d < 0:
            return 0.0
        if d < a:
            return d / a
        if d < a + hold:
            return 1.0
        return max(1 - (d - a - hold) / r, 0.0)

    def crop_top(frame, T):
        ts = o2s(T)
        z = zoom0 + sum(amp * env(T, t0) for t0, amp, _ in punches) + 0.025 * (T / max(total, 1))
        shk = sum(sh * env(T, t0, 0.02, 0.25, 0.3) for t0, _, sh in punches)
        cx = interp(top.get("cx", 0.5), ts) * DW
        cy = interp(top.get("cy", 0.5), ts) * DH
        if shk:
            cx += math.sin(T * 91) * shk * DW
            cy += math.cos(T * 77) * shk * DH
        ch = DH / z
        cw = ch * aspect
        if cw > sx1 - sx0:
            cw = sx1 - sx0
            ch = cw / aspect
        if ch > sy1 - sy0:
            ch = sy1 - sy0
            cw = ch * aspect
        x0 = float(np.clip(cx - cw / 2, sx0, sx1 - cw))
        y0 = float(np.clip(cy - ch / 2, sy0, sy1 - ch))
        k = (W * S) / cw
        M = np.array([[k, 0, -x0 * k], [0, k, -y0 * k]], np.float32)
        out = cv2.warpAffine(frame, M, (W * S, TH * S), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        g = top.get("grade", 1)
        if g:
            out = cv2.convertScaleAbs(out, alpha=1.08, beta=6)
        return out

    # ---------------- décodeur (segment par segment) ----------------
    def frames():
        for (a, b), o0 in zip(segs, offs):
            n0, n1 = int(round(o0 * fps)), int(round((o0 + b - a) * fps))
            n = n1 - n0
            p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{a:.3f}", "-i", src,
                                  "-t", f"{b - a + 0.5:.3f}", "-vf", f"fps={fps},scale={DW}:{DH}", "-f", "rawvideo",
                                  "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            last = None
            for _ in range(n):
                buf = p.stdout.read(DW * DH * 3)
                if len(buf) == DW * DH * 3:
                    last = np.frombuffer(buf, np.uint8).reshape(DH, DW, 3)
                yield last if last is not None else np.zeros((DH, DW, 3), np.uint8)
            p.stdout.close()
            p.kill()
            p.wait()

    # ---------------- scène satisfaisante ----------------
    scene = satisfying.make_scene(spec.get("scene", "sable"), W, BH, int(spec.get("seed", 1)), S)
    scene.prewarm(float(spec.get("prewarm", scene.prewarm_s)), fps)

    # ---------------- encodeur ----------------
    arr = np.zeros((OH, OW, 4), np.uint8)
    arr[..., 3] = 255
    surf = skia.Surface(arr)
    cv = surf.getCanvas()
    vid = work / "video.mp4"
    enc = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
                            "-s", f"{OW}x{OH}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "18" if not k4 else "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                            str(vid)], stdin=subprocess.PIPE)

    hdr = spec.get("header", "").replace("\\N", "\n").split("\n")
    hdr = [x for x in hdr if x.strip()]
    hsize = float(spec.get("header_size", 60))
    hfont = skia.Font(tf, hsize)
    emojis = [(when(e), e) for e in spec.get("emoji", [])]
    emojis = [(t, e) for t, e in emojis if t is not None]

    def draw_text(c, txt, x, y, font, col, stroke=14, shadow=True):
        if shadow:
            c.drawString(txt, x + 3, y + 7, font, skia.Paint(Color=skia.Color(0, 0, 0, 140), AntiAlias=True,
                                                             MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 5)))
        c.drawString(txt, x, y, font, skia.Paint(Color=skia.ColorBLACK, AntiAlias=True, Style=skia.Paint.kStroke_Style,
                                                 StrokeWidth=stroke, StrokeJoin=skia.Paint.kRound_Join))
        c.drawString(txt, x, y, font, skia.Paint(Color=skia.Color(*col), AntiAlias=True))

    def draw_captions(c, T):
        cur = None
        for ci, (c0, c1, ch) in enumerate(timed):
            if c0 <= T < c1:
                cur = (ci, c0, ch)
                break
        if cur is None:
            return
        ci, c0, ch = cur
        act = 0
        for wi, w in enumerate(ch):
            if T >= w["s"] - 0.02:
                act = wi
        toks = [w["w"].upper() for w in ch]
        size = 90.0
        while True:
            fonts = [skia.Font(tf, size * (1.1 if norm(w["w"]) in emph else 1.0)) for w in ch]
            widths = [f.measureText(t) for f, t in zip(fonts, toks)]
            sp = size * 0.36
            tot = sum(widths) + sp * (len(toks) - 1)
            if tot <= 1000 or size < 50:
                break
            size *= 0.92
        d = T - c0
        sc = 0.65 + (1.12 - 0.65) * (d / 0.08) if d < 0.08 else (1.12 - 0.12 * min((d - 0.08) / 0.08, 1))
        tilt = (-2, 2, 0)[ci % 3]
        c.save()
        c.translate(W / 2, TH)
        c.rotate(tilt)
        c.scale(sc, sc)
        x = -tot / 2
        y = size * 0.36
        for wi, (tok, f, wd) in enumerate(zip(toks, fonts, widths)):
            col = GRN if norm(ch[wi]["w"]) in emph else (YEL if wi == act else WHT)
            draw_text(c, tok, x, y, f, col)
            x += wd + sp
        c.restore()

    def draw_header(c, T):
        if not hdr:
            return
        sc = 0.88 + 0.18 * (T / 0.12) if T < 0.12 else (1.06 - 0.06 * min((T - 0.12) / 0.1, 1))
        lh = hsize * 1.18
        widths = [hfont.measureText(l) for l in hdr]
        bw = max(widths) + 44
        bh = lh * len(hdr) + 22
        y0 = 54
        c.save()
        c.translate(W / 2, y0 + bh / 2)
        c.scale(sc, sc)
        c.drawRoundRect(skia.Rect(-bw / 2 + 4, -bh / 2 + 8, bw / 2 + 4, bh / 2 + 8), 18, 18,
                        skia.Paint(Color=skia.Color(0, 0, 0, 90), AntiAlias=True,
                                   MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 8)))
        c.drawRoundRect(skia.Rect(-bw / 2, -bh / 2, bw / 2, bh / 2), 18, 18, skia.Paint(Color=skia.ColorWHITE,
                                                                                      AntiAlias=True))
        for i, (l, wd) in enumerate(zip(hdr, widths)):
            c.drawString(l, -wd / 2, -bh / 2 + 11 + lh * i + hsize * 0.93, hfont,
                         skia.Paint(Color=skia.ColorBLACK, AntiAlias=True))
        c.restore()

    def draw_emojis(c, T):
        for t0, e in emojis:
            d = T - t0
            dur = float(e.get("dur", 1.3))
            if not (0 <= d < dur):
                continue
            img = emoji_img(e["code"])
            if img is None:
                continue
            if d < 0.12:
                k = 1.18 * d / 0.12
            elif d < 0.24:
                k = 1.18 - 0.18 * (d - 0.12) / 0.12
            else:
                k = 1.0
            a = 1.0 if d < dur - 0.2 else (dur - d) / 0.2
            size = float(e.get("size", 230)) * k
            x, y = float(e.get("x", 850)), float(e.get("y", TH - 230))
            c.save()
            c.translate(x, y)
            c.rotate(math.sin(d * 9) * 8)
            p = skia.Paint(AntiAlias=True)
            p.setAlphaf(max(min(a, 1), 0))
            c.drawImageRect(img, skia.Rect(-size / 2, -size / 2, size / 2, size / 2),
                            skia.SamplingOptions(skia.FilterMode.kLinear), p)
            c.restore()

    def draw_seam(c, T):
        c.drawRect(skia.Rect(0, TH - 5, W, TH + 5), skia.Paint(Color=skia.Color(0, 0, 0, 150)))
        c.drawRect(skia.Rect(0, TH - 4, W * min(T / total, 1), TH + 4), skia.Paint(
            Shader=skia.GradientShader.MakeLinear([(0, 0), (W, 0)], [skia.Color(255, 255, 255), skia.Color(*YEL)])))

    fr = frames()
    sc_dt = 1 / fps
    for i in range(nfr):
        T = i / fps
        f = next(fr)
        arr[:TH * S, :, :3] = crop_top(f, T)
        arr[:TH * S, :, 3] = 255
        cv.save()
        cv.scale(S, S)
        cv.save()
        cv.translate(0, TH)
        cv.clipRect(skia.Rect(0, 0, W, BH))
        scene.step(sc_dt)
        scene.draw(cv)
        cv.restore()
        fl = sum(max(1 - (T - t0) / 0.22, 0) for t0 in flashes if T >= t0)
        if fl > 0:
            cv.drawRect(skia.Rect(0, 0, W, TH), skia.Paint(Color=skia.Color(255, 255, 255, int(min(fl, 1) * 170))))
        draw_seam(cv, T)
        draw_emojis(cv, T)
        draw_header(cv, T)
        draw_captions(cv, T)
        cv.restore()
        enc.stdin.write(arr.tobytes())
        if i % (fps * 5) == 0:
            print(f"frame {i}/{nfr}", flush=True)
    enc.stdin.close()
    enc.wait()

    # ---------------- audio ----------------
    n = int(total * SR) + 1
    voice = np.zeros((n, 2), np.float32)
    if has_audio(src):
        fade = int(0.008 * SR)
        for (a, b), o in zip(segs, offs):
            raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{a:.3f}", "-i", src,
                                  "-t", f"{b - a:.3f}", "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
                                 capture_output=True, check=True).stdout
            x = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
            if len(x) > 2 * fade:
                x[:fade] *= np.linspace(0, 1, fade)[:, None]
                x[-fade:] *= np.linspace(1, 0, fade)[:, None]
            i0 = int(o * SR)
            m = min(len(x), n - i0)
            voice[i0:i0 + m] += x[:m]
    sat = scene.audio(total).astype(np.float32)
    sat = np.repeat(sat[:len(voice), None], 2, 1)
    if len(sat) < n:
        sat = np.pad(sat, ((0, n - len(sat)), (0, 0)))

    def rms(x):
        x = x[:, 0]
        blk = x[:len(x) // 4800 * 4800].reshape(-1, 4800)
        r = np.sqrt((blk ** 2).mean(1))
        r = r[r > 1e-4]
        return float(np.median(r)) if r.size else 0.0

    vr, sr_ = rms(voice), rms(sat)
    gain = (10 ** (float(spec.get("scene_db", -11)) / 20) * vr / sr_) if (vr > 0 and sr_ > 0) else 0.15
    mix = voice + sat * gain
    for ev in spec.get("sfx", []):
        t0 = when(ev)
        p = assets / "sfx" / f"{ev['file']}.wav"
        if t0 is None or not p.exists():
            continue
        x = load_wav(p) * float(ev.get("vol", 0.5))
        i0 = int(t0 * SR)
        m = min(len(x), n - i0)
        if m > 0:
            mix[i0:i0 + m] += x[:m]
    mix = np.clip(mix, -1, 1)
    wav = work / "mix.wav"
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((mix * 32767).astype(np.int16).tobytes())
    out = Path(spec["out"])
    if k4:
        out = out.parent / "4k60" / f"{out.stem}_4k60.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    def lufs(chain):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav), "-af", chain + ",ebur128",
                            "-f", "null", "-"], capture_output=True, text=True)
        m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
        return float(m[-1]) if m else None

    # -14 LUFS : compresseur doux + gain + limiteur -1.5 dBTP, gain ajusté en 3 mesures
    g, ln = 0.0, "anull"
    for _ in range(3):
        ln = f"acompressor=threshold=-24dB:ratio=3:attack=8:release=120,volume={g:.2f}dB,alimiter=limit=0.84:level=false"
        cur = lufs(ln)
        if cur is None or abs(cur + 14) < 0.4:
            break
        g += -14 - cur
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(vid), "-i", str(wav),
                    "-af", ln, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)], check=True)
    print("ok", out, f"{total:.1f}s")
    return out


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "render":
        fo = None
        if "--fps" in sys.argv:
            fo = int(sys.argv[sys.argv.index("--fps") + 1])
        render(sys.argv[2], k4="--4k60" in sys.argv, fps_override=fo)
    else:
        print(__doc__)
