#!/usr/bin/env python3
"""Clip Factory — dépose des vidéos (ou des liens) dans l'inbox, récupère des shorts viraux prêts à poster.

    factory.py run                      # traite tout ce qui attend dans l'inbox (lancé par launchd)
    factory.py file VIDEO [--gameplay | --split [--scene sable|squishy|balle]]  # traite une vidéo tout de suite

Modes : inbox/ = plein écran qui suit les visages | inbox/gameplay = jeu sur fond flou |
inbox/split = split-screen « histoire en haut + contenu satisfaisant généré en code en bas » (split_edit.py).

Pipeline : liens -> yt-dlp | audio -> transcription (faster-whisper, mots horodatés) | énergie audio + mots
"hype" -> moments candidats | Claude Code (abo Pro, `claude -p`) choisit les meilleurs + écrit le titre |
détection visages -> recadrage 9:16 ou mise en page gameplay | rendu house style (viral_edit.py) |
~/Movies/ClipFactory/a-poster/*.mp4 + légende .txt + notification.
"""
import fcntl
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "clipfactory"
ASSETS = Path(os.environ.get("CLIPFACTORY_ASSETS", ROOT / "assets"))
HOME = Path(os.environ.get("CLIPFACTORY_HOME", Path.home() / "Movies" / "ClipFactory"))
INBOX, OUT, DONE = HOME / "inbox", HOME / "a-poster", HOME / "traites"
WORK, LOGS = HOME / ".work", HOME / ".logs"
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".flv", ".ts"}
PY = sys.executable

DEFAULT_CFG = {
    "clips_par_video": 3,
    "clips_max_par_video": 6,
    "duree_clip": [16, 30],
    "whisper_model": "small",
    "langue": "auto",
    "langue_titres": "auto",
    "utiliser_claude": True,
    "fps": "30",
    "qualite_max": 2160,
    "notifications": True,
    "hashtags_fr": "#pourtoi #viral #fyp",
    "hashtags_en": "#fyp #viral #shorts",
    "duree_split": [25, 60],
    "scene_split": "auto",
    "scenes_split": ["sable", "squishy", "balle"],
    "fps_split": 60,
    "split_bas_masque": 0.0,
    "titres_secours_fr": ["ATTENDS LA FIN…\\NPERSONNE L'A VU VENIR", "IL A VRAIMENT FAIT ÇA…\\NREGARDE BIEN",
                          "ÇA DEVAIT PAS FINIR\\NCOMME ÇA…"],
    "titres_secours_en": ["WAIT FOR IT…\\NNOBODY SAW THIS COMING", "HE ACTUALLY DID IT…\\NWATCH CLOSELY",
                          "THIS WAS NOT\\NSUPPOSED TO HAPPEN"],
}
HYPE = {"omg", "oh", "what", "wait", "no", "nope", "bro", "yo", "yes", "holy", "wtf", "insane", "crazy",
        "god", "dude", "go", "lets", "let's", "noo", "nooo", "noooo", "haha", "hahaha", "lol", "damn",
        "quoi", "non", "putain", "mdr", "ptdr", "wesh", "ouais", "allez", "vas-y", "incroyable", "jamais",
        "frérot", "frero", "mec", "oula", "ohlala", "aïe", "ah", "hein", "sérieux", "dinguerie", "chaud",
        "fuck", "shit", "merde"}
MONEY = {"money", "cash", "dollars", "dollar", "euros", "euro", "argent", "thune", "million", "millions",
         "k", "$", "€", "paid", "pay", "payé", "prix", "price"}
HUH = {"what", "huh", "quoi", "hein", "comment", "pardon", "wait"}
LAUGH = {"haha", "hahaha", "lol", "mdr", "ptdr", "lmao", "xd"}
EMOJI_MEANING = {"1f480": "skull (dead/fail)", "1f62d": "loudly crying", "1f92f": "mind blown",
                 "1f602": "tears of joy", "1f631": "screaming", "1f525": "fire", "1f633": "flushed",
                 "1f440": "eyes", "1f4b8": "money flying", "1f6a8": "siren", "1f62e": "open mouth",
                 "1f973": "party", "1f4af": "100", "1f921": "clown", "1f60e": "cool", "1f3c3": "runner"}


# ------------------------------------------------------------------ utils
def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    p = HOME / "config.json"
    if p.exists():
        try:
            cfg.update(json.loads(p.read_text()))
        except Exception as e:
            log(f"config.json illisible ({e}) -> réglages par défaut")
    return cfg


