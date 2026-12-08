"""Publication auto des clips sur TikTok + YouTube Shorts via Buffer (API officielle, clé perso gratuite).

    autopost.py connecter              # connexion guidée : ouvre Buffer, récupère la clé copiée, vérifie les chaînes
    autopost.py cle BUFFER_API_KEY     # enregistre la clé dans config.json, active la publication, liste les chaînes
    autopost.py chaines                # chaînes Buffer connectées (TikTok, YouTube…)
    autopost.py ajouter CLIP.mp4       # met un clip dans la file (légende = son .txt)
    autopost.py publier                # pousse la file vers Buffer (la factory l'appelle à chaque passage)
    autopost.py file                   # ce qui attend

File locale (a-poster/.publication.json) : si la file Buffer est pleine (plan gratuit = 10 posts programmés),
les clips attendent et partent tout seuls dès qu'une place se libère. Une fois le clip réellement publié partout
(statut « sent » chez Buffer), le .mp4 et son .txt partent à la Corbeille (réglage supprimer_apres_publication). Le fichier vidéo est envoyé directement
à Buffer (uploads.buffer.com, protocole tus) : pas besoin de Drive ni de lien public.
"""
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("CLIPFACTORY_HOME", Path.home() / "Movies" / "ClipFactory"))
API = os.environ.get("BUFFER_API", "https://api.buffer.com")
UPLOADS = os.environ.get("BUFFER_UPLOADS", "https://uploads.buffer.com/uploads")
QUEUE = HOME / "a-poster" / ".publication.json"
SERVICES = {"tiktok", "youtube"}
DEFAULT = {"active": False, "buffer_api_key": "", "chaines": "auto", "mode": "file", "note_min": 6,
           "legende_extra": "", "youtube_categorie": "24", "youtube_visibilite": "public",
           "supprimer_apres_publication": True}
MODES = {"file": "addToQueue", "direct": "shareNow", "suivant": "shareNext"}


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "[publication]", msg, flush=True)


def notify(title, msg):
    if sys.platform == "darwin":
        m = msg.replace('"', "'")
        subprocess.run(["osascript", "-e", f'display notification "{m}" with title "{title}"'], check=False)


def load_cfg():
    p = HOME / "config.json"
    cfg = json.loads(p.read_text()) if p.exists() else {}
    pub = dict(DEFAULT)
    pub.update(cfg.get("publication", {}))
    return cfg, pub


def save_pub(pub):
    p = HOME / "config.json"
    cfg = json.loads(p.read_text()) if p.exists() else {}
    cfg["publication"] = pub
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")


# ------------------------------------------------------------------ HTTP
class BufferError(Exception):
    pass


