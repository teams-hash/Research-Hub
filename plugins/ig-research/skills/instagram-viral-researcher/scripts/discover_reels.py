"""Find public Instagram Reel URLs for a niche through DuckDuckGo's no-JS HTML search.

Logged-out discovery only: no Instagram requests are made here. Every URL printed
comes from a real search result; nothing is guessed or constructed.

Usage:
  python discover_reels.py "business funding" "business credit" --time m --out discovered.json
  --time d|w|m|y  restrict results to the past day/week/month/year (omit for any time)
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
SEARCH = "https://html.duckduckgo.com/html/"

TITLE_RE = re.compile(r'<a[^>]+class="result__a"[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>', re.S)
SNIPPET_RE = re.compile(r'class="result__snippet"[^>]*>(?P<snippet>.*?)</a>', re.S)
REEL_RE = re.compile(r"instagram\.com/(?:(?P<user>[A-Za-z0-9_.]+)/)?(?:reel|reels|p)/(?P<code>[A-Za-z0-9_-]{6,})")
PROFILE_RE = re.compile(r"instagram\.com/(?P<user>[A-Za-z0-9_.]{2,30})/?(?:\?|$)")
NOT_USERS = {"reel", "reels", "p", "explore", "accounts", "about", "legal", "stories", "tv", "direct", "web"}


def clean(fragment: str | None) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def real_url(href: str) -> str:
    href = html.unescape(href)
    if "uddg=" in href:
        href = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
    if href.startswith("//"):
        href = "https:" + href
    return href


def search(query: str, time_filter: str | None) -> tuple[list[dict], str | None]:
    params = {"q": query, "kl": "us-en"}
    if time_filter:
        params["df"] = time_filter
    req = urllib.request.Request(
        SEARCH, data=urllib.parse.urlencode(params).encode(), headers={"User-Agent": UA}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status, body = resp.status, resp.read().decode("utf-8", "replace")
    except Exception as exc:  # network errors are reported, not hidden
        return [], f"request failed: {exc}"
    if status != 200 or "anomaly" in body.lower() or "challenge" in body.lower():
        return [], f"search engine refused or challenged the request (HTTP {status}); stop and report"
    results = []
    # Each result block starts at its title; the snippet follows before the next title.
    for block in body.split('class="result__title"')[1:]:
        t = TITLE_RE.search(block)
        if not t:
            continue
        s = SNIPPET_RE.search(block)
        results.append(
            {"url": real_url(t.group("href")), "title": clean(t.group("title")), "snippet": clean(s and s.group("snippet"))}
        )
    return results, None


def handle_from_text(text: str) -> str | None:
    m = re.search(r"@([A-Za-z0-9_.]{2,30})", text)
    return m.group(1).rstrip(".") if m else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("terms", nargs="+", help="niche keywords, one phrase per argument")
    ap.add_argument("--time", choices=["d", "w", "m", "y"], help="recency filter")
    ap.add_argument("--extra-query", action="append", default=[], help="raw query to run as-is (repeatable)")
    ap.add_argument("--max", type=int, default=80, help="stop after this many unique reels")
    ap.add_argument("--sleep", type=float, default=5.0, help="seconds between searches")
    ap.add_argument("--out", help="write JSON here")
    args = ap.parse_args()

    queries = []
    for t in args.terms:
        queries += [f'site:instagram.com/reel "{t}"', f"site:instagram.com/reel {t}"]
    queries += args.extra_query

    reels: dict[str, dict] = {}
    profiles: dict[str, dict] = {}
    errors = []
    for i, q in enumerate(queries):
        if i:
            time.sleep(args.sleep)
        results, err = search(q, args.time)
        if err and "refused" in err:
            time.sleep(30)  # one polite back-off, then give up on the engine
            results, err = search(q, args.time)
        if err:
            errors.append({"query": q, "error": err})
            if "refused" in err:
                break
            continue
        for r in results:
            m = REEL_RE.search(r["url"])
            if m:
                code = m.group("code")
                entry = reels.setdefault(
                    code,
                    {
                        "shortcode": code,
                        "url": f"https://www.instagram.com/reel/{code}/",
                        "found_url": r["url"],
                        "username_hint": m.group("user") or handle_from_text(r["title"] + " " + r["snippet"]),
                        "title": r["title"],
                        "snippet": r["snippet"],
                        "queries": [],
                    },
                )
                entry["queries"].append(q)
                continue
            p = PROFILE_RE.search(r["url"])
            if p and p.group("user").lower() not in NOT_USERS:
                user = p.group("user")
                profiles.setdefault(user, {"username": user, "url": f"https://www.instagram.com/{user}/", "title": r["title"]})
        if len(reels) >= args.max:
            break

    out = {
        "searched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "engine": "duckduckgo-html",
        "time_filter": args.time,
        "queries": queries,
        "reels": list(reels.values())[: args.max],
        "profiles": list(profiles.values()),
        "errors": errors,
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"wrote {args.out}: {len(out['reels'])} reels, {len(out['profiles'])} profiles, {len(errors)} errors")
        for r in out["reels"]:
            print(f"- {r['url']}  @{r['username_hint'] or '?'}  {r['title'][:90]}")
        for e in errors:
            print(f"! {e['query']}: {e['error']}")
    else:
        print(text)


if __name__ == "__main__":
    main()
