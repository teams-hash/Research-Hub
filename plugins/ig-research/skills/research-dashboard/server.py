"""Research dashboard server: one Screening room per client, on http://localhost:8765.

  python server.py [--port 8765] [--root "<folder>"]   (default: $IG_RESEARCH_ROOT or ~/Desktop/CLIENT RESEARCH)

Clients live in <root>/clients.json  ->  {"slug": {"name": "...", "path": "<folder>/ig-research"}}.
New clients get <root>/<Name>/ig-research/dashboard/ with state.json + the dash tools.
Buttons on the page (Add and scan, Scan again, remove) write to the client's state.json and queue a
request in <root>/requests.json, which wait_request.py hands to Claude.
Only listens on 127.0.0.1. Nothing is sent anywhere.
"""
import argparse, html, json, mimetypes, os, re, shutil, sys, threading, time, urllib.parse, zipfile
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
TOOLS = os.path.join(HERE, "tools")
ROOT = os.environ.get("IG_RESEARCH_ROOT") or os.path.join(os.path.expanduser("~"), "Desktop", "CLIENT RESEARCH")
RESEARCHER = os.path.join(os.path.dirname(HERE), "instagram-viral-researcher")
CONFIG = os.path.join(os.path.expanduser("~"), ".claude", "ig-research", "config.json")
MODES = ("logged-out", "signed-in")


def settings():
    c = read_json(CONFIG, {}) if os.path.exists(CONFIG) else {}
    if c.get("instagram") not in MODES:
        c["instagram"] = "logged-out"
    return c


BRAND_EXT = (".pdf", ".docx", ".txt", ".md")
BRAND_MAX = 30 * 1024 * 1024
ABOUT = "About me (typed in the dashboard).md"


def brand_dir(c):
    # the client's brand & voice files: <client folder>/BRAND (read before every script)
    return os.path.join(os.path.dirname(c["path"]), "BRAND")


def docx_text(path):
    # plain text of a .docx (stdlib only) so Claude can read it without Word
    with zipfile.ZipFile(path) as z:
        x = z.read("word/document.xml").decode("utf-8", "ignore")
    x = re.sub(r"</w:p>", "\n", x)
    x = re.sub(r"<w:tab/>", "\t", x)
    x = re.sub(r"<[^>]+>", "", x)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(x)).strip()


def brand_list(c):
    d = brand_dir(c)
    out = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d), key=lambda f: -os.path.getmtime(os.path.join(d, f))):
            fp = os.path.join(d, f)
            if os.path.isfile(fp) and f.lower().endswith(BRAND_EXT) and f != ABOUT:
                out.append({"name": f, "size": os.path.getsize(fp), "at": int(os.path.getmtime(fp))})
    note = ""
    if os.path.exists(os.path.join(d, ABOUT)):
        with open(os.path.join(d, ABOUT), encoding="utf-8") as fh:
            note = fh.read()
    return {"files": out, "note": note, "folder": d.replace("\\", "/")}


def save_settings(c):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    write_json(CONFIG, c)

mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("text/plain; charset=utf-8", ".md")  # shows in the browser instead of downloading


# ---------- small helpers ----------
def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "client"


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


class Lock:
    """Same lock file dash.py uses, so the page and Claude's tools never overwrite each other."""
    def __init__(self, path):
        self.path = path + ".lock"

    def __enter__(self):
        for _ in range(400):
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > 20:
                        os.remove(self.path)
                except OSError:
                    pass
                time.sleep(0.05)
        raise RuntimeError("busy")

    def __exit__(self, *a):
        os.close(self.fd)
        try:
            os.remove(self.path)
        except OSError:
            pass


def clients_file():
    return os.path.join(ROOT, "clients.json")


def clients():
    return read_json(clients_file(), {})


def empty_state(title):
    now = time.time()
    return {"title": title, "phase": "Ready: add creators to scan", "started": now, "updated": now,
            "creators": {}, "reels": {}, "scripts": [],
            "log": [{"t": time.strftime("%H:%M:%S"), "msg": "Dashboard created", "kind": "good"}]}