def notify(cfg, title, msg):
    if not cfg.get("notifications") or sys.platform != "darwin":
        return
    m = msg.replace('"', "'")
    subprocess.run(["osascript", "-e", f'display notification "{m}" with title "{title}"'], check=False)


def slug(s, n=40):
    s = re.sub(r"[^\w\- ]+", "", s, flags=re.UNICODE).strip().replace(" ", "-")
    return (s or "clip")[:n]


def probe(src):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                        "-of", "json", str(src)], capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if not v:
        raise ValueError("pas de piste vidéo")
    has_a = any(s["codec_type"] == "audio" for s in d["streams"])
    return {"w": int(v["width"]), "h": int(v["height"]), "dur": float(d["format"]["duration"]), "audio": has_a}


def decode_size(w, h):
    if max(w, h) > 2600:                       # 4K -> 3200 de large (comme le skill), ratio conservé
        k = 3200 / max(w, h)
        w, h = w * k, h * k
    return [int(w) // 2 * 2, int(h) // 2 * 2]


def stable(p, quiet=30):
    """Un enregistrement OBS en cours grossit encore : on attend qu'il soit figé."""
    try:
        return time.time() - p.stat().st_mtime > quiet
    except FileNotFoundError:
        return False


def ensure_deps():
    """Dépendances du mode split ajoutées après l'installation : installées toutes seules au besoin."""
    missing = []
    for mod, pkg in (("skia", "skia-python"), ("scipy", "scipy")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        log(f"installation de {' '.join(missing)} (une seule fois)…")
        subprocess.run([PY, "-m", "pip", "install", "-q", *missing], check=False)


# ------------------------------------------------------------------ liens
def fetch_links(cfg):
    for lst in list(INBOX.glob("*.txt")) + list((INBOX / "gameplay").glob("*.txt")) + list((INBOX / "split").glob("*.txt")):
        lines, changed = lst.read_text().splitlines(), False
        for i, line in enumerate(lines):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            url, section = parts[0], (parts[1] if len(parts) > 1 else None)
            if not re.match(r"https?://", url):
                continue
            q = int(cfg.get("qualite_max", 2160))
            cmd = ["yt-dlp", "--no-playlist", "--no-warnings", "-q", "--merge-output-format", "mp4",
                   "-f", f"bv*[height<={q}][ext=mp4]+ba[ext=m4a]/bv*[height<={q}]+ba/b",
                   "-o", str(lst.parent / ".dl" / "%(title).70s [%(id)s].%(ext)s")]
            if section:                        # ex: "URL 12:30-15:00" pour un live de 3 h
                cmd += ["--download-sections", f"*{section}"]
            log(f"téléchargement {url} {section or ''}")
            (lst.parent / ".dl").mkdir(exist_ok=True)
            ok = subprocess.run(cmd + [url]).returncode == 0
            lines[i] = f"# {'ok' if ok else 'ERREUR'} {datetime.now():%d/%m %H:%M} {line}"
            changed = True
            for f in [x for x in (lst.parent / ".dl").iterdir() if x.suffix.lower() in VIDEO_EXT]:
                f.rename(lst.parent / f.name)
                past = time.time() - 120          # fichier complet : pas besoin d'attendre qu'il « refroidisse »
                os.utime(lst.parent / f.name, (past, past))
        if changed:
            lst.write_text("\n".join(lines) + "\n")


# ------------------------------------------------------------------ analyse audio / texte
def load_audio(src, info):
    if not info["audio"]:
        return np.zeros(int(info["dur"] * 16000), np.float32)
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(src), "-map", "0:a:0",
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def transcribe(samples, cfg):
    if samples.size == 0 or float(np.abs(samples).max(initial=0)) < 1e-4:
        return [], cfg.get("langue") if cfg.get("langue") != "auto" else "fr"
    from faster_whisper import WhisperModel
    model = WhisperModel(cfg["whisper_model"], device="cpu", compute_type="int8")
    lang = None if cfg.get("langue", "auto") == "auto" else cfg["langue"]
    segments, info = model.transcribe(samples, beam_size=1, word_timestamps=True, vad_filter=True,
                                      condition_on_previous_text=False, language=lang)
    data = []
    for seg in segments:
        words = merge_tokens([{"w": w.word, "s": round(w.start, 2), "e": round(w.end, 2)} for w in (seg.words or [])])
        data.append({"s": round(seg.start, 2), "e": round(seg.end, 2), "t": seg.text.strip(), "words": words})
    return data, info.language


def merge_tokens(words):
    """Whisper coupe « l'affaire » en « l » + « 'affaire » : un jeton sans espace devant (ou de la
    ponctuation seule) est recollé au mot d'avant, sinon les sous-titres affichent « L 'AFFAIRE » ou « ! »."""
    out = []
    for w in words:
        raw = w["w"]
        core = raw.strip()
        if out and core and (not raw.startswith(" ") or all(not ch.isalnum() for ch in core)):
            out[-1] = {"w": out[-1]["w"] + core, "s": out[-1]["s"], "e": w["e"]}
        else:
            out.append(dict(w))
    return out


def envelope_db(samples, hop=0.25):
    n = int(16000 * hop)
    k = len(samples) // n
    if k == 0:
        return np.full(1, -90.0)
    rms = np.sqrt(np.mean(samples[:k * n].reshape(k, n) ** 2, axis=1))
    return 20 * np.log10(rms + 1e-5)


def smooth(x, w):
    w = max(int(w), 1)
    return np.convolve(x, np.ones(w) / w, mode="same")


def norm_tok(w):
    return re.sub(r"[^\w'$€-]", "", w.lower())


def all_words(segs):
    return [w for s in segs for w in s["words"]]


def candidates(db, segs, dur, cfg, k_max=10):
    """Moments forts = pics d'énergie au-dessus du niveau local + mots hype + débit de parole."""
    hop = 0.25
    sec = len(db) * hop
    per_s = np.array([db[int(i / hop):int((i + 1) / hop)].max(initial=-90) for i in range(int(sec))]) \
        if sec >= 1 else np.array([db.max()])
    n = len(per_s)
    base = np.array([np.median(per_s[max(0, i - 30):i + 30]) for i in range(n)])
    excess = np.clip(smooth(per_s, 2) - base, 0, 25)
    hype = np.zeros(n)
    rate = np.zeros(n)
    words = all_words(segs)
    for w in words:
        i = int(w["s"])
        if 0 <= i < n:
            rate[i] += 1
            tok = norm_tok(w["w"])
            if tok in HYPE or tok in LAUGH:
                hype[i] += 1.0
            if "!" in w["w"] or "?" in w["w"]:
                hype[i] += 0.5
    score = excess + 2.5 * smooth(hype, 5) * 5 + 0.6 * np.clip(smooth(rate, 5), 0, 4)
    lo, hi = cfg["duree_clip"]
    if dur < hi + 6:                            # vidéo déjà courte : un seul moment
        p = float(np.argmax(score)) + 0.5 if n else dur / 2
        return [make_window(0, p, segs, dur, cfg, whole=True)]
    order = np.argsort(-score)
    picked = []
    for i in order:
        t = float(i) + 0.5
        if t < lo * 0.6 or t > dur - 2:
            continue
        if any(abs(t - c) < max(45, hi + 10) for c in picked):
            continue
        if score[i] <= 0.5:
            break
        picked.append(t)
        if len(picked) >= k_max:
            break
    if not picked:                              # vidéo muette / plate : fenêtres réparties sur la durée
        k = int(min(max(dur // (hi + 15), 1), 4))
        picked = [float(x) for x in np.linspace(hi - 4, dur - 4, k)]
    cands = [make_window(j, t, segs, dur, cfg) for j, t in enumerate(picked)]
    for c in cands:
        c["score"] = round(float(score[min(int(c["peak"]), n - 1)]), 2)
        c["boost_db"] = round(float(excess[min(int(c["peak"]), n - 1)]), 1)
    return cands


def make_window(cid, peak, segs, dur, cfg, whole=False):
    lo, hi = cfg["duree_clip"]
    if whole:
        a, b = 0.0, dur
    else:
        a, b = max(peak - (hi - 6), 0.0), min(peak + 3.0, dur)
        starts = [s["s"] for s in segs if peak - (hi - 4) <= s["s"] <= peak - (lo - 3)]
        if starts:                              # commencer sur un début de phrase
            a = min(starts)
        ends = [s["e"] for s in segs if peak + 1.0 <= s["e"] <= peak + 6.0]
        if ends:                                # finir sur la chute
            b = min(max(ends) + 0.3, dur)
    text = " ".join(w["w"].strip() for w in all_words(segs) if a <= w["s"] < b)
    return {"id": cid, "start": round(a, 2), "end": round(b, 2), "peak": round(peak, 2), "text": text[:900]}


# ------------------------------------------------------------------ cerveau (Claude Code, abo Pro)
def claude_bin():
    for p in (shutil.which("claude"), str(Path.home() / ".local/bin/claude"), "/opt/homebrew/bin/claude"):
        if p and Path(p).exists():
            return p
    return None


def parse_picks(text):
    """JSON de Claude, tolérant : il écrit parfois « \\N » avec un seul antislash (échappement invalide)."""
    i = text.find("[")
    if i < 0:
        return None
    s = re.sub(r"\\(.)", lambda m: m.group(0) if m.group(1) in '"\\/bfnrtu' else "\\\\" + m.group(1),
               text[i:], flags=re.S)
    try:
        obj, _ = json.JSONDecoder().raw_decode(s)
    except ValueError:
        return None
    return obj if isinstance(obj, list) else None


def brain(cands, n, lang, cfg, name, work, mode=None):
    hl = cfg.get("langue_titres", "auto")
    hl = lang if hl == "auto" else hl
    picks = None
    cl = claude_bin() if cfg.get("utiliser_claude", True) else None
    has_text = any(len(c["text"].split()) > 6 for c in cands)
    if cl and has_text:
        prompt = (
            "You select viral short-form moments (TikTok / YouTube Shorts / Reels) from a video.\n"
            f"Source file: {name}. Candidate moments below (JSON): id, window start/end (s), peak (s), "
            "loudness boost (dB) and the transcript of the window.\n"
            f"Pick the {n} best candidates. Judge like a tired scroller who has already seen 20 videos: "
            + ("FORMAT: split-screen, the clip plays on top of satisfying footage, so the viewer stays for the STORY. "
               "Prefer anecdotes, hot takes and explanations with a clear setup and payoff (a surprising fact, a "
               "story with an ending, a contrarian opinion) that make sense without context. The header is a "
               "curiosity question or promise the clip answers (e.g. 'IS SPACEX JUST\\NA MEMECOIN?'). "
               "Use start/end so the clip begins where the story begins (who/what is introduced, never "
               "mid-story) and ends right after the punchline or the reveal, not on leftover reactions; "
               "25 to 60 s is fine for a story. "
               if mode == "split" else "")
            + "strongest payoff wins (reveal, twist, genuine reaction, punchline, fail, clutch, shocking number). "
            "Skip anything that needs context to be understood or would score under 5/10.\n"
            "Return ONLY a JSON array, no prose, no code fence. Each item:\n"
            '{"id": int, "score": 1-10, "header": "LINE ONE\\\\NLINE TWO", "emphasis": ["word", ...], '
            '"emoji": "code", "caption": "...", "start": number (optional), "end": number (optional)}\n'
            "Rules: header = 2 lines max, each <= 24 characters, uppercase, no emoji, an ironic or curiosity hook "
            "that names who/what and makes the payoff feel intended (never clickbait the clip does not deliver). "
            "emphasis = up to 6 single words copied from the transcript (numbers, money, key nouns). "
            f"emoji = one code from {json.dumps(EMOJI_MEANING)}. "
            "caption = one line written like a clip page (not an ad) + 3 to 5 hashtags. "
            "start/end = optional tighter window inside the given one (story must be 12-30 s and end right after "
            f"the payoff). Write header and caption in language: {hl}.\n\nCANDIDATES:\n"
            + json.dumps(cands, ensure_ascii=False))
        (work / "brain_prompt.txt").write_text(prompt)
        try:
            r = subprocess.run([cl, "-p", "--output-format", "text"], input=prompt, capture_output=True,
                               text=True, timeout=300, cwd=str(work))
            (work / "brain_answer.txt").write_text(r.stdout + "\n--- stderr ---\n" + r.stderr)
            parsed = parse_picks(r.stdout)
            if parsed:
                picks = [p for p in parsed if isinstance(p, dict) and "id" in p]
                ids = {c["id"] for c in cands}
                picks = [p for p in picks if p["id"] in ids][:n]
                log(f"Claude a choisi {[(p['id'], p.get('score')) for p in picks]}")
        except Exception as e:
            log(f"Claude indisponible ({e}) -> sélection automatique")
            picks = None
    if not picks:
        heads = cfg["titres_secours_fr"] if hl == "fr" else cfg["titres_secours_en"]
        tags = cfg["hashtags_fr"] if hl == "fr" else cfg["hashtags_en"]
        picks = []
        for c in sorted(cands, key=lambda c: -c.get("score", 0))[:n]:
            h = random.choice(heads)
            picks.append({"id": c["id"], "score": None, "header": h, "emphasis": [], "emoji": "1f480",
                          "caption": f"{h.replace(chr(92) + 'N', ' ').capitalize()} {tags}"})
    return picks


# ------------------------------------------------------------------ cadrage
def detect_mode(src, a, b, info, forced, work):
    """face = plein écran 9:16 qui suit le visage ; gameplay = jeu entier sur fond flou ; vertical = déjà 9:16."""
    faces_json = work / "faces.json"
    if info["h"] >= info["w"]:
        return "vertical", None
    if forced == "gameplay":
        return "gameplay", None
    yunet = ASSETS / "models" / "yunet.onnx"
    if not yunet.exists():
        return "gameplay", None
    subprocess.run([PY, str(ENGINE / "analyze.py"), str(src), f"{a:.2f}", f"{b:.2f}", str(faces_json), str(yunet)],
                   check=True, capture_output=True)
    d = json.loads(faces_json.read_text())
    big = [s for s in d["samples"] if any(f["w"] >= 0.07 for f in s["faces"])]
    ratio = len(big) / max(len(d["samples"]), 1)
    log(f"visages {ratio:.0%} du temps")
    return ("face" if ratio >= 0.4 else "gameplay"), d


def secondary_peaks(db, a, b, main, hop=0.25, k=6):
    i0, i1 = int(a / hop), int(b / hop)
    seg = db[i0:i1]
    if seg.size < 8:
        return []
    base = np.median(seg)
    sm = smooth(seg, 3)
    peaks = []
    for i in np.argsort(-sm):
        t = (i0 + i) * hop
        if sm[i] - base < 4:
            break
        if abs(t - main) < 1.5 or any(abs(t - p) < 1.6 for p, _ in peaks):
            continue
        peaks.append((round(t, 2), float(sm[i] - base)))
        if len(peaks) >= k:
            break
    return sorted(peaks)


def word_near(words, t, vocab, win=1.2):
    return any(abs(w["s"] - t) <= win and norm_tok(w["w"]) in vocab for w in words)


# ------------------------------------------------------------------ spec
def build_spec(src, info, cand, pick, mode, faces, db, words, lang, cfg, work, out_mp4):
    a, b, p = cand["start"], cand["end"], cand["peak"]
    if isinstance(pick.get("start"), (int, float)) and a - 8 <= pick["start"] < p - 4:
        a = float(pick["start"])
    if isinstance(pick.get("end"), (int, float)) and p + 0.8 <= pick["end"] <= b + 8:
        b = min(float(pick["end"]), info["dur"])
    p = min(max(p, a + 2.0), b - 1.0)
    co_a = max(p - 0.45, a)
    co_b = min(co_a + 1.6, b)
    n_sec = max(int(round(co_a - a)), 1)
    rewind = f"{n_sec} SECONDES PLUS TÔT" if lang == "fr" else f"{n_sec} SECOND{'S' if n_sec > 1 else ''} EARLIER"

    speechy = sum(1 for w in words if a <= w["s"] < b) / max(b - a, 1) > 1.2
    header = str(pick.get("header") or "WAIT FOR IT…").replace("\n", "\\N").replace("{", "(").replace("}", ")")
    header = re.sub(r"\\(?!N)", "", header).upper()
    longest = max(len(x) for x in header.split("\\N"))
    hsize = 60 if longest <= 22 else max(44, int(60 * 22 / longest))

    if mode == "face":
        cuts = [c for c in (faces or {}).get("cuts", []) if a + 0.3 < c < b - 0.3]
        bounds = [a] + cuts + [b]
        shots = [[bounds[i], bounds[i + 1], None,
                  [[bounds[i], 0.5, (1.0, 1.12)[i % 2]], [bounds[i + 1], 0.5, (1.0, 1.12)[i % 2]]]]
                 for i in range(len(bounds) - 1)]
        em_xy = (800, 640)
    elif mode == "vertical":
        shots = [[a, b, None, [[a, 0.5, 1.0], [b, 0.5, 1.0]]]]
        em_xy = (800, 640)
    else:
        fw, fh = decode_size(info["w"], info["h"])
        k = round(min(max(780 * fw / (fh * 1080), 1.0), 1.8), 3)   # le jeu occupe ~780 px de haut
        shots = [[a, b, k, [[a, 0.5, 1.0], [b, 0.5, 1.0]]]]
        em_xy = (840, 520)

    sec = secondary_peaks(db, a, b, p)
    punch = [{"o": 0.38, "amp": 0.14, "shake": 0.014},
             {"t": p, "amp": 0.17, "shake": 0.032}]
    sfx = [{"o": 0.35, "file": "vineboom", "vol": 0.5},
           {"t": max(p - 1.0, a), "file": "synth_riser", "vol": 0.6},
           {"t": p, "file": "vineboom", "vol": 0.6}]
    used = [p]
    for i, (t, boost) in enumerate(sec):
        if any(abs(t - u) < 1.5 for u in used):
            continue
        amp = round(min(0.08 + boost / 100, 0.14), 3)
        punch.append({"t": t, "amp": amp, **({"shake": 0.010} if boost > 9 else {})})
        if word_near(words, t, MONEY):
            name, vol = "cash", 0.7
        elif word_near(words, t, HUH):
            name, vol = "huh", 0.5
        else:
            name, vol = ("synth_boom", 0.45) if i % 2 == 0 else ("whoosh2", 0.35)
        sfx.append({"t": t, "file": name, "vol": vol})
        used.append(t)
    sfx.append({"t": max(b - 0.4, p + 0.5), "file": "synth_ding", "vol": 0.2})

    code = pick.get("emoji") if pick.get("emoji") in EMOJI_MEANING else "1f480"
    emoji = [{"t": p, "code": code, "x": em_xy[0], "y": em_xy[1], "size": 290, "dur": 1.4}]
    if sec:
        t2, _ = max(sec, key=lambda x: x[1])
        if abs(t2 - p) > 3:
            c2 = "1f602" if word_near(words, t2, LAUGH, 2) else ("1f62d" if code != "1f62d" else "1f92f")
            emoji.append({"t": t2, "code": c2, "x": 1080 - em_xy[0], "y": em_xy[1] + 60, "size": 250,
                          "dur": 1.2})

    spec = {
        "src": str(src), "transcript": str(work / "transcript.json"), "out": str(out_mp4),
        "assets": str(ASSETS), "work": str(work / f"render_{cand['id']}"),
        "decode": decode_size(info["w"], info["h"]), "fps": cfg.get("fps", "30"),
        "tighten": 0.35 if (speechy and mode != "gameplay") else None,
        "compress": True,
        "header": header, "header_size": hsize,
        "cold_open": {"video": [round(co_a, 2), round(co_b, 2)], "audio_start": round(co_a, 2), "freeze": 0.3,
                      "rewind_speed": 3, "rewind_text": rewind},
        "segments": [[round(a, 2), round(b, 2), 1.0]],
        "cy": 0.40, "shots": shots, "fixes": [],
        "emphasis": [str(x) for x in pick.get("emphasis", [])][:6],
        "punch": punch, "flash": [{"t": p, "amp": 0.8}], "bw": [], "emoji": emoji, "sfx": sfx,
        "sat_pops": [[p, min(p + 1.2, b)]],
    }
    return spec


# ------------------------------------------------------------------ split-screen
SPLIT_SCENES = ["sable", "squishy", "balle"]


def tighten(words, a, b, gap=0.55, pad=0.12):
    """Morceaux gardés : on coupe les silences > gap entre deux mots (jump cuts)."""
    ws = [w for w in words if a - 0.05 <= w["s"] and w["e"] <= b + 0.3]
    if not ws:
        return [[round(a, 2), round(b, 2)]]
    segs, s0, prev = [], max(ws[0]["s"] - 0.06, a - 0.05), ws[0]
    for w in ws[1:]:
        if w["s"] - prev["e"] > gap:
            segs.append([s0, prev["e"] + pad])
            s0 = w["s"] - pad * 0.6
        prev = w
    segs.append([s0, min(prev["e"] + 0.3, b + 0.3)])
    return [[round(x, 2), round(y, 2)] for x, y in segs if y - x > 0.25]


def build_split_spec(src, info, cand, pick, db, words, cfg, work, out_mp4, k, scene=None):
    a, b, p = cand["start"], cand["end"], cand["peak"]
    if isinstance(pick.get("start"), (int, float)) and a - 8 <= pick["start"] < p - 4:
        a = float(pick["start"])
    if isinstance(pick.get("end"), (int, float)) and p + 0.8 <= pick["end"] <= b + 8:
        b = min(float(pick["end"]), info["dur"])
    p = min(max(p, a + 2.0), b - 1.0)
    segs = tighten(words, a, b)
    # cadrage : suit le plus grand visage (YuNet), zone basse masquable (sous-titres incrustés)
    top = {"zoom": 1.0, "cx": 0.5, "cy": 0.45, "safe": [0, 0, 1, 1 - float(cfg.get("split_bas_masque", 0))]}
    yunet = ASSETS / "models" / "yunet.onnx"
    if info["w"] > info["h"] and yunet.exists():
        fj = work / f"faces_{cand['id']}.json"
        subprocess.run([PY, str(ENGINE / "analyze.py"), str(src), f"{segs[0][0]:.2f}", f"{segs[-1][1]:.2f}", str(fj),
                        str(yunet)], check=True, capture_output=True)
        smp = json.loads(fj.read_text())["samples"]
        track = sorted((s["t"], max(s["faces"], key=lambda f: f["w"])) for s in smp if s["faces"])
        if track:
            keys, t = [], segs[0][0]
            while t <= segs[-1][1] + 0.01:
                near = [f for ts, f in track if abs(ts - t) <= 0.5]
                if near:
                    keys.append([round(t, 2), round(float(np.median([f["cx"] for f in near])), 3)])
                t += 0.5
            if keys:
                top["cx"] = keys
            fw = float(np.median([f["w"] for _, f in track]))
            fcy = float(np.median([f["cy"] for _, f in track]))
            top["zoom"] = 1.18 if fw < 0.09 else 1.0
            top["cy"] = round(min(max(fcy + 0.08, 0.35), 0.6), 3)
    sec = secondary_peaks(db, a, b, p)
    money = word_near(words, p, MONEY)
    punch = [{"t": p, "amp": 0.12, "shake": 0.012}] + [{"t": t, "amp": 0.06} for t, _ in sec[:3] if abs(t - p) > 1.5]
    sfx = [{"o": 0.0, "file": "whoosh", "vol": 0.35},
           {"t": max(p - 1.0, a), "file": "synth_riser", "vol": 0.4},
           {"t": p, "file": "cash" if money else "vineboom", "vol": 0.5},
           {"t": max(segs[-1][1] - 0.4, p + 0.5), "file": "synth_ding", "vol": 0.2}]
    code = pick.get("emoji") if pick.get("emoji") in EMOJI_MEANING else "1f92f"
    header = str(pick.get("header") or "WAIT FOR IT…").replace("\n", "\\N").replace("{", "(").replace("}", ")")
    header = re.sub(r"\\(?!N)", "", header).upper()
    if scene is None:
        sc = cfg.get("scene_split", "auto")
        pool = [s for s in cfg.get("scenes_split", SPLIT_SCENES) if s in SPLIT_SCENES] or SPLIT_SCENES
        scene = sc if sc in SPLIT_SCENES else pool[(k - 1 + sum(map(ord, src.name))) % len(pool)]
    return {
        "src": str(src), "transcript": str(work / "transcript.json"), "out": str(out_mp4), "assets": str(ASSETS),
        "work": str(work / f"split_{cand['id']}"), "segments": segs, "split": 0.5, "top": top,
        "scene": scene, "seed": int(random.random() * 1e6), "scene_db": -11,
        "header": header, "emphasis": [str(x) for x in pick.get("emphasis", [])][:6],
        "punch": punch, "flash": [{"t": p}], "emoji": [{"t": p, "code": code}], "sfx": sfx,
        "fps": int(cfg.get("fps_split", 60)),
    }


# ------------------------------------------------------------------ publication (Buffer)
def queue_post(out_mp4, pick, header):
    try:
        sys.path.insert(0, str(ENGINE))
        import autopost
        autopost.enqueue(out_mp4, pick.get("caption") or out_mp4.stem, header, pick.get("score"))
    except Exception as e:
        log(f"publication : {e}")


def publish_pending():
    try:
        sys.path.insert(0, str(ENGINE))
        import autopost
        autopost.publish()
    except Exception as e:
        log(f"publication : {e}")


# ------------------------------------------------------------------ job
def process(src, cfg, forced=None, scene=None):
    src = Path(src).resolve()
    t0 = time.time()
    job = f"{datetime.now():%Y%m%d-%H%M%S}_{slug(src.stem, 30)}"
    work = WORK / job
    work.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    log(f"▶ {src.name} ({info['w']}x{info['h']}, {info['dur'] / 60:.1f} min)")
    samples = load_audio(src, info)
    ckey = f"{slug(src.stem, 60)}_{src.stat().st_size}_{cfg['whisper_model']}_{cfg.get('langue', 'auto')}"
    cache = WORK / "cache" / f"{ckey}.json"
    if cache.exists():
        c = json.loads(cache.read_text())
        segs, lang = c["segments"], c["lang"]
        log("transcription déjà faite (cache)")
    else:
        segs, lang = transcribe(samples, cfg)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"segments": segs, "lang": lang}, ensure_ascii=False))
    lang = (lang or "en")[:2]
    (work / "transcript.json").write_text(json.dumps({"duration": info["dur"], "segments": segs},
                                                     ensure_ascii=False))
    log(f"transcription : {len(segs)} phrases, langue {lang}")
    db = envelope_db(samples)
    ccfg = dict(cfg, duree_clip=cfg.get("duree_split", [20, 45])) if forced == "split" else cfg
    cands = candidates(db, segs, info["dur"], ccfg)
    want = min(int(cfg["clips_par_video"]) + int(info["dur"] // 1200), int(cfg["clips_max_par_video"]), len(cands))
    picks = brain(cands, want, lang, cfg, src.name, work, mode=forced)
    words = all_words(segs)
    made = []
    for k, pick in enumerate(picks, start=1):
        cand = next(c for c in cands if c["id"] == pick["id"])
        try:
            if forced == "split":
                out_mp4 = OUT / f"{datetime.now():%Y%m%d-%H%M}_{slug(src.stem, 24)}_split{k}.mp4"
                spec = build_split_spec(src, info, cand, pick, db, words, cfg, work, out_mp4, k, scene)
                sp = work / f"split_{cand['id']}.json"
                sp.write_text(json.dumps(spec, ensure_ascii=False, indent=1))
                log(f"rendu split {k}/{len(picks)} ({spec['scene']}, {cand['start']:.0f}-{cand['end']:.0f}s)")
                r = subprocess.run([PY, str(ENGINE / "split_edit.py"), "render", str(sp)], capture_output=True,
                                   text=True)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr[-1500:])
                score = f" — note Claude {pick['score']}/10" if pick.get("score") else ""
                out_mp4.with_suffix(".txt").write_text(
                    f"{pick.get('caption', '')}\n\nSource : {src.name} @ {cand['start']:.0f}s{score}\n")
                made.append(out_mp4)
                queue_post(out_mp4, pick, spec["header"])
                continue
            mode, faces = detect_mode(src, cand["start"], cand["end"], info, forced, work)
            out_mp4 = OUT / f"{datetime.now():%Y%m%d-%H%M}_{slug(src.stem, 28)}_{k}.mp4"
            spec = build_spec(src, info, cand, pick, mode, faces, db, words, lang, cfg, work, out_mp4)
            sp = work / f"spec_{cand['id']}.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=1))
            if faces is not None and mode == "face":
                subprocess.run([PY, str(ENGINE / "autoframe.py"), str(sp), str(work / "faces.json")],
                               check=True, capture_output=True)
            log(f"rendu clip {k}/{len(picks)} ({mode}, {cand['start']:.0f}-{cand['end']:.0f}s)")
            r = subprocess.run([PY, str(ENGINE / "viral_edit.py"), "render", str(sp)], capture_output=True,
                               text=True)
            if r.returncode != 0:
                raise RuntimeError(r.stderr[-1500:])
            score = f" — note Claude {pick['score']}/10" if pick.get("score") else ""
            out_mp4.with_suffix(".txt").write_text(
                f"{pick.get('caption', '')}\n\nSource : {src.name} @ {cand['start']:.0f}s{score}\n")
            made.append(out_mp4)
            queue_post(out_mp4, pick, spec["header"])
        except Exception as e:
            log(f"clip {k} raté : {e}")
    log(f"✔ {len(made)} clip(s) en {(time.time() - t0) / 60:.1f} min -> {OUT}")
    notify(cfg, "Clip Factory", f"{len(made)} clip(s) prêt(s) à poster — {src.stem[:40]}")
    return made


def run():
    for d in (INBOX / "gameplay", INBOX / "split", OUT, DONE / "erreurs", WORK, LOGS):
        d.mkdir(parents=True, exist_ok=True)
    lock = open(WORK / ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("déjà en cours, je laisse finir")
        return
    cfg = load_cfg()
    ensure_deps()
    fetch_links(cfg)
    queue = [(f, None) for f in sorted(INBOX.iterdir()) if f.suffix.lower() in VIDEO_EXT] + \
            [(f, "gameplay") for f in sorted((INBOX / "gameplay").iterdir()) if f.suffix.lower() in VIDEO_EXT] + \
            [(f, "split") for f in sorted((INBOX / "split").iterdir()) if f.suffix.lower() in VIDEO_EXT]
    for f, forced in queue:
        if not stable(f):
            log(f"{f.name} encore en cours d'écriture, je repasse plus tard")
            continue
        try:
            process(f, cfg, forced)
            shutil.move(str(f), str(DONE / f.name))
        except Exception:
            log(f"✖ {f.name}\n{traceback.format_exc()}")
            shutil.move(str(f), str(DONE / "erreurs" / f.name))
            notify(cfg, "Clip Factory", f"Échec sur {f.name[:40]} (voir clip logs)")
    publish_pending()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "file":
        for d in (OUT, WORK):
            d.mkdir(parents=True, exist_ok=True)
        forced = "gameplay" if "--gameplay" in sys.argv else ("split" if "--split" in sys.argv else None)
        scene = sys.argv[sys.argv.index("--scene") + 1] if "--scene" in sys.argv else None
        ensure_deps()
        process(sys.argv[2], load_cfg(), forced, scene)
        publish_pending()
    else:
        run()