def http(url, key, data=None, headers=None, method="POST", timeout=600):
    h = {"Authorization": f"Bearer {key}"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        raise BufferError(f"HTTP {e.code} sur {urllib.parse.urlparse(url).netloc} : {body}") from None
    except urllib.error.URLError as e:
        raise BufferError(f"réseau : {e.reason}") from None


def gql(key, query, variables=None):
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    _, _, raw = http(API, key, body, {"Content-Type": "application/json"}, timeout=60)
    d = json.loads(raw)
    if d.get("errors"):
        raise BufferError("; ".join(e.get("message", "?") for e in d["errors"]))
    return d["data"]


def organization(key):
    orgs = gql(key, "query { account { organizations { id name } } }")["account"]["organizations"]
    if not orgs:
        raise BufferError("aucune organisation Buffer")
    return orgs[0]["id"]


def channels(key):
    org = organization(key)
    q = "query { channels(input: {organizationId: %s}) { id name service isDisconnected isLocked } }" % json.dumps(org)
    return org, gql(key, q)["channels"]


def upload(key, org, path):
    """Envoie la vidéo à Buffer (tus) et renvoie l'id de l'asset."""
    path = Path(path)
    size = path.stat().st_size
    meta = ",".join(f"{k} {base64.b64encode(v.encode()).decode()}" for k, v in
                    (("filename", path.name), ("organizationId", org)))
    base = {"Tus-Resumable": "1.0.0", "Upload-Metadata": meta}
    if size <= 95 * 1024 * 1024:
        st, _, raw = http(UPLOADS, key, path.read_bytes(),
                          dict(base, **{"Content-Type": "application/offset+octet-stream",
                                        "Upload-Length": str(size)}))
        asset = json.loads(raw)
    else:
        st, hd, _ = http(UPLOADS, key, b"", dict(base, **{"Upload-Length": str(size)}))
        loc = urllib.parse.urljoin(UPLOADS, hd.get("Location") or hd.get("location"))
        off, chunk, asset = 0, 50 * 1024 * 1024, None
        with open(path, "rb") as f:
            while off < size:
                part = f.read(chunk)
                st, _, raw = http(loc, key, part, {"Tus-Resumable": "1.0.0", "Upload-Offset": str(off),
                                                   "Content-Type": "application/offset+octet-stream"},
                                  method="PATCH")
                off += len(part)
                if raw:
                    asset = json.loads(raw)
        if asset is None:
            raise BufferError("upload terminé sans asset")
    if asset.get("status") not in (None, "ready"):
        raise BufferError(f"asset pas prêt ({asset.get('status')})")
    return asset["id"]


CREATE = """mutation($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id dueAt } }
    ... on MutationError { message }
  }
}"""


def create_post(key, ch, asset_id, job, pub):
    text = job["caption"]
    if pub.get("legende_extra"):
        text = f"{text} {pub['legende_extra']}".strip()
    inp = {"channelId": ch["id"], "text": text, "schedulingType": "automatic",
           "assets": [{"video": {"id": asset_id}}]}
    if pub.get("mode") == "brouillon":
        inp["mode"], inp["saveToDraft"] = "addToQueue", True
    else:
        inp["mode"] = MODES.get(pub.get("mode", "file"), "addToQueue")
    if ch["service"] == "youtube":
        inp["metadata"] = {"youtube": {"title": job["title"][:100], "categoryId": str(pub.get("youtube_categorie", "24")),
                                       "type": "short", "privacy": pub.get("youtube_visibilite", "public"),
                                       "madeForKids": False}}
    r = gql(key, CREATE, {"input": inp})["createPost"]
    if "post" not in r or not r.get("post"):
        raise BufferError(r.get("message") or "createPost refusé")
    return r["post"]


# ------------------------------------------------------------------ file locale
def read_queue():
    try:
        return json.loads(QUEUE.read_text())
    except Exception:
        return []


def write_queue(q):
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    tmp = QUEUE.with_suffix(".tmp")
    tmp.write_text(json.dumps(q, ensure_ascii=False, indent=1))
    tmp.replace(QUEUE)


def title_from_header(header):
    t = str(header or "").replace("\\N", " ").replace("\n", " ").strip()
    t = " ".join(t.split())
    if t.isupper():
        t = t[:1] + t[1:].lower()
    return t or "Clip"


def caption_from_txt(mp4):
    txt = Path(mp4).with_suffix(".txt")
    if txt.exists():
        first = txt.read_text().split("\n\n")[0].strip()
        if first:
            return first
    return Path(mp4).stem


def enqueue(mp4, caption, header=None, score=None, force=False):
    """Ajoute un clip à la file si la publication est active (et la note suffisante)."""
    _, pub = load_cfg()
    if not pub.get("active") and not force:
        return False
    if not force and score is not None and float(score) < float(pub.get("note_min", 0)):
        log(f"{Path(mp4).name} : note {score} < {pub.get('note_min')} -> pas publié (reste dans a-poster)")
        return False
    if not force and score is None and float(pub.get("note_min", 0)) > 0:
        log(f"{Path(mp4).name} : pas de note Claude -> pas publié automatiquement")
        return False
    q = read_queue()
    if any(j["mp4"] == str(mp4) for j in q):
        return True
    q.append({"mp4": str(mp4), "caption": caption, "title": title_from_header(header) if header else
              title_from_header(caption.split("#")[0]), "score": score, "added": time.time(),
              "asset": None, "todo": None, "done": {}, "tries": 0})
    write_queue(q)
    log(f"en file : {Path(mp4).name}")
    return True


def publish():
    q = read_queue()
    if not q:
        return
    _, pub = load_cfg()
    key = pub.get("buffer_api_key") or os.environ.get("BUFFER_API_KEY", "")
    if not key:
        log("pas de clé Buffer (clip buffer TA_CLE)")
        return
    try:
        org, chans = channels(key)
    except BufferError as e:
        log(f"Buffer injoignable : {e}")
        return
    want = pub.get("chaines", "auto")
    usable = [c for c in chans if not c.get("isDisconnected") and not c.get("isLocked")]
    if want == "auto":
        usable = [c for c in usable if c["service"] in SERVICES]
    else:
        usable = [c for c in usable if c["id"] in want or c["name"] in want]
    if not usable:
        log("aucune chaîne TikTok/YouTube connectée dans Buffer")
        return
    byid = {c["id"]: c for c in usable}
    keep, full = [], False
    for job in q:
        if job.get("scheduled"):
            keep.append(job)
            continue
        if full or not Path(job["mp4"]).exists():
            if Path(job["mp4"]).exists():
                keep.append(job)
            continue
        if job["todo"] is None:
            job["todo"] = list(byid)
        job["todo"] = [c for c in job["todo"] if c in byid]
        try:
            if not job.get("asset") or time.time() - job["asset"]["t"] > 6 * 3600:
                job["asset"] = {"id": upload(key, org, job["mp4"]), "t": time.time()}
            for cid in list(job["todo"]):
                post = create_post(key, byid[cid], job["asset"]["id"], job, pub)
                job["done"][cid] = post.get("id")
                job["todo"].remove(cid)
                log(f"{Path(job['mp4']).name} -> {byid[cid]['service']} {byid[cid]['name']} "
                    f"({post.get('dueAt') or 'brouillon'})")
        except BufferError as e:
            msg = str(e)
            if any(w in msg.lower() for w in ("limit", "queue is full", "maximum")):
                log(f"file Buffer pleine, {Path(job['mp4']).name} attend une place ({msg[:120]})")
                full = True
            else:
                job["tries"] = job.get("tries", 0) + 1
                log(f"échec {Path(job['mp4']).name} (essai {job['tries']}/5) : {msg[:300]}")
                if job["tries"] >= 5:
                    notify("Clip Factory", f"Publication abandonnée : {Path(job['mp4']).name[:40]}")
                    continue
        if job["todo"]:
            keep.append(job)
        elif not job.get("scheduled"):
            names = ", ".join(byid[c]["service"] for c in job["done"] if c in byid) or "Buffer"
            notify("Clip Factory", f"Programmé sur {names} : {Path(job['mp4']).stem[:40]}")
            txt = Path(job["mp4"]).with_suffix(".txt")
            if txt.exists():
                txt.write_text(txt.read_text().rstrip() + f"\nPublication Buffer : {names} "
                               f"({time.strftime('%d/%m %H:%M')})\n")
            job["scheduled"] = time.time()
            if pub.get("supprimer_apres_publication", True) and pub.get("mode") != "brouillon":
                keep.append(job)                      # on attend la vraie publication pour faire le ménage
        else:
            keep.append(job)
    keep = cleanup_published(key, org, keep)
    write_queue(keep)


def trash(p):
    p = Path(p)
    if not p.exists():
        return
    bin_ = Path.home() / ".Trash"
    if sys.platform == "darwin" and bin_.is_dir():
        dest = bin_ / p.name
        if dest.exists():
            dest = bin_ / f"{p.stem} {time.strftime('%H%M%S')}{p.suffix}"
        p.rename(dest)
    else:
        p.unlink()


POSTS = """query($input: PostsInput!) { posts(input: $input) { edges { node { id status } } } }"""


def cleanup_published(key, org, jobs):
    """Clips programmés : dès que Buffer les a publiés partout, .mp4 + .txt -> Corbeille (1 requête / 10 min)."""
    sched = [j for j in jobs if j.get("scheduled") and not j.get("todo")]
    if not sched:
        return jobs
    stamp = QUEUE.with_name(".publication_check")
    try:
        if time.time() - float(stamp.read_text()) < 600:
            return jobs
    except Exception:
        pass
    stamp.write_text(str(time.time()))
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(min(j["added"] for j in sched) - 86400))
    try:
        d = gql(key, POSTS, {"input": {"organizationId": org,
                                       "filter": {"status": ["sent", "error"], "startDate": since}}})
        status = {e["node"]["id"]: e["node"]["status"] for e in d["posts"]["edges"]}
    except BufferError as e:
        log(f"suivi des publications impossible : {e}")
        return jobs
    out = []
    for j in jobs:
        if j not in sched:
            out.append(j)
            continue
        st = [status.get(pid) for pid in j["done"].values()]
        name = Path(j["mp4"]).name
        if st and all(s == "sent" for s in st):
            trash(j["mp4"])
            trash(Path(j["mp4"]).with_suffix(".txt"))
            log(f"{name} publié partout -> Corbeille")
            notify("Clip Factory", f"Publié : {Path(j['mp4']).stem[:40]} (fichier mis à la Corbeille)")
        elif "error" in st:
            log(f"{name} : erreur de publication chez Buffer, fichier gardé dans a-poster")
            notify("Clip Factory", f"Erreur de publication : {name[:40]} (gardé dans a-poster)")
        elif time.time() - j["scheduled"] > 21 * 86400:
            log(f"{name} : pas publié après 3 semaines (supprimé dans Buffer ?), suivi arrêté")
        else:
            out.append(j)
    return out


