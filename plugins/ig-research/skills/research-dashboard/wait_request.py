"""Hand dashboard button presses to Claude.

  python wait_request.py wait [--root R] [--timeout 3500]   # blocks until a request is pending, prints it, marks it taken
  python wait_request.py list [--root R]                    # pending requests
  python wait_request.py done <id> [<id> ...] [--root R]    # mark finished
Exit code 0 = a request was printed, 3 = timed out with nothing to do.

When this computer is connected to the team's Research Hub site (~/.claude/ig-research/site.json), `wait` also
takes the site's jobs: it brings that client's state, brand files, notes and scripts down into the local client
folder first, so the work below runs exactly as for a local client, and dash.py sends every change back.
"""
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "tools"))
import server  # noqa: E402
import hub  # noqa: E402


def site_job(root):
    """Claim the next job on the site, if any, and get its client folder ready here."""
    if not hub.config():
        return None
    job = hub.call("POST", "/api/worker/next", {}).get("job")
    if not job:
        return None
    if job.get("client"):
        server.ROOT = root
        cs = server.clients()
        c = cs.get(job["client"])
        if not c or not os.path.isdir(c["path"]):
            slug = server.create_client(job["name"] or job["client"])
            c = server.clients()[slug]
            if slug != job["client"]:   # a local client of the same name under another slug: keep the site's
                cs = server.clients(); cs[job["client"]] = cs.pop(slug); server.write_json(server.clients_file(), cs)
                c = server.clients()[job["client"]]
        server.ensure_tools(c["path"])
        hub.pull(job["client"], c["path"])
        job["path"] = c["path"]
    job["from"] = "site"
    return job


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["wait", "list", "done"])
    ap.add_argument("id", nargs="*")
    ap.add_argument("--root", default=server.ROOT)
    ap.add_argument("--timeout", type=float, default=3500)
    a = ap.parse_args()
    path = os.path.join(a.root, "requests.json")
    if a.cmd == "list":
        print(json.dumps([r for r in server.read_json(path, []) if r["status"] == "pending"], ensure_ascii=False, indent=1))
        return
    if a.cmd == "done":
        site_ids = [i for i in a.id if not i.isdigit()]   # local ids are timestamps, site ids are not
        if site_ids:
            hub.call("POST", "/api/worker/done", {"ids": site_ids})
        if len(site_ids) < len(a.id):
            with server.Lock(path):
                q = server.read_json(path, [])
                for r in q:
                    if r["id"] in a.id:
                        r["status"] = "done"
                server.write_json(path, q)
        print("ok")
        return
    end = time.time() + a.timeout
    if hub.config():
        print(f"Listening to this computer's dashboard and to {hub.config()['url']}", flush=True)
    while time.time() < end:
        try:
            job = site_job(a.root)
        except hub.SiteError as e:
            print(f"site: {e}", file=sys.stderr, flush=True)
            job = None
            if "401" in str(e):
                print("The site key was removed. Make a new one under Team > Connect Claude Code.", flush=True)
                sys.exit(4)
        if job:
            print("DASHBOARD REQUEST " + json.dumps(job, ensure_ascii=False))
            return
        if os.path.exists(path):
            with server.Lock(path):
                q = server.read_json(path, [])
                todo = [r for r in q if r["status"] == "pending"]
                if todo:
                    # a script request is one job; scan requests for the same client merge into one job
                    first = todo[0]
                    if first["kind"] == "script":
                        group = [first]
                    else:
                        group = [r for r in todo if r["client"] == first["client"] and r["kind"] != "script"]
                    users = []
                    for r in group:
                        r["status"] = "taken"
                        users += [u for u in r["users"] if u not in users]
                    server.write_json(path, q)
                    job = dict(first, users=users, ids=[r["id"] for r in group])
                    print("DASHBOARD REQUEST " + json.dumps(job, ensure_ascii=False))
                    return
        time.sleep(2)
    print("no request")
    sys.exit(3)


if __name__ == "__main__":
    main()
