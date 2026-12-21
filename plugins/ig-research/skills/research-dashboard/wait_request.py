"""Hand dashboard button presses to Claude.

  python wait_request.py wait [--root R] [--timeout 3500]   # blocks until a request is pending, prints it, marks it taken
  python wait_request.py list [--root R]                    # pending requests
  python wait_request.py done <id> [--root R]               # mark finished
Exit code 0 = a request was printed, 3 = timed out with nothing to do.
"""
import argparse, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["wait", "list", "done"])
    ap.add_argument("id", nargs="?")
    ap.add_argument("--root", default=server.ROOT)
    ap.add_argument("--timeout", type=float, default=3500)
    a = ap.parse_args()
    path = os.path.join(a.root, "requests.json")
    if a.cmd == "list":
        print(json.dumps([r for r in server.read_json(path, []) if r["status"] == "pending"], ensure_ascii=False, indent=1))
        return
    if a.cmd == "done":
        with server.Lock(path):
            q = server.read_json(path, [])
            for r in q:
                if r["id"] == a.id:
                    r["status"] = "done"
            server.write_json(path, q)
        print("ok")
        return
    end = time.time() + a.timeout
    while time.time() < end:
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
