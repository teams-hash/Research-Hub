"""Collect public metrics for Instagram Reels (logged out) and merge profile-grid view counts.

Sources, each labeled in the output:
  yt-dlp (no login, no cookies): creator, @username, date, likes, comments, caption, duration
  grid JSON captured from a logged-out browser on instagram.com/<user>/reels/: views
A field that no source returned stays null. Nothing is estimated.

Usage:
  python reel_metrics.py URL [URL ...] [--from discovered.json] [--grid grid_user.json ...]
                         [--out metrics.json] [--md metrics.md]
  python reel_metrics.py --grid-only --grid grid_user.json ...   (rank grid reels without yt-dlp)
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

CODE_RE = re.compile(r"instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]{6,})")
RATE_LIMIT_HINTS = ("rate-limit", "rate limit", "login", "429", "not available", "no media")


def parse_count(text) -> int | None:
    """'3,139' -> 3139, '12.5K' -> 12500, '1.2M' -> 1200000, '1,2 mil' is not guessed."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return int(text)
    t = str(text).strip().replace(",", "").replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KkMmBb]?)", t)
    if not m:
        return None
    mult = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[m.group(2).lower()]
    return int(float(m.group(1)) * mult)


def load_grids(paths: list[str]) -> tuple[dict, dict]:
    """Return {shortcode: grid item} and {username: profile stats} from grid capture files."""
    by_code, creators = {}, {}
    for p in paths:
        g = json.loads(Path(p).read_text(encoding="utf-8"))
        user = g.get("username")
        views = []
        for it in g.get("items", []):
            if it.get("format") not in (None, "reel"):  # main-tab captures also list carousels/photos
                continue
            v = parse_count(it.get("views"))
            by_code[it["shortcode"]] = {"views": v, "username": user, "captured_at": g.get("captured_at"), "grid_rank": len(views) + 1}
            views.append(v)
        known = [v for v in views if v is not None]
        creators[user] = {
            "username": user,
            "profile_meta": g.get("profile_meta"),
            "grid_reels": len(views),
            "median_views": statistics.median(known) if known else None,
            "captured_at": g.get("captured_at"),
        }
    return by_code, creators