def ensure_tools(ig):
    dash = os.path.join(ig, "dashboard")
    os.makedirs(os.path.join(dash, "media"), exist_ok=True)
    for f in os.listdir(TOOLS):
        if f.endswith(".py"):
            shutil.copy2(os.path.join(TOOLS, f), os.path.join(dash, f))
    with open(os.path.join(dash, "tools.json"), "w", encoding="utf-8") as fh:
        json.dump({"researcher": RESEARCHER}, fh)
    return dash


def create_client(name):
    name = re.sub(r"[\\/:*?\"<>|]+", "", name).strip()[:60]
    if not name:
        raise ValueError("Give the client a name.")
    cs = clients()
    slug = slugify(name)
    if slug in cs:
        return slug
    ig = os.path.join(ROOT, name, "ig-research")
    dash = ensure_tools(ig)
    st = os.path.join(dash, "state.json")
    if not os.path.exists(st):
        write_json(st, empty_state(f"{name} · creator research"))
    cs[slug] = {"name": name, "path": ig.replace("\\", "/"), "created": time.strftime("%Y-%m-%d")}
    write_json(clients_file(), cs)
    return slug


def queue(slug, kind, users=None, extra=None):
    path = os.path.join(ROOT, "requests.json")
    c = clients().get(slug, {}) if slug else {}
    with Lock(path):
        q = read_json(path, [])
        q.append({"id": f"{int(time.time()*1000)}", "client": slug, "name": c.get("name", ""),
                  "path": c.get("path", ""), "kind": kind, "users": users or [], **(extra or {}),
                  "instagram": settings()["instagram"],
                  "at": time.strftime("%Y-%m-%d %H:%M:%S"), "status": "pending"})
        write_json(path, q[-200:])


USER_RE = re.compile(r"(?:instagram\.com/)?@?([A-Za-z0-9._]{1,30})/?$")


# ---------- full video with sound (logged out, no cookies) ----------
_dl_locks = {}
_dl_guard = threading.Lock()
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{5,40}$")


def full_video(ig, code):
    """videos/<code>/video.mp4 inside the client's ig-research, downloading it once if needed."""
    rel = f"videos/{code}/video.mp4"
    out = os.path.join(ig, "videos", code)
    target = os.path.join(out, "video.mp4")
    with _dl_guard:
        lk = _dl_locks.setdefault(code, threading.Lock())
    with lk:
        if os.path.exists(target) and os.path.getsize(target) > 0:
            return rel
        import yt_dlp  # the skill venv has it
        os.makedirs(out, exist_ok=True)
        opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
                "format": "bv*[height<=1920]+ba/b", "merge_output_format": "mp4",
                "outtmpl": os.path.join(out, "video.%(ext)s"), "socket_timeout": 30, "retries": 2}
        ff = shutil.which("ffmpeg")
        if ff:
            opts["ffmpeg_location"] = os.path.dirname(ff)
        with yt_dlp.YoutubeDL(opts) as y:
            y.extract_info(f"https://www.instagram.com/reel/{code}/", download=True)
        if not os.path.exists(target):
            raise ValueError("Instagram didn't hand over this video to logged-out viewers.")
        return rel


OUTLINES = {
    "empty": ("Empty page", []),
    "problem": ("A problem and its fix", ["Hook: the problem in one line", "Open loop", "Why it happens (one provable fact)", "Rehook: the mistake people make", "The fix, step by step", "Snapback", "CTA"]),
    "steps": ("Step by step", ["Hook: the result", "Open loop", "First…", "Next…", "Then…", "Snapback", "CTA"]),
    "story": ("A story with a lesson", ["Hook: the moment", "Open loop", "What happened", "Rehook: the turn", "The lesson", "Snapback", "CTA"]),
    "belief": ("A belief that's wrong", ["Hook: the belief", "Open loop", "Why people believe it", "Rehook: what's actually true", "Proof / how it really works", "Snapback", "CTA"]),
}


def parse_names(text):
    out = []
    for part in re.split(r"[\s,;]+", text or ""):
        part = part.strip().split("?")[0].rstrip("/")
        if not part:
            continue
        part = re.sub(r"^https?://(www\.)?", "", part)
        m = USER_RE.search(part)
        if m and m.group(1).lower() not in ("instagram.com", "reels", "p", "reel"):
            u = m.group(1).lower().strip(".")
            if u and u not in out:
                out.append(u)
    return out


