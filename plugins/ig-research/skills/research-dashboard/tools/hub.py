"""Link between this computer and the team's Research Hub website.

Only active when ~/.claude/ig-research/site.json exists: {"url": "https://...", "key": "rhk_..."}
(made with the command from the site's Team page > Connect Claude Code).

Every client folder that a site job used gets dashboard/site_link.json {"slug": ...}. From then on every
dash.py write (and so wall_fetch.py and analyze_queue.py) also sends what changed to the site.

  python hub.py status                      # is this computer connected?
  python hub.py push   [<dashboard folder>] # send what changed now (default: this folder)
  python hub.py pull   <slug> <ig-research folder>
  python hub.py fetch-video <code>          # full video with sound (logged out), stored on the site
  python hub.py import <ig-research folder> [--name "Client name"] [--no-media]
                                             # copy a local client up: state, covers, captions, transcripts,
                                             # scripts, drafts, notes, brand files (preview clips stay here)
"""
import argparse, copy, json, os, re, shutil, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.environ.get("IG_RESEARCH_SITE") or os.path.join(os.path.expanduser("~"), ".claude", "ig-research", "site.json")
SMALL = 4 * 1024 * 1024
TEXT_EXT = (".md", ".txt", ".json", ".csv")
LOCAL_ONLY = ("clip",)          # preview clips stay on this computer
PULL_SKIP = ("ig-research/",)   # media and videos are never pulled down; Claude re-fetches what it needs


def config():
    try:
        with open(CONF, encoding="utf-8-sig") as f:
            c = json.load(f)
        if c.get("url") and c.get("key"):
            c["url"] = c["url"].rstrip("/")
            return c
    except (OSError, ValueError):
        pass
    return None


# ---------- http ----------
class SiteError(Exception):
    pass


