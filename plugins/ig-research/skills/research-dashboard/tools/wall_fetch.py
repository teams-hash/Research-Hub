"""Background fetcher for the Reels wall: cover image + small silent preview clip + public counts.

Logged out only (yt-dlp with no cookies). Order: outliers first (highest ratio), then the rest.
Writes ig-research/dashboard/media/<code>.{jpg,mp4,json} and updates state.json under the lock.
Usage:  <skill venv python> wall_fetch.py [--limit N] [--sleep 3]
"""
import argparse, json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dash  # noqa: E402
import yt_dlp  # noqa: E402

MEDIA = os.path.join(HERE, "media")
os.makedirs(MEDIA, exist_ok=True)


class Quiet:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


def pending(s):
    rs = [r for r in s["reels"].values() if not r.get("thumb") and not r.get("media_error")]
    rs.sort(key=lambda r: (-(r.get("ratio") or 0), -(r.get("views") or 0)))
    return [r["code"] for r in rs]


def fetch(code):
    url = f"https://www.instagram.com/reel/{code}/"
    opts = {
        "quiet": True, "no_warnings": True, "logger": Quiet(), "noplaylist": True,
        "format": "bv*[ext=mp4]/b[ext=mp4]/b", "format_sort": ["res:480"],
        "outtmpl": os.path.join(MEDIA, f"{code}.%(ext)s"),
        "socket_timeout": 30, "retries": 2,
    }
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=True)
    thumb = info.get("thumbnail")
    tpath = os.path.join(MEDIA, f"{code}.jpg")
    if thumb and not os.path.exists(tpath):
        req = urllib.request.Request(thumb, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r, open(tpath, "wb") as f:
            f.write(r.read())
    meta = {k: info.get(k) for k in ("id", "channel", "uploader", "upload_date", "timestamp", "duration",
                                     "like_count", "comment_count", "description")}
    meta["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    meta["source"] = "yt-dlp, logged out"
    with open(os.path.join(MEDIA, f"{code}.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    clip = next((f"media/{code}.{e}" for e in ("mp4", "webm") if os.path.exists(os.path.join(MEDIA, f"{code}.{e}"))), None)
    return meta, clip


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=400)
    ap.add_argument("--sleep", type=float, default=3.0)
    a = ap.parse_args()
    done = fails = 0
    while done < a.limit:
        with dash.locked():
            todo = pending(dash.load())
        if not todo:
            break
        code = todo[0]
        try:
            meta, clip = fetch(code)
            fails = 0

            def ok(s):
                r = s["reels"][code]
                r["thumb"] = f"dashboard/media/{code}.jpg" if os.path.exists(os.path.join(MEDIA, f"{code}.jpg")) else None
                r["clip"] = f"dashboard/{clip}" if clip else None
                r["likes"], r["comments"] = meta.get("like_count"), meta.get("comment_count")
                r["date"] = meta.get("upload_date")
                r["dur"] = meta.get("duration")
                cap = (meta.get("description") or "").strip().split("\n")[0]
                r["caption"] = cap[:140]
            dash.update(ok)
        except Exception as e:  # withheld logged out, rate limit, network
            fails += 1
            msg = str(e).split("\n")[0][:120]

            def bad(s):
                s["reels"][code]["media_error"] = msg
                dash.log(s, f"{code}: preview unavailable logged out ({msg[:60]})", "warn")
            dash.update(bad)
            if fails >= 4:
                dash.update(lambda s: dash.log(s, "Several fetches failed in a row: pausing 90 s (possible rate limit)", "warn"))
                time.sleep(90)
                if fails >= 8:
                    dash.update(lambda s: dash.log(s, "Stopped preview fetching: Instagram is rate limiting logged-out requests", "warn"))
                    break
        done += 1
        if done % 10 == 0:
            dash.update(lambda s: dash.log(s, f"Preview clips fetched: {sum(1 for r in s['reels'].values() if r.get('clip'))}", "good"))
        time.sleep(a.sleep)
    dash.update(lambda s: dash.log(s, "Preview fetcher finished", "good"))


if __name__ == "__main__":
    main()