def change_state(slug, fn):
    st = os.path.join(clients()[slug]["path"], "dashboard", "state.json")
    with Lock(st):
        s = read_json(st, None) or empty_state(clients()[slug]["name"])
        res = fn(s)
        s["updated"] = time.time()
        write_json(st, s)
    return res


def log(s, msg, kind="info"):
    s.setdefault("log", []).insert(0, {"t": time.strftime("%H:%M:%S"), "msg": msg, "kind": kind})
    s["log"] = s["log"][:300]


def client_summary(slug, c):
    s = read_json(os.path.join(c["path"], "dashboard", "state.json"), {}) or {}
    reels = list((s.get("reels") or {}).values())
    best = max([r.get("ratio") or 0 for r in reels] or [0])
    cover = next((r.get("thumb") for r in sorted(reels, key=lambda r: -(r.get("ratio") or 0)) if r.get("thumb")), None)
    return {"slug": slug, "name": c["name"], "creators": len(s.get("creators") or {}), "reels": len(reels),
            "outliers": sum(1 for r in reels if (r.get("ratio") or 0) >= 3), "best": best,
            "scripts": len(s.get("scripts") or []), "updated": s.get("updated"), "cover": cover}


# ---------- http ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def file(self, path, download=None):
        if not os.path.isfile(path):
            return self.send(404, {"error": "not found"})
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else max(0, size - int(b))
            end = int(b) if (a and b) else size - 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        if download:
            safe = re.sub(r'[^A-Za-z0-9._ @-]', '_', download)[:120] or "video.mp4"
            self.send_header("Content-Disposition", f'attachment; filename="{safe}"')
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(65536, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                    return
                left -= len(chunk)

    def brand_upload(self, slug):
        c = clients().get(slug)
        n = int(self.headers.get("Content-Length") or 0)
        if not c:
            return self.send(404, {"error": "no such client"})
        if n <= 0 or n > BRAND_MAX:
            self.rfile.read(n) if 0 < n <= BRAND_MAX * 2 else None
            return self.send(400, {"error": "Files up to 30 MB."})
        raw = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("name", [""])[0]
        name = re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(raw)).strip(" .")[:120]
        if not name.lower().endswith(BRAND_EXT):
            self.rfile.read(n)
            return self.send(400, {"error": "Use a PDF, Word (.docx), .txt or .md file."})
        d = brand_dir(c)
        os.makedirs(d, exist_ok=True)
        data = self.rfile.read(n)
        with open(os.path.join(d, name), "wb") as fh:
            fh.write(data)
        if name.lower().endswith(".docx"):
            try:
                os.makedirs(os.path.join(d, ".text"), exist_ok=True)
                with open(os.path.join(d, ".text", name + ".txt"), "w", encoding="utf-8") as fh:
                    fh.write(docx_text(os.path.join(d, name)))
            except (zipfile.BadZipFile, KeyError, OSError):
                pass
        return self.send(200, brand_list(c))

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        if path in ("/", "/index.html"):
            return self.file(os.path.join(APP, "home.html"))
        if path == "/api/clients":
            return self.send(200, [client_summary(k, v) for k, v in clients().items()])
        if path == "/api/settings":
            return self.send(200, settings())
        m = re.match(r"^/c/([a-z0-9-]+)(/.*)?$", path)
        if m:
            slug, rest = m.group(1), m.group(2) or ""
            c = clients().get(slug)
            if not c:
                return self.send(404, {"error": "no such client"})
            if rest == "":
                self.send_response(302); self.send_header("Location", f"/c/{slug}/"); self.end_headers(); return
            if rest == "/":
                return self.file(os.path.join(APP, "dashboard.html"))
            if rest == "/api/brand":
                return self.send(200, brand_list(c))
            if rest == "/state.json":
                s = read_json(os.path.join(c["path"], "dashboard", "state.json"), None) or empty_state(c["name"])
                s["client"] = {"slug": slug, "name": c["name"], "path": c["path"]}
                s["others"] = [{"slug": k, "name": v["name"]} for k, v in clients().items()]
                return self.send(200, s)
            if rest.startswith("/files/") or rest.startswith("/doc/"):
                # files/ = inside ig-research (media); doc/ = the client folder around it (notes, scripts)
                base = os.path.realpath(c["path"])
                if rest.startswith("/doc/"):
                    base = os.path.dirname(base)
                target = os.path.realpath(os.path.join(base, rest.split("/", 2)[2]))
                if not target.startswith(base + os.sep):
                    return self.send(403, {"error": "outside the client folder"})
                dl = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("dl", [None])[0]
                return self.file(target, dl)
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        m = re.match(r"^/c/([a-z0-9-]+)/api/brand-upload$", path)
        if m:
            return self.brand_upload(m.group(1))
        b = self.body()
        try:
            if path == "/api/clients":
                return self.send(200, {"slug": create_client(str(b.get("name", "")))})
            if path == "/api/settings":
                c = settings()
                if b.get("instagram") in MODES:
                    c["instagram"] = b["instagram"]
                save_settings(c)
                return self.send(200, c)
            if path == "/api/ig-login":
                c = settings()
                c["instagram"] = "signed-in"
                save_settings(c)
                queue("", "ig-login")
                return self.send(200, c)
            m = re.match(r"^/c/([a-z0-9-]+)/api/(add|remove|rescan|save|script|watch|draft|brand-note|brand-delete)$", path)
            if not m or m.group(1) not in clients():
                return self.send(404, {"error": "not found"})
            slug, act = m.groups()
            if act in ("brand-note", "brand-delete"):
                c = clients()[slug]
                d = brand_dir(c)
                os.makedirs(d, exist_ok=True)
                if act == "brand-note":
                    text = str(b.get("text", ""))[:100000]
                    fp = os.path.join(d, ABOUT)
                    if text.strip():
                        with open(fp, "w", encoding="utf-8") as fh:
                            fh.write(text)
                    elif os.path.exists(fp):
                        os.remove(fp)
                else:
                    name = os.path.basename(str(b.get("name", "")))
                    fp = os.path.join(d, name)
                    if name and name != ABOUT and os.path.isfile(fp):
                        os.remove(fp)
                        tx = os.path.join(d, ".text", name + ".txt")
                        if os.path.exists(tx):
                            os.remove(tx)
                return self.send(200, brand_list(c))
            if act == "add":
                users = parse_names(b.get("names", ""))
                if not users:
                    return self.send(400, {"error": "No usernames found. Use @name or instagram.com/name links."})

                def f(s):
                    for u in users:
                        c = s["creators"].setdefault(u, {"user": u})
                        c["status"] = "queued"
                    s["phase"] = f"Waiting for Claude to scan {len(users)} creator{'s' if len(users) > 1 else ''}"
                    log(s, "Queued: " + ", ".join("@" + u for u in users), "phase")
                change_state(slug, f)
                queue(slug, "scan", users)
                return self.send(200, {"users": users})
            if act == "remove":
                u = str(b.get("user", ""))

                def f(s):
                    s["creators"].pop(u, None)
                    for code in [k for k, r in s["reels"].items() if r.get("creator") == u and r.get("status") in (None, "found")]:
                        s["reels"].pop(code)
                    log(s, f"Removed @{u}", "warn")
                change_state(slug, f)
                return self.send(200, {"ok": True})
            if act == "rescan":
                def f(s):
                    users = list(s["creators"].keys())
                    for c in s["creators"].values():
                        c["status"] = "queued"
                    s["phase"] = "Waiting for Claude to scan again"
                    log(s, "Scan again requested", "phase")
                    return users
                users = change_state(slug, f)
                if users:
                    queue(slug, "rescan", users)
                return self.send(200, {"users": users})
            if act == "watch":
                code = str(b.get("code", ""))
                if not CODE_RE.match(code):
                    raise ValueError("Bad video code.")
                try:
                    rel = full_video(clients()[slug]["path"], code)
                except ValueError:
                    raise
                except Exception as e:  # withheld, rate limited, network
                    return self.send(502, {"error": "Couldn't load it with sound: " + str(e).split("\n")[0][:160]})

                def f(s):
                    r = s["reels"].get(code)
                    if r is not None:
                        r["full"] = rel
                change_state(slug, f)
                return self.send(200, {"full": rel})
            if act == "draft":
                code = str(b.get("code", ""))
                angle = str(b.get("angle", "") or "").strip()[:800]
                length = str(b.get("length", "") or "45 seconds")[:20]
                key = str(b.get("outline", "") or "empty")
                oname, parts = OUTLINES.get(key, OUTLINES["empty"])
                c = clients()[slug]
                folder = os.path.join(os.path.dirname(c["path"]), "DRAFTS")
                os.makedirs(folder, exist_ok=True)

                def f(s):
                    r = s["reels"].get(code)
                    if not r:
                        raise ValueError("No such video.")
                    title = (r.get("topic") or r.get("hook") or r.get("caption") or code).strip().split("\n")[0][:70]
                    name = time.strftime("%Y-%m-%d ") + re.sub(r"[^A-Za-z0-9 _-]+", "", title)[:50].strip() + f" ({code}).md"
                    cr = s["creators"].get(r.get("creator"), {})
                    views = f"{r['views']:,} views" if r.get("views") else "views not public"
                    ratio = f", {r['ratio']:g}x their usual of {int(cr['median']):,}" if r.get("ratio") and cr.get("median") else ""
                    lines = [f"# {title}", "",
                             f"**Reference:** https://www.instagram.com/reel/{code}/ (@{r.get('creator')}, {views}{ratio})",
                             f"**Length:** {length} · **Outline:** {oname}", f"**My angle:** {angle or '(write it here)'}", "",
                             "Take the topic, format, climax and talking points. Never the sentences. One idea. Mark facts to check with [CHECK].", "", "---", ""]
                    for part in parts or ["Script"]:
                        lines += [f"**{part}:** ", ""]
                    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                        fh.write("\n".join(lines))
                    r["saved"] = True
                    ex = {"title": title, "status": "drafting", "refs": [code], "file": "../DRAFTS/" + name}
                    s.setdefault("scripts", []).append(ex)
                    log(s, f"Draft started from {code}: {name}", "good")
                    return ex["file"]
                rel = change_state(slug, f)
                return self.send(200, {"file": rel})
            if act == "save":
                code, on = str(b.get("code", "")), bool(b.get("saved", True))

                def f(s):
                    r = s["reels"].get(code)
                    if not r:
                        raise ValueError("No such video.")
                    r["saved"] = on
                    log(s, f"{'Saved' if on else 'Unsaved'} {code} (@{r.get('creator', '?')})", "good" if on else "info")
                change_state(slug, f)
                return self.send(200, {"saved": on})
            if act == "script":
                code = str(b.get("code", ""))
                fmt = str(b.get("format", "") or "any")[:40]
                note = str(b.get("note", "") or "")[:800]
                length = str(b.get("length", "") or "45 seconds")[:20]
                outline = OUTLINES.get(str(b.get("outline", "")), OUTLINES["empty"])[0]

                def f(s):
                    r = s["reels"].get(code)
                    if not r:
                        raise ValueError("No such video.")
                    r["saved"] = True
                    r["script_req"] = "queued"
                    s["phase"] = f"Waiting for Claude to write a script from {code}"
                    log(s, f"Script requested from {code} (@{r.get('creator', '?')}), format: {fmt}", "phase")
                    return r.get("creator")
                creator = change_state(slug, f)
                queue(slug, "script", [creator] if creator else [], {"code": code, "format": fmt, "angle": note, "length": length, "outline": outline})
                return self.send(200, {"queued": True})
        except ValueError as e:
            return self.send(400, {"error": str(e)})


def main():
    global ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args()
    ROOT = a.root
    os.makedirs(ROOT, exist_ok=True)
    # keep every client's dash tools current
    for c in clients().values():
        if os.path.isdir(c["path"]):
            ensure_tools(c["path"])
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    print(f"Research dashboard on http://localhost:{a.port}  (clients in {ROOT})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