def call(method, path, data=None, raw=None, ctype=None, timeout=60, as_bytes=False):
    c = config()
    if not c:
        raise SiteError("not connected: no ~/.claude/ig-research/site.json")
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    req = urllib.request.Request(c["url"] + path, data=body, method=method)
    req.add_unredirected_header("Authorization", "Bearer " + c["key"])   # never sent on to storage
    if body is not None:
        req.add_header("Content-Type", ctype or ("application/json" if raw is None else "application/octet-stream"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = r.read()
            if not as_bytes and "json" in (r.headers.get("Content-Type") or ""):
                return json.loads(out or b"null")
            return out
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error")
        except Exception:
            msg = None
        raise SiteError(f"{e.code} {msg or e.reason}") from None
    except urllib.error.URLError as e:
        raise SiteError(f"can't reach {c['url']}: {e.reason}") from None


def q(s):
    return urllib.parse.quote(s, safe="")


# ---------- local helpers ----------
def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def link_of(dash_dir):
    return read_json(os.path.join(dash_dir, "site_link.json"), None)


def upload_file(slug, rel, full):
    """Send one file (rel = path in the client folder). Text goes as text, small files in one request,
    big ones straight to storage."""
    size = os.path.getsize(full)
    if rel.lower().endswith(TEXT_EXT) and size <= 2 * 1024 * 1024:
        with open(full, encoding="utf-8", errors="replace") as f:
            call("POST", f"/api/worker/c/{q(slug)}/text", {"path": rel, "text": f.read()})
    elif size <= SMALL:
        with open(full, "rb") as f:
            call("PUT", f"/api/worker/c/{q(slug)}/put?path={q(rel)}", raw=f.read())
    else:
        t = call("POST", f"/api/worker/c/{q(slug)}/upload-url", {"path": rel, "size": size})["target"]
        with open(full, "rb") as f:
            req = urllib.request.Request(t["url"], data=f.read(), method=t["method"], headers=t["headers"])
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                r.read()
        except urllib.error.HTTPError as e:
            raise SiteError(f"storage refused the upload: {e.code} {e.read()[:200]!r}") from None
        call("POST", f"/api/worker/c/{q(slug)}/uploaded", {"path": rel, "size": size})


def media_files_for(ig, r):
    """Files a reel's fields point at that the site shows: cover, caption json, transcript, full video."""
    out = []
    for key in ("thumb", "full"):
        v = r.get(key)
        if v and not v.startswith("http"):
            out.append(v)
    code = r.get("code")
    if r.get("thumb") and code:
        out.append(f"dashboard/media/{code}.json")
    if code and os.path.exists(os.path.join(ig, "videos", code, "transcript.txt")):
        out.append(f"videos/{code}/transcript.txt")
    return [p for p in out if os.path.isfile(os.path.join(ig, p))]


def script_file(ig, sc):
    """A script's file as a path in the client folder ('../SCRIPTS/x.md' -> 'SCRIPTS/x.md')."""
    f = sc.get("file")
    if not f:
        return None, None
    rel = f[3:] if f.startswith("../") else "ig-research/" + f
    full = os.path.normpath(os.path.join(os.path.dirname(ig), rel))
    return rel.replace("\\", "/"), full


# ---------- push ----------
def _diff(new, old):
    d = {k: v for k, v in new.items() if k not in LOCAL_ONLY and old.get(k) != v}
    for k in old:                       # a field removed here is cleared on the site too
        if k not in new and k not in LOCAL_ONLY:
            d[k] = None
    return d


def push(dash_dir=HERE, quiet=False):
    link = link_of(dash_dir)
    if not link or not config():
        return False
    slug = link["slug"]
    ig = os.path.dirname(dash_dir)
    s = read_json(os.path.join(dash_dir, "state.json"), None)
    if not s:
        return False
    snap_path = os.path.join(dash_dir, ".site_synced.json")
    up_path = os.path.join(dash_dir, ".site_uploaded.json")
    snap = read_json(snap_path, {}) or {}
    uploaded = read_json(up_path, {}) or {}
    patch = {}
    if s.get("phase") != snap.get("phase"):
        patch["phase"] = s.get("phase", "")
    if s.get("title") != snap.get("title"):
        patch["title"] = s.get("title", "")

    files = []                          # (rel in client folder, full path)

    def want(rel, full):
        try:
            st = os.stat(full)
        except OSError:
            return
        sig = f"{st.st_size}:{int(st.st_mtime)}"
        if uploaded.get(rel) != sig:
            files.append((rel, full, sig))

    cr, ocr = s.get("creators") or {}, snap.get("creators") or {}
    ch = {u: _diff(v, ocr.get(u) or {}) for u, v in cr.items()}
    ch = {u: v for u, v in ch.items() if v}
    for u in ocr:
        if u not in cr:
            ch[u] = None
    if ch:
        patch["creators"] = ch
    rs, ors = s.get("reels") or {}, snap.get("reels") or {}
    rch = {}
    for code, r in rs.items():
        for p in media_files_for(ig, r):
            want("ig-research/" + p, os.path.join(ig, p))
        d = _diff(r, ors.get(code) or {})
        if "full" in d and not os.path.isfile(os.path.join(ig, r.get("full") or "")):
            d.pop("full")
        if d:
            rch[code] = d
    for code in ors:
        if code not in rs:
            rch[code] = None
    if rch:
        patch["reels"] = rch
    osc = {x.get("title"): x for x in snap.get("scripts") or []}
    sch = []
    for sc in s.get("scripts") or []:
        rel, full = script_file(ig, sc)
        if rel and full and os.path.isfile(full):
            want(rel, full)
        if osc.get(sc.get("title")) != sc:
            sch.append(sc)
    if sch:
        patch["scripts"] = sch
    olog = snap.get("log") or []
    new_log = []
    head = (olog[0].get("t"), olog[0].get("msg")) if olog else None
    for l in s.get("log") or []:
        if head and (l.get("t"), l.get("msg")) == head:
            break
        new_log.append(l)
    if new_log:
        patch["log"] = new_log[:50]

    # files first, so the page never points at a cover that isn't there yet
    for rel, full, sig in files:
        try:
            upload_file(slug, rel, full)
            uploaded[rel] = sig
        except SiteError as e:
            if not quiet:
                print(f"hub: couldn't send {rel}: {e}", file=sys.stderr)
    if files:
        write_json(up_path, uploaded)
    if patch:
        call("POST", f"/api/worker/c/{q(slug)}/patch", patch)
    write_json(snap_path, s)
    return True


def push_quietly(dash_dir):
    """Called by dash.py after every save: never let the site break local work."""
    try:
        push(dash_dir, quiet=True)
    except Exception as e:  # offline, key removed, site down
        print(f"hub: not sent ({str(e)[:160]}); it goes with the next change", file=sys.stderr)


# ---------- pull ----------
def pull(slug, ig):
    """Make the local client folder match the site before a job: state, brand files, notes, scripts."""
    d = call("GET", f"/api/worker/c/{q(slug)}/pull")
    dash_dir = os.path.join(ig, "dashboard")
    os.makedirs(os.path.join(dash_dir, "media"), exist_ok=True)
    folder = os.path.dirname(ig)
    local = read_json(os.path.join(dash_dir, "state.json"), {}) or {}
    s = d["state"]
    # keep what only lives here (preview clips, full videos already downloaded)
    for code, r in (s.get("reels") or {}).items():
        lr = (local.get("reels") or {}).get(code) or {}
        for k in ("clip", "full"):
            if lr.get(k) and os.path.isfile(os.path.join(ig, lr[k])) and not r.get(k):
                r[k] = lr[k]
    write_json(os.path.join(dash_dir, "state.json"), s)
    write_json(os.path.join(dash_dir, ".site_synced.json"), s)
    write_json(os.path.join(dash_dir, "site_link.json"), {"slug": d["slug"], "name": d["name"], "url": config()["url"]})
    man_path = os.path.join(dash_dir, ".site_pulled.json")
    before = read_json(man_path, {}) or {}
    now = {}
    for f in d["files"]:
        rel = f["path"]
        if rel.startswith(PULL_SKIP):
            continue
        full = os.path.normpath(os.path.join(folder, rel))
        if not full.startswith(os.path.normpath(folder) + os.sep):
            continue
        now[rel] = f["size"]
        if not (os.path.isfile(full) and os.path.getsize(full) == f["size"]):
            data = call("GET", f"/api/worker/c/{q(slug)}/file?path={q(rel)}", timeout=300, as_bytes=True)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(data)
        if f.get("extracted"):
            tx = os.path.join(os.path.dirname(full), ".text", os.path.basename(full) + ".txt")
            if not os.path.exists(tx):
                os.makedirs(os.path.dirname(tx), exist_ok=True)
                with open(tx, "wb") as fh:
                    fh.write(call("GET", f"/api/worker/c/{q(slug)}/file?path={q(rel)}&extracted=1", as_bytes=True))
    # brand files removed on the site stop being used here too
    for rel in before:
        if rel not in now and rel.startswith("BRAND/"):
            full = os.path.join(folder, rel)
            for p in (full, os.path.join(os.path.dirname(full), ".text", os.path.basename(full) + ".txt")):
                if os.path.isfile(p):
                    os.remove(p)
    write_json(man_path, now)
    return s


# ---------- one-off jobs ----------
def fetch_video(code, dash_dir=HERE):
    if not re.match(r"^[A-Za-z0-9_-]{5,40}$", code):
        raise SiteError("bad code")
    ig = os.path.dirname(dash_dir)
    out = os.path.join(ig, "videos", code)
    target = os.path.join(out, "video.mp4")
    if not (os.path.exists(target) and os.path.getsize(target) > 0):
        import yt_dlp  # the skill venv has it; logged out, no cookies
        os.makedirs(out, exist_ok=True)
        opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "format": "bv*[height<=1920]+ba/b",
                "merge_output_format": "mp4", "outtmpl": os.path.join(out, "video.%(ext)s"), "socket_timeout": 30, "retries": 2}
        ff = shutil.which("ffmpeg")
        if ff:
            opts["ffmpeg_location"] = os.path.dirname(ff)
        with yt_dlp.YoutubeDL(opts) as y:
            y.extract_info(f"https://www.instagram.com/reel/{code}/", download=True)
    if not os.path.exists(target):
        raise SiteError("Instagram didn't hand over this video to logged-out viewers.")
    link = link_of(dash_dir)
    rel = f"videos/{code}/video.mp4"
    upload_file(link["slug"], "ig-research/" + rel, target)
    call("POST", f"/api/worker/c/{q(link['slug'])}/patch", {"reels": {code: {"full": rel, "dl_req": None}}})
    return rel


def import_client(ig, name=None, media=True):
    ig = os.path.abspath(ig)
    dash_dir = os.path.join(ig, "dashboard")
    s = read_json(os.path.join(dash_dir, "state.json"), None)
    if not s:
        raise SiteError(f"no dashboard/state.json in {ig}")
    name = name or os.path.basename(os.path.dirname(ig))
    slug = call("POST", "/api/worker/clients", {"name": name})["slug"]
    write_json(os.path.join(dash_dir, "site_link.json"), {"slug": slug, "name": name, "url": config()["url"]})
    folder = os.path.dirname(ig)
    # 1. files: covers + captions + transcripts, scripts/drafts/notes/brand
    rels = []
    if media:
        for r in (s.get("reels") or {}).values():
            rels += ["ig-research/" + p for p in media_files_for(ig, r) if not p.endswith("video.mp4")]
    for sub in ("SCRIPTS", "DRAFTS", "BRAND"):
        d = os.path.join(folder, sub)
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if os.path.isfile(os.path.join(d, f)) and not f.startswith("."):
                    rels.append(f"{sub}/{f}")
    for f in sorted(os.listdir(folder)):
        if f.upper().startswith("NOTES") and f.lower().endswith(".md"):
            rels.append(f)
    uploaded = {}
    for i, rel in enumerate(rels, 1):
        full = os.path.join(folder, rel)
        try:
            upload_file(slug, rel, full)
            st = os.stat(full)
            uploaded[rel] = f"{st.st_size}:{int(st.st_mtime)}"
        except SiteError as e:
            print(f"  skipped {rel}: {e}", file=sys.stderr)
        if i % 50 == 0:
            print(f"  {i}/{len(rels)} files", flush=True)
    write_json(os.path.join(dash_dir, ".site_uploaded.json"), uploaded)
    # 2. the state itself (without local preview clips or videos that weren't sent)
    reels = {}
    for code, r in (s.get("reels") or {}).items():
        r = {k: v for k, v in r.items() if k not in LOCAL_ONLY and k != "full"}
        reels[code] = r
    patch = {"title": s.get("title", ""), "phase": s.get("phase", ""), "creators": s.get("creators") or {},
             "reels": reels, "scripts": s.get("scripts") or [], "log": (s.get("log") or [])[:50]}
    call("POST", f"/api/worker/c/{q(slug)}/patch", patch, timeout=300)
    snap = copy.deepcopy(s)
    for r in (snap.get("reels") or {}).values():
        r.pop("full", None)
    write_json(os.path.join(dash_dir, ".site_synced.json"), snap)
    return slug, len(rels)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["status", "push", "pull", "fetch-video", "import"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--name")
    ap.add_argument("--no-media", action="store_true")
    a = ap.parse_args()
    c = config()
    if a.cmd == "status":
        if not c:
            print("not connected (no ~/.claude/ig-research/site.json)")
            return
        clients = call("GET", "/api/worker/clients")
        print(f"connected to {c['url']} · {len(clients)} clients: " + ", ".join(x["name"] for x in clients))
    elif a.cmd == "push":
        d = a.args[0] if a.args else HERE
        print("sent" if push(d) else "nothing to send (no site link here)")
    elif a.cmd == "pull":
        pull(a.args[0], a.args[1])
        print("pulled")
    elif a.cmd == "fetch-video":
        d = a.args[1] if len(a.args) > 1 else HERE
        print(fetch_video(a.args[0], d))
    elif a.cmd == "import":
        slug, n = import_client(a.args[0], a.name, not a.no_media)
        print(f"imported as {slug} ({n} files)")


if __name__ == "__main__":
    try:
        main()
    except SiteError as e:
        print("hub: " + str(e), file=sys.stderr)
        sys.exit(2)