# ------------------------------------------------------------------ connexion guidée
def clipboard():
    try:
        return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return ""


def open_url(url):
    try:
        subprocess.run(["open", url] if sys.platform == "darwin" else ["xdg-open", url], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        print("Ouvre :", url)


def connect(wait_s=900):
    """Tu te connectes à Buffer comme d'habitude, tu copies la clé : le reste se fait tout seul."""
    _, pub = load_cfg()
    key = pub.get("buffer_api_key", "")
    if key:
        try:
            organization(key)
        except BufferError:
            key = ""
    if not key:
        print("\n1) Buffer s'ouvre dans ton navigateur (connecte-toi si besoin).")
        print("2) Clique « + New Key », donne-lui un nom (ex. Clip Factory), coche toutes les cases, valide.")
        print("3) Clique « Copy ». C'est tout : je récupère la clé toute seule.\n")
        before = clipboard()
        open_url("https://publish.buffer.com/settings/api")
        t0 = time.time()
        while time.time() - t0 < wait_s:
            cur = clipboard()
            if cur and cur != before and " " not in cur and 20 <= len(cur) <= 400:
                try:
                    organization(cur)
                    key = cur
                    break
                except BufferError:
                    before = cur
            time.sleep(1)
        if not key:
            print("Pas de clé reçue. Relance « clip connecter » quand tu veux.")
            return 1
        pub["buffer_api_key"], pub["active"] = key, True
        save_pub(pub)
        subprocess.run(["osascript", "-e", 'set the clipboard to ""'], check=False) if sys.platform == "darwin" else None
        print("✅ Buffer connecté, publication auto activée.")
    t0, opened = time.time(), False
    while True:
        try:
            _, chans = channels(key)
        except BufferError as e:
            print("Erreur Buffer :", e)
            return 1
        ok = [c for c in chans if c["service"] in SERVICES and not c.get("isDisconnected") and not c.get("isLocked")]
        if ok:
            for c in ok:
                print(f"✅ {c['service']:<8} {c['name']}")
            print("\nC'est bon : chaque clip noté ≥ %s/10 part tout seul sur ces chaînes." % pub.get("note_min", 6))
            return 0
        if not opened:
            print("\nAucune chaîne TikTok/YouTube dans Buffer : connecte-les dans la page qui s'ouvre")
            print("(Channels → Connect a channel → TikTok, puis YouTube). J'attends…")
            open_url("https://publish.buffer.com/channels")
            opened = True
        if time.time() - t0 > wait_s:
            print("Toujours aucune chaîne. Relance « clip connecter » une fois connectées.")
            return 1
        time.sleep(5)


# ------------------------------------------------------------------ CLI
def main(argv):
    cmd = argv[1] if len(argv) > 1 else "aide"
    if cmd == "connecter":
        return connect()
    if cmd == "cle" and len(argv) > 2:
        _, pub = load_cfg()
        pub["buffer_api_key"] = argv[2].strip()
        pub["active"] = True
        save_pub(pub)
        print("Clé enregistrée, publication auto activée.")
        cmd = "chaines"
    if cmd == "chaines":
        _, pub = load_cfg()
        key = pub.get("buffer_api_key") or os.environ.get("BUFFER_API_KEY", "")
        if not key:
            print("Pas de clé : clip buffer TA_CLE")
            return 1
        try:
            _, chans = channels(key)
        except BufferError as e:
            print("Erreur Buffer :", e)
            return 1
        for c in chans:
            etat = "déconnectée" if c.get("isDisconnected") else ("verrouillée" if c.get("isLocked") else "ok")
            mark = "✅" if c["service"] in SERVICES and etat == "ok" else "  "
            print(f"{mark} {c['service']:<10} {c['name']:<28} {c['id']}  ({etat})")
        if not any(c["service"] in SERVICES for c in chans):
            print("Aucune chaîne TikTok/YouTube : connecte-les sur buffer.com (Channels -> Connect).")
        return 0
    if cmd == "ajouter" and len(argv) > 2:
        mp4 = Path(argv[2]).expanduser().resolve()
        enqueue(mp4, caption_from_txt(mp4), None, None, force=True)
        return 0
    if cmd == "publier":
        publish()
        return 0
    if cmd == "file":
        for j in read_queue():
            if j.get("scheduled"):
                print(f"{Path(j['mp4']).name} : programmé, attend la publication (puis Corbeille)")
            else:
                print(f"{Path(j['mp4']).name} : reste {len(j['todo']) if j['todo'] is not None else 'toutes'} chaîne(s)")
        return 0
    if cmd in ("on", "off"):
        _, pub = load_cfg()
        pub["active"] = cmd == "on"
        save_pub(pub)
        print("Publication auto", "activée" if pub["active"] else "désactivée")
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
