"""Live research dashboard state writer.

Writes ig-research/dashboard/state.json, which index.html polls every 1.5 s.
Usage (run from anywhere):
  python dash.py init "<title>"
  python dash.py phase "<text>"
  python dash.py log "<message>"
  python dash.py creator <user> [--status S] [--note N]
  python dash.py sync-grids <run-folder>          # read grid_*.json -> creators + reels + outlier ratios
  python dash.py reel <code> [--status S] [--hook H] [--frame REL] [--likes N] [--comments N] [--topic T] [--note N]
  python dash.py script "<title>" [--refs a,b] [--status S]
"""
import json, os, re, sys, glob, time, statistics, argparse, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")


def now():
    return datetime.datetime.now().strftime("%H:%M:%S")


LOCK = STATE + ".lock"


class locked:
    """Cross-process lock so the background fetcher and manual updates never clobber each other."""
    def __enter__(self):
        for _ in range(400):
            try:
                self.fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(LOCK) > 20:
                        os.remove(LOCK)
                except OSError:
                    pass
                time.sleep(0.05)
        raise RuntimeError("state lock busy")

    def __exit__(self, *a):
        os.close(self.fd)
        try:
            os.remove(LOCK)
        except OSError:
            pass


def update(fn):
    """Load state, apply fn(state), save, all under the lock."""
    with locked():
        s = load()
        fn(s)
        save(s)


def load():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    return {"title": "", "phase": "", "started": time.time(), "creators": {}, "reels": {}, "log": [], "scripts": []}


def save(s):
    s["updated"] = time.time()
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)
    # a client that came from the team's Research Hub site: send the change there too
    if os.path.exists(os.path.join(HERE, "site_link.json")):
        try:
            import hub as _site_link  # tools/hub.py, copied next to this file
        except Exception:
            return
        if hasattr(_site_link, "push_quietly"):
            _site_link.push_quietly(HERE)


def log(s, msg, kind="info"):
    s["log"].insert(0, {"t": now(), "msg": msg, "kind": kind})
    s["log"] = s["log"][:300]


def parse_views(v):
    if v is None:
        return None
    v = str(v).strip().replace(",", "")
    m = re.match(r"^([\d.]+)\s*([KkMm]?)$", v)
    if not m:
        return None
    n = float(m.group(1))
    mult = {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1)
    return int(round(n * mult))


def parse_followers(meta):
    if not meta:
        return None
    m = re.match(r"^([\d.,]+)\s*([KkMm]?)\s+Followers", meta)
    if not m:
        return None
    return parse_views(m.group(1) + m.group(2))


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    cmd, rest = a[0], a[1:]
    s = load()
    p = argparse.ArgumentParser()
    if cmd == "init":
        s = {"title": rest[0] if rest else "Research", "phase": "Starting", "started": time.time(),
             "creators": {}, "reels": {}, "log": [], "scripts": []}
        log(s, "Dashboard started")
    elif cmd == "phase":
        s["phase"] = rest[0]
        log(s, "Phase: " + rest[0], "phase")
    elif cmd == "log":
        kind = rest[1] if len(rest) > 1 else "info"
        log(s, rest[0], kind)
    elif cmd == "creator":
        p.add_argument("user"); p.add_argument("--status"); p.add_argument("--note")
        o = p.parse_args(rest)
        c = s["creators"].setdefault(o.user, {"user": o.user, "status": "queued"})
        if o.status: c["status"] = o.status
        if o.note: c["note"] = o.note
        log(s, f"@{o.user}: {o.status or ''} {o.note or ''}".strip())
    elif cmd == "sync-grids":
        run = rest[0]
        for fp in sorted(glob.glob(os.path.join(run, "grid_*.json"))):
            with open(fp, encoding="utf-8") as f:
                g = json.load(f)
            user = os.path.basename(fp)[5:-5]
            items = [i for i in g.get("items", []) if i.get("format") == "reel"]
            views = [parse_views(i.get("views")) for i in items]
            vals = [v for v in views if v]
            med = statistics.median(vals) if vals else None
            c = s["creators"].setdefault(user, {"user": user})
            c.update({"followers": parse_followers(g.get("profile_meta")), "median": med,
                      "n": len(items), "captured": g.get("captured_at"), "logged_out": g.get("logged_out")})
            if not items:
                c["status"] = "no reels found"
            elif c.get("status") in (None, "queued", "scanning"):
                c["status"] = "scanned"
            best = 0
            for i, v in zip(items, views):
                r = s["reels"].setdefault(i["shortcode"], {"code": i["shortcode"], "creator": user, "status": "found"})
                r["views"] = v
                r["views_label"] = i.get("views")
                r["pinned"] = i.get("pinned")
                r["ratio"] = round(v / med, 2) if (v and med) else None
                if r["ratio"]: best = max(best, r["ratio"])
            c["best_ratio"] = best or None
        n_out = sum(1 for r in s["reels"].values() if (r.get("ratio") or 0) >= 3)
        log(s, f"Synced grids: {len(s['reels'])} Reels tracked, {n_out} outliers ≥3x", "good")
    elif cmd == "reel":
        p.add_argument("code"); p.add_argument("--status"); p.add_argument("--hook"); p.add_argument("--frame")
        p.add_argument("--likes", type=int); p.add_argument("--comments", type=int); p.add_argument("--topic")
        p.add_argument("--note"); p.add_argument("--creator"); p.add_argument("--quiet", action="store_true")
        o = p.parse_args(rest)
        r = s["reels"].setdefault(o.code, {"code": o.code, "status": "found"})
        for k in ("status", "hook", "frame", "likes", "comments", "topic", "note", "creator"):
            v = getattr(o, k)
            if v is not None: r[k] = v
        if not o.quiet:
            who = r.get("creator", "?")
            log(s, f"{o.code} (@{who}) → {r['status']}" + (f": {o.topic}" if o.topic else ""))
    elif cmd == "script":
        p.add_argument("title"); p.add_argument("--refs"); p.add_argument("--status", default="drafting")
        p.add_argument("--file", help="script file, relative to ig-research (opens from the dashboard)")
        o = p.parse_args(rest)
        ex = next((x for x in s["scripts"] if x["title"] == o.title), None)
        if not ex:
            ex = {"title": o.title}; s["scripts"].append(ex)
        ex["status"] = o.status
        if o.refs: ex["refs"] = o.refs.split(",")
        if o.file: ex["file"] = o.file.replace("\\", "/")
        log(s, f"Script '{o.title}' → {o.status}", "good")
    else:
        print("unknown command", cmd); return
    save(s)


if __name__ == "__main__":
    with locked():
        main()