class _Quiet:
    """Swallow yt-dlp's console output; errors still raise and are reported per reel."""

    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def fetch(url: str) -> dict:
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "logger": _Quiet()}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False, process=False)
    ts = info.get("timestamp")
    date = info.get("upload_date") or (datetime.fromtimestamp(ts, timezone.utc).strftime("%Y%m%d") if ts else None)
    caption = (info.get("description") or "").strip()
    return {
        "creator": info.get("uploader"),
        "username": info.get("channel") or info.get("uploader_id"),
        "date": f"{date[:4]}-{date[4:6]}-{date[6:]}" if date else None,
        "timestamp": ts,
        "likes": info.get("like_count"),
        "comments": info.get("comment_count"),
        "ytdlp_views": info.get("view_count"),
        "duration": info.get("duration"),
        "caption": caption,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--from", dest="from_file", help="discovered.json from discover_reels.py, or a .txt of URLs")
    ap.add_argument("--grid", action="append", default=[], help="grid capture JSON (repeatable)")
    ap.add_argument("--grid-only", action="store_true", help="include every grid reel")
    ap.add_argument("--grid-top", type=int, default=0, help="also include each creator's top N grid reels by views")
    ap.add_argument("--sleep", type=float, default=2.5, help="seconds between yt-dlp requests")
    ap.add_argument("--skip-fresh-days", type=int, default=0,
                    help="reuse likes/comments/date from the research library when captured within N days (no request)")
    ap.add_argument("--library", default=str(Path.cwd() / "ig-research" / "library.db"), help="library.db for --skip-fresh-days")
    ap.add_argument("--out", help="write merged JSON here")
    ap.add_argument("--md", help="write a markdown table here")
    args = ap.parse_args()

    urls = list(args.urls)
    if args.from_file:
        raw = Path(args.from_file).read_text(encoding="utf-8")
        if args.from_file.endswith(".json"):
            urls += [r["url"] for r in json.loads(raw).get("reels", [])]
        else:
            urls += [line.strip() for line in raw.splitlines() if line.strip()]

    grid_codes, creators = load_grids(args.grid)
    codes: list[str] = []
    for u in urls:
        m = CODE_RE.search(u)
        if m and m.group(1) not in codes:
            codes.append(m.group(1))
    if args.grid_only or not codes:
        codes += [c for c in grid_codes if c not in codes]
    elif args.grid_top:
        for user in creators:
            mine = sorted((c for c, g in grid_codes.items() if g["username"] == user and g["views"] is not None),
                          key=lambda c: grid_codes[c]["views"], reverse=True)
            codes += [c for c in mine[: args.grid_top] if c not in codes]

    now = datetime.now(timezone.utc)
    fresh = {}
    if args.skip_fresh_days and Path(args.library).exists():
        import sqlite3
        con = sqlite3.connect(args.library)
        since = (now.timestamp() - args.skip_fresh_days * 86400)
        cutoff = datetime.fromtimestamp(since, timezone.utc).isoformat(timespec="seconds")
        for code, user, pub, cap, dur, likes, comments, at in con.execute(
                "SELECT p.shortcode, p.username, p.published, p.caption, p.duration_s, m.likes, m.comments, m.captured_at "
                "FROM posts p JOIN metrics m ON m.shortcode=p.shortcode WHERE m.likes IS NOT NULL AND m.captured_at >= ? "
                "ORDER BY m.captured_at DESC", (cutoff,)):
            fresh.setdefault(code, {"username": user, "date": pub, "caption": cap, "duration": dur, "likes": likes,
                                    "comments": comments, "reused_from_library": at})
        con.close()
    rows, consecutive_blocks, fetched = [], 0, 0
    for i, code in enumerate(codes):
        url = f"https://www.instagram.com/reel/{code}/"
        row = {"shortcode": code, "url": url, "status": "ok"}
        if code in fresh:
            row.update(fresh[code])  # library-first: no Instagram request for fresh data
        elif consecutive_blocks >= 3:
            row["status"] = "skipped: Instagram blocked 3 requests in a row (logged-out limit); retry later"
        else:
            if fetched:
                time.sleep(args.sleep)
            fetched += 1
            try:
                row.update(fetch(url))
                consecutive_blocks = 0
            except Exception as exc:
                msg = str(exc).splitlines()[0]
                if "empty media response" in msg or "login" in msg.lower():
                    msg = "Instagram returned no media to a logged-out request (private, age/region-gated or rate-limited)"
                row["status"] = f"unavailable: {msg[:200]}"
                if any(h in msg.lower() for h in RATE_LIMIT_HINTS):
                    consecutive_blocks += 1
        g = grid_codes.get(code)
        row["views"], row["views_source"] = None, None
        if g and g["views"] is not None:
            row["views"], row["views_source"] = g["views"], f"profile grid (logged out) {g['captured_at']}"
            if not row.get("username"):
                row["username"] = g["username"]
        elif row.get("ytdlp_views") is not None:
            row["views"], row["views_source"] = row["ytdlp_views"], "yt-dlp"
        c = creators.get(row.get("username") or "")
        if c and c["median_views"] and row["views"] is not None:
            row["creator_median_views"] = c["median_views"]
            row["outlier_x"] = round(row["views"] / c["median_views"], 2) if c["median_views"] else None
        if row.get("timestamp"):
            row["age_days"] = round((now - datetime.fromtimestamp(row["timestamp"], timezone.utc)).total_seconds() / 86400, 1)
        rows.append(row)
        print(f"[{i + 1}/{len(codes)}] {url} @{row.get('username') or '?'} views={row['views']} likes={row.get('likes')} "
              f"comments={row.get('comments')} date={row.get('date')} {'' if row['status'] == 'ok' else row['status']}"
              f"{' (reused from library ' + row['reused_from_library'][:10] + ')' if row.get('reused_from_library') else ''}")
    print(f"Instagram requests: {fetched}; reused from library: {sum(1 for r in rows if r.get('reused_from_library'))}")

    rows.sort(key=lambda r: (r["views"] is not None, r["views"] or 0, r.get("likes") or 0), reverse=True)
    out = {"collected_at": now.isoformat(timespec="seconds"), "creators": list(creators.values()), "reels": rows}
    if args.out:
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")
    if args.md:
        lines = [
            f"Collected {out['collected_at']} (logged out). Blank = not publicly available.",
            "",
            "| # | Reel | Creator | Views | Outlier | Likes | Comments | Date | Age (d) | Caption opening |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for n, r in enumerate(rows, 1):
            first = (r.get("caption") or "").splitlines()[0][:80].replace("|", "/") if r.get("caption") else ""
            fmt = lambda v: f"{v:,}" if isinstance(v, int) else ("" if v is None else str(v))
            lines.append(
                f"| {n} | [{r['shortcode']}]({r['url']}) | @{r.get('username') or '?'} | {fmt(r['views'])} | "
                f"{(str(r['outlier_x']) + 'x') if r.get('outlier_x') else ''} | {fmt(r.get('likes'))} | {fmt(r.get('comments'))} | "
                f"{r.get('date') or ''} | {r.get('age_days') if r.get('age_days') is not None else ''} | {first} |"
            )
        Path(args.md).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {args.md}")


if __name__ == "__main__":
    main()
