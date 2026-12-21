"""Instagram content-intelligence library: one searchable SQLite (FTS5) database for every
creator, Reel, carousel and post researched, with dated metric snapshots, slide-by-slide text,
transcripts, analysis fields, patterns and content ideas.

Default DB: ./ig-research/library.db (override with --db or IGLIB_DB).

Evidence rules built in:
  * analysis_level is set ONLY by importers, from the files on disk:
      metadata  caption/metrics only (nothing watched)
      hook      Reel quick pass (first ~4 s of stills + first 20 s transcript)
      full      Reel full pass (stills across the whole video + full transcript)
      slides    carousel/photo post, every slide image captured
      partial   carousel with some slides missing (never treat as complete)
    `annotate` cannot raise it, so a caption-only entry can never pass as "watched".
  * Metrics are append-only snapshots (captured_at + source). Nothing is estimated.
  * Analysis text is split into verified fields (hooks, slide text, transcript) and
    `why_it_works` / `hypotheses`, which are explanations, not observations.

Commands (run with -h for options):
  init | import-all | import-run DIR | import-video DIR | import-carousel DIR | import-metrics FILE
  import-grid FILE | import-comments FILE | annotate CODE FILE.json | creator USER [--json FILE]
  pattern add FILE.json | pattern list | idea add FILE.json | idea list
  search QUERY | show CODE | top [--new-since D] | has CODE... [--from FILE] | creators | creator-report USER
  matrix [--by pillar|hook_type|cta_type|tag] | stats | export
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

CODE_RE = re.compile(r"(?:instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:p|reel|reels|tv)/)?([A-Za-z0-9_-]{9,14})/?$")
LEVEL_RANK = {"metadata": 0, "partial": 1, "hook": 2, "slides": 3, "full": 3}

SCHEMA = """
CREATE TABLE IF NOT EXISTS creators(
  username TEXT PRIMARY KEY, display_name TEXT, followers INTEGER, following INTEGER, posts_count INTEGER,
  bio TEXT, niche TEXT, positioning TEXT, audience TEXT, pillars TEXT, posting_pattern TEXT,
  strengths TEXT, gaps TEXT, notes TEXT, first_seen TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS creator_snapshots(
  id INTEGER PRIMARY KEY, username TEXT, captured_at TEXT, followers INTEGER, following INTEGER,
  posts_count INTEGER, grid_reels INTEGER, grid_median_views REAL, source TEXT,
  UNIQUE(username, captured_at, source));
CREATE TABLE IF NOT EXISTS posts(
  shortcode TEXT PRIMARY KEY, url TEXT, username TEXT, format TEXT, published TEXT, duration_s REAL,
  caption TEXT, transcript TEXT, slide_text TEXT, slide_count INTEGER,
  niche TEXT, pillar TEXT, topic TEXT, angle TEXT,
  hook_spoken TEXT, hook_onscreen TEXT, hook_visual TEXT, framework TEXT, cta TEXT, cta_type TEXT,
  creative_style TEXT, editing_notes TEXT, design_notes TEXT, why_it_works TEXT, hypotheses TEXT,
  takeaways TEXT, replicable_strategy TEXT, tags TEXT,
  analysis_level TEXT DEFAULT 'metadata', evidence_dir TEXT, analysis_source TEXT,
  analyzed_at TEXT, created_at TEXT, updated_at TEXT);
-- columns added after v1 are also applied to existing DBs by Lib._migrate()
CREATE TABLE IF NOT EXISTS slides(
  shortcode TEXT, n INTEGER, type TEXT, file TEXT, text TEXT, design_notes TEXT, PRIMARY KEY(shortcode, n));
CREATE TABLE IF NOT EXISTS metrics(
  id INTEGER PRIMARY KEY, shortcode TEXT, captured_at TEXT, views INTEGER, likes INTEGER, comments INTEGER,
  source TEXT, UNIQUE(shortcode, captured_at, source));
CREATE TABLE IF NOT EXISTS comments(
  id INTEGER PRIMARY KEY, shortcode TEXT, captured_at TEXT, at TEXT, text TEXT, likes INTEGER, is_creator INTEGER,
  UNIQUE(shortcode, at, text));
CREATE TABLE IF NOT EXISTS patterns(
  id INTEGER PRIMARY KEY, niche TEXT, kind TEXT, name TEXT UNIQUE, description TEXT, evidence TEXT,
  status TEXT DEFAULT 'hypothesis', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS ideas(
  id INTEGER PRIMARY KEY, niche TEXT, title TEXT UNIQUE, format TEXT, hook TEXT, outline TEXT, cta TEXT,
  pattern_ids TEXT, ref_codes TEXT, why_test TEXT, status TEXT DEFAULT 'idea', file TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS imports(path TEXT PRIMARY KEY, kind TEXT, imported_at TEXT, mtime REAL);
CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(shortcode UNINDEXED, username, niche, topic, body,
  tokenize='porter unicode61');
CREATE INDEX IF NOT EXISTS ix_metrics_code ON metrics(shortcode, captured_at);
CREATE INDEX IF NOT EXISTS ix_posts_user ON posts(username);
"""

NEW_POST_COLUMNS = ["hook_type", "pattern_interrupt", "curiosity_gap", "emotional_trigger", "target_audience",
                    "retention_devices", "better_version", "published_source", "source_path"]
# annotate may set these; format/published/url/analysis_level come from evidence only
POST_TEXT_FIELDS = ["niche", "pillar", "topic", "angle", "hook_spoken", "hook_onscreen", "hook_visual", "hook_type",
                    "pattern_interrupt", "curiosity_gap", "emotional_trigger", "target_audience", "retention_devices",
                    "framework", "cta", "cta_type", "creative_style", "editing_notes", "design_notes", "why_it_works",
                    "hypotheses", "takeaways", "replicable_strategy", "better_version", "tags", "analysis_source"]
FTS_FIELDS = ["caption", "transcript", "slide_text", "hook_spoken", "hook_onscreen", "hook_visual", "hook_type",
              "pattern_interrupt", "curiosity_gap", "emotional_trigger", "target_audience", "retention_devices", "angle",
              "pillar", "framework", "cta", "cta_type", "creative_style", "editing_notes", "design_notes", "why_it_works",
              "hypotheses", "takeaways", "replicable_strategy", "better_version", "tags", "analysis_source"]
CREATOR_FIELDS = ["display_name", "niche", "positioning", "audience", "pillars", "posting_pattern", "strengths",
                  "gaps", "notes", "bio"]
SC_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
IG_EPOCH_MS = 1314220021721  # media id >> 23 = ms since this epoch (vs yt-dlp dates: 168/169 exact, 1 off by a day)


def shortcode_date(code: str) -> str | None:
    """Publish date decoded offline from an 11-char shortcode (no network)."""
    if not code or len(code) != 11 or any(c not in SC_ALPHABET for c in code):
        return None
    n = 0
    for ch in code:
        n = n * 64 + SC_ALPHABET.index(ch)
    try:
        return datetime.fromtimestamp(((n >> 23) + IG_EPOCH_MS) / 1000, timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_count(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return int(v)
    t = str(v).strip().replace(",", "").replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KkMmBb]?)", t)
    return int(float(m.group(1)) * {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}[m.group(2).lower()]) if m else None


POST_URL_RE = re.compile(r"instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]{9,14})")
BARE_CODE_RE = re.compile(r"[A-Za-z0-9_-]{9,14}")


def code_of(s: str, strict: bool = True) -> str | None:
    """Post shortcode from a post URL or a bare code. Profile URLs are rejected (they are not posts)."""
    s = s.strip().split("#")[0].split("?")[0]  # share links carry ?igsh= / ?img_index=
    if "instagram.com" in s:
        m = POST_URL_RE.search(s)
        code = m.group(1) if m else None
    else:
        code = s.strip("/") if BARE_CODE_RE.fullmatch(s.strip("/")) else None
    if not code and strict:
        sys.exit(f"not a post shortcode or post URL (profile links are not posts): {s}")
    return code


def as_text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        return "\n".join(f"- {x}" if not str(x).startswith("- ") else str(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


class Lib:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._migrate()
        self.root = path.parent  # ig-research/

    def _migrate(self) -> None:
        have = {r["name"] for r in self.db.execute("PRAGMA table_info(posts)")}
        for col in NEW_POST_COLUMNS:
            if col not in have:
                self.db.execute(f"ALTER TABLE posts ADD COLUMN {col} TEXT")
        likes_type = next((r["type"] for r in self.db.execute("PRAGMA table_info(comments)") if r["name"] == "likes"), "")
        if likes_type.upper() == "TEXT":  # v1 stored comment likes as text
            self.db.executescript("""
              CREATE TABLE comments_v2(id INTEGER PRIMARY KEY, shortcode TEXT, captured_at TEXT, at TEXT, text TEXT,
                likes INTEGER, is_creator INTEGER, UNIQUE(shortcode, at, text));
              INSERT INTO comments_v2 SELECT id, shortcode, captured_at, at, text, CAST(REPLACE(likes, ',', '') AS INTEGER), is_creator FROM comments;
              DROP TABLE comments;
              ALTER TABLE comments_v2 RENAME TO comments;""")

    def fill_creator_niches(self) -> None:
        """Creators without a niche take the most common niche of their posts."""
        self.db.execute("""UPDATE creators SET niche = (
              SELECT p.niche FROM posts p WHERE p.username = creators.username AND p.niche IS NOT NULL
              GROUP BY p.niche ORDER BY COUNT(*) DESC LIMIT 1)
            WHERE niche IS NULL""")

    # ------------------------------------------------------------------ writes
    def upsert_creator(self, username: str, **f) -> None:
        if not username:
            return
        f = {k: v for k, v in f.items() if v is not None}
        cur = self.db.execute("SELECT username FROM creators WHERE username=?", (username,)).fetchone()
        if not cur:
            self.db.execute("INSERT INTO creators(username, first_seen, updated_at) VALUES(?,?,?)", (username, now(), now()))
        if f:
            sets = ", ".join(f"{k}=?" for k in f)
            self.db.execute(f"UPDATE creators SET {sets}, updated_at=? WHERE username=?", (*f.values(), now(), username))

    def upsert_post(self, code: str, level: str | None = None, fill: dict | None = None, **f) -> None:
        """Insert/update a post. `fill` fields are written only where the column is still empty
        (e.g. niche from a run folder never overwrites a niche set by annotate)."""
        f = {k: v for k, v in f.items() if v is not None and v != ""}
        row = self.db.execute("SELECT * FROM posts WHERE shortcode=?", (code,)).fetchone()
        if not row:
            self.db.execute("INSERT INTO posts(shortcode, created_at, updated_at) VALUES(?,?,?)", (code, now(), now()))
            row = self.db.execute("SELECT * FROM posts WHERE shortcode=?", (code,)).fetchone()
        old = row["analysis_level"] or "metadata"
        for k, v in (fill or {}).items():
            if v not in (None, "") and not row[k] and k not in f:
                f[k] = v
        if level and LEVEL_RANK.get(level, 0) >= LEVEL_RANK.get(old, 0):
            f["analysis_level"] = level
            f["analyzed_at"] = now()
        fmt = f.get("format") or row["format"]
        if fmt == "upload":
            f.setdefault("url", f.get("source_path") or row["source_path"])
        elif not row["url"] or f.get("format"):
            f.setdefault("url", f"https://www.instagram.com/{'reel' if fmt == 'reel' else 'p'}/{code}/")
        if f.get("published"):
            f.setdefault("published_source", "yt-dlp / page")
        elif not row["published"] and fmt != "upload" and shortcode_date(code):
            f["published"], f["published_source"] = shortcode_date(code), "decoded from shortcode"
        if f:
            sets = ", ".join(f"{k}=?" for k in f)
            self.db.execute(f"UPDATE posts SET {sets}, updated_at=? WHERE shortcode=?", (*f.values(), now(), code))
        self.reindex(code)

    def add_metric(self, code, captured_at, views=None, likes=None, comments=None, source="") -> bool:
        if views is None and likes is None and comments is None:
            return False
        cur = self.db.execute("INSERT OR IGNORE INTO metrics(shortcode, captured_at, views, likes, comments, source) "
                              "VALUES(?,?,?,?,?,?)", (code, captured_at, views, likes, comments, source))
        return cur.rowcount > 0

    def reindex(self, code: str) -> None:
        p = self.db.execute("SELECT * FROM posts WHERE shortcode=?", (code,)).fetchone()
        if not p:
            return
        body = "\n".join(str(p[k]) for k in FTS_FIELDS if p[k])
        self.db.execute("DELETE FROM posts_fts WHERE shortcode=?", (code,))
        self.db.execute("INSERT INTO posts_fts(shortcode, username, niche, topic, body) VALUES(?,?,?,?,?)",
                        (code, p["username"] or "", p["niche"] or "", p["topic"] or "", body))

    def seen_file(self, path: Path, kind: str) -> bool:
        """True if this exact file version was imported before (skip re-import)."""
        key, mt = str(path.resolve()), path.stat().st_mtime
        r = self.db.execute("SELECT mtime FROM imports WHERE path=?", (key,)).fetchone()
        if r and abs(r["mtime"] - mt) < 1e-6:
            return True
        self.db.execute("INSERT OR REPLACE INTO imports(path, kind, imported_at, mtime) VALUES(?,?,?,?)", (key, kind, now(), mt))
        return False

    # ----------------------------------------------------------------- importers
    def _rel(self, d: Path) -> str:
        return str(d.relative_to(self.root.parent)) if d.is_relative_to(self.root.parent) else str(d)

    def import_video(self, d: Path, niche: str | None = None, force=False, ig_only=False) -> str | None:
        a = d / "analysis.json"
        if not a.exists():
            return None
        an = json.loads(a.read_text(encoding="utf-8"))
        m = re.search(r"/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", an.get("source", ""))
        if ig_only and not m:  # local uploads/tests are imported only on request (import-video)
            return None
        if not force and self.seen_file(a, "video"):
            return None
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8")) if (d / "meta.json").exists() else {}
        code = m.group(1) if m else d.name
        tr = (d / "transcript.txt").read_text(encoding="utf-8") if (d / "transcript.txt").exists() else None
        level = "hook" if an.get("quick") else "full"
        ud = meta.get("upload_date")
        user = meta.get("channel") or meta.get("uploader_id")
        hw = (an.get("hook_words_0_3s") or "").strip()
        fields = dict(format="reel" if m else "upload", username=user,
                      published=f"{ud[:4]}-{ud[4:6]}-{ud[6:]}" if ud else None,
                      duration_s=an.get("duration_s"), caption=meta.get("description"), transcript=tr,
                      evidence_dir=self._rel(d))
        if not m:
            fields["source_path"] = an.get("source")
        self.upsert_post(code, level=level, fill={
            "niche": niche,
            # verified words only (Whisper, first 3 s); annotate replaces it with the reviewed hook
            "hook_spoken": f"\"{hw}\" (auto: Whisper words 0-3 s; names unverified)" if hw else None,
        }, **fields)
        if user:
            self.upsert_creator(user, display_name=meta.get("uploader"))
        cap = datetime.fromtimestamp(a.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        self.add_metric(code, cap, None, meta.get("like_count"), meta.get("comment_count"), "yt-dlp (analyze_video)")
        return code

    def import_carousel(self, d: Path, niche: str | None = None, force=False) -> str | None:
        mf, sf = d / "meta.json", d / "slides.json"
        if not (mf.exists() and sf.exists()) or (not force and self.seen_file(sf, "carousel")):
            return None
        meta = json.loads(mf.read_text(encoding="utf-8"))
        slides = json.loads(sf.read_text(encoding="utf-8"))
        code = meta["shortcode"]
        if "complete" in meta:
            complete = bool(meta["complete"])
        else:  # v1 captures: video slides count only if their video was saved
            complete = sum(1 for s in slides if s.get("file") and (s["type"] == "image" or s.get("video"))) == meta.get("slide_count")
        fmt = "carousel" if meta.get("type") == "carousel" else "static"
        self.upsert_post(code, level="slides" if complete else "partial", fill={"niche": niche}, format=fmt,
                         username=meta.get("username"), published=meta.get("date"), caption=meta.get("caption"),
                         slide_count=meta.get("slide_count"), evidence_dir=self._rel(d))
        for s in slides:
            self.db.execute("INSERT INTO slides(shortcode, n, type, file) VALUES(?,?,?,?) "
                            "ON CONFLICT(shortcode, n) DO UPDATE SET type=excluded.type, file=excluded.file",
                            (code, s["n"], s["type"], s.get("file")))
        self.upsert_creator(meta.get("username"), display_name=meta.get("creator"))
        self.add_metric(code, meta.get("collected_at"), None, meta.get("likes"), meta.get("comments"), "yt-dlp (carousel_capture)")
        return code

    def import_metrics(self, f: Path, niche: str | None = None, force=False) -> int:
        data = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("reels"), list):
            return -1
        if not force and self.seen_file(f, "metrics"):
            return 0
        cap = data.get("collected_at") or now()
        n = 0
        for r in data["reels"]:
            code = r.get("shortcode")
            if not code:
                continue
            ok = (r.get("status") or "ok") == "ok"
            self.upsert_post(code, fill={"niche": niche}, format="reel", username=r.get("username"),
                             published=r.get("date"), duration_s=r.get("duration"),
                             caption=r.get("caption") if ok else None)
            if r.get("username"):
                self.upsert_creator(r["username"], display_name=r.get("creator"))
            vsrc = r.get("views_source") or ""
            if r.get("views") is not None and vsrc.startswith("profile grid"):
                m = re.search(r"(\d{4}-\d{2}-\d{2}T[\d:.]+Z?)", vsrc)
                self.add_metric(code, m.group(1) if m else cap, r["views"], None, None, "profile grid (logged out)")
            elif r.get("views") is not None:
                self.add_metric(code, cap, r["views"], None, None, vsrc or "yt-dlp")
            if ok and not r.get("reused_from_library"):  # reused rows are already stored with their real date
                n += self.add_metric(code, cap, None, r.get("likes"), r.get("comments"), "yt-dlp (reel_metrics)")
        return n

    def import_grid(self, f: Path, niche: str | None = None, force=False) -> int:
        g = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(g, dict) or "items" not in g or "username" not in g:
            return -1
        if not force and self.seen_file(f, "grid"):
            return 0
        user, cap = g["username"], g.get("captured_at") or now()
        pm = g.get("profile_meta") or ""
        fol = re.search(r"([\d.,]+[KMB]?) Followers", pm)
        fing = re.search(r"([\d.,]+[KMB]?) Following", pm)
        posts = re.search(r"([\d.,]+[KMB]?) Posts", pm)
        disp = re.search(r"from (.+?) \(@", pm)
        self.upsert_creator(user, followers=parse_count(fol.group(1)) if fol else None,
                            following=parse_count(fing.group(1)) if fing else None,
                            posts_count=parse_count(posts.group(1)) if posts else None,
                            display_name=disp.group(1) if disp else None, bio=g.get("bio"))
        views, n = [], 0
        for it in g["items"]:
            fmt = it.get("format") or "reel"
            v = parse_count(it.get("views"))
            pub = None
            if it.get("date_from_alt"):
                try:
                    pub = datetime.strptime(it["date_from_alt"], "%B %d, %Y").strftime("%Y-%m-%d")
                except ValueError:
                    pass
            self.upsert_post(it["shortcode"], fill={"niche": niche}, format=fmt, username=user, published=pub,
                             published_source="profile grid alt text" if pub else None)
            if v is not None and fmt == "reel":
                views.append(v)
                n += self.add_metric(it["shortcode"], cap, v, None, None, "profile grid (logged out)")
        tab = g.get("tab") or "reels"
        self.db.execute("INSERT OR IGNORE INTO creator_snapshots(username, captured_at, followers, following, posts_count,"
                        " grid_reels, grid_median_views, source) VALUES(?,?,?,?,?,?,?,?)",
                        (user, cap, parse_count(fol.group(1)) if fol else None, parse_count(fing.group(1)) if fing else None,
                         parse_count(posts.group(1)) if posts else None, len(views) if tab == "reels" else None,
                         statistics.median(views) if views else None, f"{tab} tab (logged out)"))
        return n

    def import_comments(self, f: Path, force=False) -> int:
        c = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(c, dict) or "comments" not in c or not c.get("shortcode"):
            return -1
        if not force and self.seen_file(f, "comments"):
            return 0
        n = 0
        self.upsert_post(c["shortcode"], username=c.get("author"))
        for x in c["comments"]:
            cur = self.db.execute("INSERT OR IGNORE INTO comments(shortcode, captured_at, at, text, likes, is_creator) "
                                  "VALUES(?,?,?,?,?,?)", (c["shortcode"], c.get("captured_at"), x.get("at"), x.get("text"),
                                                          parse_count(x.get("likes")) or 0, 1 if x.get("is_creator") else 0))
            n += cur.rowcount
        return n

    def import_run(self, d: Path, niche: str | None, force=False) -> dict:
        if (d / "niche.txt").exists():  # explicit niche beats the folder-name slug
            niche = (d / "niche.txt").read_text(encoding="utf-8-sig").strip() or niche
        out = {"niche": niche, "grids": 0, "metric_rows": 0, "comment_rows": 0}
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict) and "items" in data and "username" in data:
                self.import_grid(f, niche, force)
                out["grids"] += 1
            elif isinstance(data, dict) and isinstance(data.get("reels"), list):
                out["metric_rows"] += max(self.import_metrics(f, niche, force), 0)
            elif isinstance(data, dict) and "comments" in data and data.get("shortcode"):
                out["comment_rows"] += max(self.import_comments(f, force), 0)
        return out

    # ------------------------------------------------------------------ reads
    def latest(self, code: str) -> dict:
        q = lambda col: self.db.execute(
            f"SELECT {col}, captured_at, source FROM metrics WHERE shortcode=? AND {col} IS NOT NULL "
            "ORDER BY captured_at DESC LIMIT 1", (code,)).fetchone()
        out = {}
        for col in ("views", "likes", "comments"):
            r = q(col)
            out[col] = r[col] if r else None
            out[col + "_src"] = f"{r['source']}, {r['captured_at'][:10]}" if r else None
        return out

    def creator_median(self, user: str):
        r = self.db.execute("SELECT grid_median_views, captured_at FROM creator_snapshots WHERE username=? AND "
                            "grid_median_views IS NOT NULL ORDER BY captured_at DESC LIMIT 1", (user,)).fetchone()
        return (r["grid_median_views"], r["captured_at"][:10]) if r else (None, None)

    def enriched(self, rows) -> list[dict]:
        out = []
        for p in rows:
            d = dict(p)
            d.update(self.latest(d["shortcode"]))
            med, _ = self.creator_median(d.get("username") or "")
            d["outlier_x"] = round(d["views"] / med, 2) if med and d.get("views") else None
            c = self.db.execute("SELECT followers FROM creators WHERE username=?", (d.get("username"),)).fetchone()
            d["followers"] = c["followers"] if c else None
            if d.get("views") and d.get("likes") is not None:
                d["er_views_pct"] = round(100 * (d["likes"] + (d.get("comments") or 0)) / d["views"], 2)
            if d.get("followers") and d.get("likes") is not None:
                d["er_followers_pct"] = round(100 * (d["likes"] + (d.get("comments") or 0)) / d["followers"], 2)
            if d.get("published"):
                try:
                    d["age_days"] = (datetime.now(timezone.utc).date() - datetime.strptime(d["published"], "%Y-%m-%d").date()).days
                except ValueError:
                    pass
            fs = self.db.execute("SELECT MIN(captured_at) FROM metrics WHERE shortcode=?", (d["shortcode"],)).fetchone()[0]
            d["first_seen"] = (fs or d.get("created_at") or "")[:10]
            if d.get("slide_count"):
                d["slides_transcribed"] = self.db.execute(
                    "SELECT COUNT(*) FROM slides WHERE shortcode=? AND text IS NOT NULL", (d["shortcode"],)).fetchone()[0]
            out.append(d)
        return out

    def freshness(self, code: str, stale_days: int) -> str:
        r = self.db.execute("SELECT MAX(captured_at) FROM metrics WHERE shortcode=? AND (likes IS NOT NULL OR views IS NOT NULL)",
                            (code,)).fetchone()[0]
        if not r:
            return "metrics: none"
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(r.replace("Z", "+00:00"))).days
        return f"metrics {r[:10]} age={age}d {'FRESH' if age <= stale_days else f'STALE(>{stale_days}d)'}"


# ---------------------------------------------------------------------- output


def fmt_n(v):
    return f"{v:,}" if isinstance(v, int) else ("" if v is None else str(v))


def hook_of(d: dict) -> str:
    """Reviewed hook if any; otherwise auto hook; otherwise the caption, labelled as such."""
    spoken, onscreen = d.get("hook_spoken") or "", d.get("hook_onscreen") or ""
    if spoken and "(auto:" not in spoken:
        return spoken
    if onscreen:
        return onscreen
    if spoken:
        return spoken
    cap = (d.get("caption") or "").split("\n")[0]
    return f"caption: {cap}" if cap else ""


def one_line(d: dict) -> str:
    hook = hook_of(d)[:90]
    return (f"{d['shortcode']:<12} {d.get('format') or '?':<8} @{(d.get('username') or '?'):<22} "
            f"views {fmt_n(d.get('views')) or '-':>9}  out {str(d.get('outlier_x') or '-'):>6}  likes {fmt_n(d.get('likes')) or '-':>7}  "
            f"cmts {fmt_n(d.get('comments')) or '-':>6}  {d.get('published') or '':<10}  [{d.get('analysis_level')}]  {hook}")


def show(lib: Lib, code: str) -> None:
    p = lib.db.execute("SELECT * FROM posts WHERE shortcode=?", (code,)).fetchone()
    if not p:
        sys.exit(f"{code}: not in the library")
    d = lib.enriched([p])[0]
    print(f"# {code}  ({d.get('format')}, @{d.get('username')})\n{d.get('url')}")
    print(f"published {d.get('published')} ({d.get('published_source') or '-'})  ·  analysis level: {d.get('analysis_level')}"
          + (f" ({d.get('slides_transcribed')}/{d.get('slide_count')} slides transcribed)" if d.get("slide_count") else "")
          + f"  ·  evidence: {d.get('evidence_dir') or '-'}")
    print(f"views {fmt_n(d.get('views')) or 'not public (logged out)'} [{d.get('views_src') or '-'}]  ·  likes {fmt_n(d.get('likes'))} "
          f"[{d.get('likes_src') or '-'}]  ·  comments {fmt_n(d.get('comments'))}  ·  outlier {d.get('outlier_x') or '-'}x  ·  "
          f"ER/views {d.get('er_views_pct') or '-'}%  ·  ER/followers {d.get('er_followers_pct') or '-'}% (derived)")
    for k in ("niche", "pillar", "topic", "angle", "target_audience", "hook_spoken", "hook_onscreen", "hook_visual", "hook_type",
              "pattern_interrupt", "curiosity_gap", "emotional_trigger", "retention_devices", "framework", "cta", "cta_type",
              "creative_style", "editing_notes", "design_notes", "takeaways", "why_it_works", "hypotheses",
              "replicable_strategy", "better_version", "tags", "analysis_source"):
        if d.get(k):
            print(f"\n## {k}\n{d[k]}")
    slides = lib.db.execute("SELECT * FROM slides WHERE shortcode=? ORDER BY n", (code,)).fetchall()
    if slides:
        print(f"\n## slides ({len(slides)}/{d.get('slide_count')})")
        for s in slides:
            print(f"[{s['n']}] ({s['type']}) {s['text'] or '(text not yet transcribed)'}" + (f"\n    design: {s['design_notes']}" if s["design_notes"] else ""))
    if d.get("transcript"):
        print(f"\n## transcript\n{d['transcript']}")
    if d.get("caption"):
        print(f"\n## caption\n{d['caption']}")
    hist = lib.db.execute("SELECT * FROM metrics WHERE shortcode=? ORDER BY captured_at", (code,)).fetchall()
    if hist:
        print("\n## metric history")
        for h in hist:
            print(f"{h['captured_at'][:16]}  views {fmt_n(h['views']) or '-':>9}  likes {fmt_n(h['likes']) or '-':>7}  comments {fmt_n(h['comments']) or '-':>6}  ({h['source']})")
    com = lib.db.execute("SELECT * FROM comments WHERE shortcode=? ORDER BY at", (code,)).fetchall()
    if com:
        print(f"\n## comment sample ({len(com)}, logged out, usernames omitted)")
        for c in com:
            print(f"- {'[creator] ' if c['is_creator'] else ''}{c['text'][:160]}  ({c['likes']} likes)")


def matrix(lib: Lib, niche: str | None, by: str, min_level: str | None) -> list[dict]:
    """Group posts by a strategy field (pillar, hook_type, cta_type, tag, niche) x format, with
    counts, creators and median outlier: the raw material for gap/opportunity analysis."""
    sql, args = "SELECT * FROM posts WHERE 1=1", []
    if niche:
        sql += " AND niche=?"
        args.append(niche)
    rows = lib.enriched(lib.db.execute(sql, args).fetchall())
    if min_level:
        rows = [r for r in rows if LEVEL_RANK.get(r.get("analysis_level"), 0) >= LEVEL_RANK.get(min_level, 0)]
    cells: dict = {}
    for r in rows:
        if "re-upload" in (r.get("tags") or ""):
            continue  # a re-post counts with its original, not as a second winner
        field = "tags" if by == "tag" else by
        if by in ("tag", "hook_type", "cta_type"):  # multi-value, comma-separated vocabulary
            keys = [t.strip() for t in (r.get(field) or "").split(",") if t.strip()]
        else:
            keys = [(r.get(by) or "").strip()] if r.get(by) else []
        for k in keys:
            c = cells.setdefault((k, r.get("format") or "?"), {"posts": [], "creators": set(), "outliers": [], "views": []})
            c["posts"].append(r["shortcode"])
            c["creators"].add(r.get("username") or "?")
            if r.get("outlier_x"):
                c["outliers"].append(r["outlier_x"])
            if r.get("views"):
                c["views"].append(r["views"])
    out = []
    for (k, fmt), c in cells.items():
        out.append({"value": k, "format": fmt, "posts": len(c["posts"]), "creators": len(c["creators"]),
                    "median_outlier": round(statistics.median(c["outliers"]), 2) if c["outliers"] else None,
                    "median_views": int(statistics.median(c["views"])) if c["views"] else None,
                    "codes": c["posts"][:8]})
    return sorted(out, key=lambda x: (-(x["median_outlier"] or 0), -x["posts"]))


def export(lib: Lib, md_path: Path, json_path: Path | None) -> None:
    rows = lib.enriched(lib.db.execute("SELECT * FROM posts").fetchall())
    creators = [dict(c) for c in lib.db.execute("SELECT * FROM creators ORDER BY followers DESC NULLS LAST")]
    patterns = [dict(p) for p in lib.db.execute("SELECT * FROM patterns ORDER BY niche, kind")]
    ideas = [dict(i) for i in lib.db.execute("SELECT * FROM ideas ORDER BY id DESC")]
    lvl = {}
    for r in rows:
        lvl[r["analysis_level"]] = lvl.get(r["analysis_level"], 0) + 1
    cell = lambda s: (s or "").replace("|", "/").replace("\n", " ")
    L = ["# Instagram content-intelligence library", "",
         f"Generated {now()} (UTC) from `{lib.path.name}`. This file is generated: never edit it by hand. "
         "Search with `ig_library.py search \"<words>\"`; open an entry with `ig_library.py show <shortcode>`.", "",
         f"**{len(rows)} posts · {len(creators)} creators · {len(patterns)} patterns · {len(ideas)} ideas.** "
         f"Analysis depth: " + ", ".join(f"{k} {v}" for k, v in sorted(lvl.items(), key=lambda x: -LEVEL_RANK.get(x[0], 0))) + ".",
         "", "Levels: `full` = whole Reel watched (frames + transcript) · `slides` = every carousel slide captured (see transcribed count) · "
         "`hook` = first seconds watched · `partial` = some slides missing · `metadata` = caption/metrics only, NOT watched. "
         "Hooks marked `(auto: …)` are raw Whisper words, not yet reviewed; `caption:` means no hook was captured.", "",
         "Metrics are logged-out public numbers with their source; blank = not public. Outlier = views ÷ creator's latest grid median.", ""]

    # 1. Best references: watched, strong, recent
    best = sorted([r for r in rows if LEVEL_RANK.get(r.get("analysis_level"), 0) >= 2
                   and ((r.get("outlier_x") or 0) >= 3 or r.get("why_it_works") or r.get("replicable_strategy"))
                   and (r.get("age_days") is None or r["age_days"] <= 120)],
                  key=lambda r: (r.get("outlier_x") or 0, r.get("views") or 0), reverse=True)[:25]
    L += ["## Best references to reuse (watched, ≥3x outlier or analysed, ≤120 days)", "",
          "| Post | Creator | Format | Level | Views | Outlier | Published | Hook | What to adapt |", "|---|---|---|---|---|---|---|---|---|"]
    for r in best:
        L.append(f"| [{r['shortcode']}]({r['url']}) | @{r.get('username') or '?'} | {r.get('format')} | {r.get('analysis_level')} | "
                 f"{fmt_n(r.get('views'))} | {(str(r['outlier_x']) + 'x') if r.get('outlier_x') else ''} | {r.get('published') or ''} | "
                 f"{cell(hook_of(r))[:90]} | {cell(r.get('replicable_strategy'))[:90]} |")
    # 2. Watch queue: outliers nobody has watched yet
    queue = sorted([r for r in rows if r.get("analysis_level") == "metadata" and (r.get("outlier_x") or 0) >= 3],
                   key=lambda r: r["outlier_x"], reverse=True)[:20]
    if queue:
        L += ["", "## Watch queue: outliers not yet watched (run analyze_video.py, then annotate)", "",
              "| Post | Creator | Views | Outlier | Published | Caption opening |", "|---|---|---|---|---|---|"]
        for r in queue:
            L.append(f"| [{r['shortcode']}]({r['url']}) | @{r.get('username') or '?'} | {fmt_n(r.get('views'))} | {r['outlier_x']}x | "
                     f"{r.get('published') or ''} | {cell((r.get('caption') or '').split(chr(10))[0])[:80]} |")
    # 3. Patterns and ideas (the strategy layer)
    if patterns:
        L += ["", "## Patterns", ""]
        for p in patterns:
            L.append(f"- **{p['name']}** ({p['kind']}, {p['niche']}, {p['status']}): {p['description']}  Evidence: {p['evidence']}")
    if ideas:
        L += ["", "## Content ideas", "", "| # | Idea | Format | Status | Hook | Refs | Patterns |", "|---|---|---|---|---|---|---|"]
        for i in ideas:
            L.append(f"| {i['id']} | {cell(i['title'])} | {i.get('format') or ''} | {i.get('status') or ''} | {cell(i.get('hook'))[:90]} | "
                     f"{i.get('ref_codes') or ''} | {i.get('pattern_ids') or ''} |")
    # 4. Creators
    L += ["", "## Creators", "", "| Creator | Followers | Niche | Grid median views | Top outlier | Posts in library | Positioning |",
          "|---|---|---|---|---|---|---|"]
    for c in creators:
        mine = [r for r in rows if r.get("username") == c["username"]]
        med, when = lib.creator_median(c["username"])
        top = max((r for r in mine if r.get("outlier_x")), key=lambda r: r["outlier_x"], default=None)
        top_cell = f"[{top['shortcode']}]({top['url']}) {top['outlier_x']}x" if top else ""
        med_cell = (fmt_n(int(med)) + f" ({when})") if med else ""
        L.append(f"| [@{c['username']}](https://www.instagram.com/{c['username']}/) | {fmt_n(c.get('followers'))} | {c.get('niche') or ''} | "
                 f"{med_cell} | {top_cell} | {len(mine)} | {cell(c.get('positioning'))[:90]} |")
    # 5. Tag index
    tags: dict = {}
    for r in rows:
        for t in [t.strip() for t in (r.get("tags") or "").split(",") if t.strip()]:
            tags.setdefault(t, []).append(r["shortcode"])
    if tags:
        L += ["", "## Tag index", ""]
        for t in sorted(tags):
            L.append(f"- **{t}**: " + ", ".join(tags[t]))
    # 6. By niche -> format, ranked by performance (posts with a creator and at least one metric)
    main = [r for r in rows if r.get("username") and (r.get("views") or r.get("likes") is not None)]
    rest = [r for r in rows if r not in main]
    for niche in sorted({r.get("niche") or "unassigned" for r in main}):
        L += ["", f"## Niche: {niche}", ""]
        sub = [r for r in main if (r.get("niche") or "unassigned") == niche]
        for fmt in ("reel", "carousel", "static", "upload", None):
            part = sorted([r for r in sub if r.get("format") == fmt], key=lambda r: (r.get("views") or 0, r.get("likes") or 0), reverse=True)
            if not part:
                continue
            L += [f"### {fmt or 'unknown format'} ({len(part)})", "",
                  "| Post | Creator | Level | Views | Outlier | Likes | Comments | Published | Topic / hook |",
                  "|---|---|---|---|---|---|---|---|---|"]
            for r in part:
                L.append(f"| [{r['shortcode']}]({r['url']}) | @{r.get('username') or '?'} | {r.get('analysis_level')} | {fmt_n(r.get('views'))} | "
                         f"{(str(r['outlier_x']) + 'x') if r.get('outlier_x') else ''} | {fmt_n(r.get('likes'))} | {fmt_n(r.get('comments'))} | "
                         f"{r.get('published') or ''} | {cell(r.get('topic') or hook_of(r))[:80]} |")
    # 7. Analysed entries in full
    analysed = [r for r in rows if LEVEL_RANK.get(r.get("analysis_level"), 0) >= 2 and (r.get("takeaways") or r.get("why_it_works") or r.get("replicable_strategy"))]
    if analysed:
        L += ["", "## Analysed entries", ""]
        for r in sorted(analysed, key=lambda r: r.get("views") or r.get("likes") or 0, reverse=True):
            L += [f"### [{r['shortcode']}]({r['url']}) · @{r.get('username')} · {r.get('format')} · {r.get('analysis_level')}",
                  f"- **Metrics:** views {fmt_n(r.get('views')) or 'not public (logged out)'} · likes {fmt_n(r.get('likes'))} · comments {fmt_n(r.get('comments'))} · published {r.get('published')}"]
            for k, lab in (("topic", "Topic"), ("hook_spoken", "Hook (spoken)"), ("hook_onscreen", "Hook (on-screen)"),
                           ("hook_type", "Hook type"), ("framework", "Framework"), ("cta", "CTA"),
                           ("why_it_works", "Why it works (hypothesis)"), ("hypotheses", "Hypotheses"),
                           ("replicable_strategy", "Replicable strategy")):
                if r.get(k):
                    L.append(f"- **{lab}:** {r[k]}")
            L.append("")
    if rest:
        L += ["", f"## Appendix: {len(rest)} posts without creator or metrics (search/show still work)", "",
              ", ".join(f"[{r['shortcode']}]({r['url']})" for r in rest)]
    md_path.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {md_path}")
    if json_path:
        slides = {}
        for s in lib.db.execute("SELECT * FROM slides ORDER BY shortcode, n"):
            slides.setdefault(s["shortcode"], []).append(dict(s))
        for r in rows:
            r["slides"] = slides.get(r["shortcode"], [])
        json_path.write_text(json.dumps({"generated_at": now(), "posts": rows, "creators": creators,
                                         "patterns": patterns, "ideas": ideas}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote {json_path}")


# ------------------------------------------------------------------------ main


def codes_from(items: list[str], from_file: str | None) -> list[str]:
    raw = list(items)
    if from_file:
        txt = Path(from_file).read_text(encoding="utf-8")
        if from_file.endswith(".json"):
            data = json.loads(txt)
            rows = (data.get("reels") or data.get("items") or []) if isinstance(data, dict) else data
            raw += [r.get("url") or r.get("shortcode") for r in rows if isinstance(r, dict)]
        else:
            raw += [line.strip() for line in txt.splitlines() if line.strip()]
    out = []
    for s in raw:
        if s:
            c = code_of(s, strict=False)
            if not c:
                print(f"skipped (not a post URL/shortcode): {s}", file=sys.stderr)
            elif c not in out:
                out.append(c)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.environ.get("IGLIB_DB") or str(Path.cwd() / "ig-research" / "library.db"))
    sp = ap.add_subparsers(dest="cmd", required=True)
    formats = ["reel", "carousel", "static", "upload"]
    sp.add_parser("init")
    s = sp.add_parser("import-all", help="scan ig-research/ (run folders, videos/, posts/) and import anything new")
    s.add_argument("--force", action="store_true")
    for name in ("import-run", "import-video", "import-carousel", "import-metrics", "import-grid", "import-comments"):
        s = sp.add_parser(name)
        s.add_argument("path")
        s.add_argument("--niche")
        s.add_argument("--force", action="store_true")
    s = sp.add_parser("annotate", help="add analysis fields / slide text from a JSON file")
    s.add_argument("code")
    s.add_argument("file")
    s = sp.add_parser("creator")
    s.add_argument("username")
    s.add_argument("--json")
    for name in ("pattern", "idea"):
        s = sp.add_parser(name)
        s.add_argument("action", choices=["add", "list"])
        s.add_argument("file", nargs="?")
        s.add_argument("--niche")
    s = sp.add_parser("search")
    s.add_argument("query")
    s.add_argument("--niche")
    s.add_argument("--format", choices=formats)
    s.add_argument("--creator")
    s.add_argument("--min-views", type=int)
    s.add_argument("--level", help="minimum analysis level: hook, slides, full")
    s.add_argument("--limit", type=int, default=20)
    s = sp.add_parser("show")
    s.add_argument("code")
    s = sp.add_parser("top")
    s.add_argument("--niche")
    s.add_argument("--format", choices=formats)
    s.add_argument("--creator")
    s.add_argument("--by", default="views", choices=["views", "outlier", "likes", "comments", "er"])
    s.add_argument("--days", type=int, help="published within N days (dates from yt-dlp, or decoded from the shortcode)")
    s.add_argument("--new-since", help="YYYY-MM-DD: only posts first seen in the library on/after this date")
    s.add_argument("--limit", type=int, default=20)
    s = sp.add_parser("has", help="reuse check: NEW / IN LIBRARY + depth + metric freshness, for one or many posts")
    s.add_argument("codes", nargs="*")
    s.add_argument("--from", dest="from_file", help="discovered.json / metrics.json / grid json / .txt of URLs")
    s.add_argument("--stale-days", type=int, default=7)
    s = sp.add_parser("creators")
    s.add_argument("--niche")
    s = sp.add_parser("creator-report")
    s.add_argument("username")
    s = sp.add_parser("matrix", help="topic/format grid for gap analysis")
    s.add_argument("--niche")
    s.add_argument("--by", default="pillar", choices=["pillar", "hook_type", "cta_type", "tag", "niche", "topic"])
    s.add_argument("--level", help="minimum analysis level")
    sp.add_parser("stats")
    s = sp.add_parser("export")
    s.add_argument("--md")
    s.add_argument("--json")
    a = ap.parse_args()

    lib = Lib(Path(a.db))
    cmd = a.cmd
    try:
        if cmd == "init":
            print(f"library ready: {lib.path}")
        elif cmd == "import-all":
            root = lib.root
            tot = {"videos": 0, "carousels": 0, "runs": 0}
            for d in sorted((root / "videos").glob("*")) if (root / "videos").exists() else []:
                tot["videos"] += bool(lib.import_video(d, force=a.force, ig_only=True))
            for d in sorted((root / "posts").glob("*")) if (root / "posts").exists() else []:
                tot["carousels"] += bool(lib.import_carousel(d, force=a.force))
            for d in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in ("videos", "posts", "uploads")
                            and not p.name.startswith(("_", "."))):
                niche = re.sub(r"^(\d{4}-\d{2}-\d{2}-|test-)", "", d.name)
                r = lib.import_run(d, niche, a.force)
                tot["runs"] += 1
                print(f"run {d.name}: {r}")
            for d in sorted((root / "videos").glob("*")) if (root / "videos").exists() else []:
                lib.import_video(d, force=True, ig_only=True)  # re-apply evidence after metrics rows created the posts
            lib.fill_creator_niches()
            print(f"imported: {tot}")
        elif cmd == "import-run":
            print(lib.import_run(Path(a.path), a.niche, a.force))
            lib.fill_creator_niches()
        elif cmd == "import-video":
            print(lib.import_video(Path(a.path), a.niche, force=True) or "nothing imported (no analysis.json)")
        elif cmd == "import-carousel":
            print(lib.import_carousel(Path(a.path), a.niche, force=True) or "nothing imported (no meta.json/slides.json)")
        elif cmd == "import-metrics":
            print(f"{lib.import_metrics(Path(a.path), a.niche, a.force)} metric rows")
        elif cmd == "import-grid":
            print(f"{lib.import_grid(Path(a.path), a.niche, a.force)} view snapshots")
        elif cmd == "import-comments":
            print(f"{lib.import_comments(Path(a.path), a.force)} comments")
        elif cmd == "annotate":
            code = code_of(a.code)
            if not lib.db.execute("SELECT 1 FROM posts WHERE shortcode=?", (code,)).fetchone():
                sys.exit(f"{code}: import its evidence first (import-video / import-carousel / import-metrics)")
            data = json.loads(Path(a.file).read_text(encoding="utf-8"))
            slides = data.pop("slides", None)
            creator = data.pop("creator", None)
            bad = [k for k in data if k not in POST_TEXT_FIELDS]
            if bad:
                sys.exit(f"unknown or evidence-only fields: {bad}. Allowed: {POST_TEXT_FIELDS}")
            if slides:
                known = {r["n"] for r in lib.db.execute("SELECT n FROM slides WHERE shortcode=? AND file IS NOT NULL", (code,))}
                missing = [s["n"] for s in slides if s["n"] not in known]
                if missing:
                    sys.exit(f"{code}: slides {missing} were never captured; run carousel_capture.py + import first")
            lib.upsert_post(code, **{k: as_text(v) for k, v in data.items()})
            if slides:
                for s in slides:
                    lib.db.execute("UPDATE slides SET text=?, design_notes=COALESCE(?, design_notes) WHERE shortcode=? AND n=?",
                                   (s.get("text"), s.get("design_notes"), code, s["n"]))
                txt = "\n".join(f"[{s['n']}] {s['text']}" for s in lib.db.execute(
                    "SELECT n, text FROM slides WHERE shortcode=? AND text IS NOT NULL ORDER BY n", (code,)))
                lib.upsert_post(code, slide_text=txt)
            if creator:
                p = lib.db.execute("SELECT username FROM posts WHERE shortcode=?", (code,)).fetchone()
                lib.upsert_creator(p["username"], **{k: as_text(v) for k, v in creator.items() if k in CREATOR_FIELDS})
            lib.fill_creator_niches()
            print(f"annotated {code}")
        elif cmd == "creator":
            u = a.username.lstrip("@")
            if a.json:
                data = json.loads(Path(a.json).read_text(encoding="utf-8"))
                lib.upsert_creator(u, **{k: as_text(v) for k, v in data.items() if k in CREATOR_FIELDS})
            c = lib.db.execute("SELECT * FROM creators WHERE username=?", (u,)).fetchone()
            print(json.dumps(dict(c), ensure_ascii=False, indent=2) if c else f"@{u}: not in the library")
        elif cmd in ("pattern", "idea"):
            table = cmd + "s"
            if a.action == "add":
                if not a.file or not Path(a.file).exists():
                    sys.exit(f"usage: ig_library.py {cmd} add <file.json>  (file not found: {a.file})")
                data = json.loads(Path(a.file).read_text(encoding="utf-8"))
                items = data if isinstance(data, list) else [data]
                cols_ok = {r["name"] for r in lib.db.execute(f"PRAGMA table_info({table})")}
                for it in items:
                    bad = [k for k in it if k not in cols_ok]
                    if bad:
                        sys.exit(f"unknown {cmd} fields: {bad}. Allowed: {sorted(cols_ok - {'id'})}")
                    it = {k: as_text(v) if k not in ("evidence", "ref_codes", "pattern_ids") else
                          (",".join(map(str, v)) if isinstance(v, list) else v) for k, v in it.items()}
                    it.setdefault("created_at", now())
                    if table == "patterns":
                        it.setdefault("updated_at", now())
                    cols = ", ".join(it)
                    key = "name" if table == "patterns" else "title"
                    upd = ", ".join(f"{k}=excluded.{k}" for k in it if k not in (key, "created_at"))
                    lib.db.execute(f"INSERT INTO {table}({cols}) VALUES({', '.join('?' * len(it))}) "
                                   f"ON CONFLICT({key}) DO UPDATE SET {upd}", tuple(it.values()))
                print(f"{len(items)} {table} saved")
            else:
                q = f"SELECT * FROM {table}" + (" WHERE niche=?" if a.niche else "")
                for r in lib.db.execute(q, (a.niche,) if a.niche else ()):
                    print(json.dumps(dict(r), ensure_ascii=False))
        elif cmd == "search":
            sql = ("SELECT p.* FROM posts_fts f JOIN posts p ON p.shortcode=f.shortcode WHERE posts_fts MATCH ? ")
            args = [a.query]
            for col, val in (("p.niche", a.niche), ("p.format", a.format), ("p.username", a.creator)):
                if val:
                    sql += f"AND {col}=? "
                    args.append(val)
            sql += "ORDER BY bm25(posts_fts) LIMIT ?"
            args.append(a.limit * 3)
            try:
                rows = lib.enriched(lib.db.execute(sql, args).fetchall())
            except sqlite3.OperationalError:  # FTS syntax error: retry as a quoted phrase
                args[0] = '"' + a.query.replace('"', "") + '"'
                rows = lib.enriched(lib.db.execute(sql, args).fetchall())
            if a.min_views:
                rows = [r for r in rows if (r.get("views") or 0) >= a.min_views]
            if a.level:
                rows = [r for r in rows if LEVEL_RANK.get(r.get("analysis_level"), 0) >= LEVEL_RANK.get(a.level, 0)]
            rows = rows[: a.limit]
            print(f"{len(rows)} result(s) for: {a.query}")
            for r in rows:
                print(one_line(r))
        elif cmd == "show":
            show(lib, code_of(a.code))
        elif cmd == "top":
            sql, args = "SELECT * FROM posts WHERE 1=1 ", []
            for col, val in (("niche", a.niche), ("format", a.format), ("username", a.creator.lstrip("@") if a.creator else None)):
                if val:
                    sql += f"AND {col}=? "
                    args.append(val)
            rows = lib.enriched(lib.db.execute(sql, args).fetchall())
            if a.days:
                rows = [r for r in rows if r.get("age_days") is not None and r["age_days"] <= a.days]
            if a.new_since:
                rows = [r for r in rows if (r.get("first_seen") or "") >= a.new_since]
            key = {"views": "views", "outlier": "outlier_x", "likes": "likes", "comments": "comments", "er": "er_views_pct"}[a.by]
            rows = sorted([r for r in rows if r.get(key) is not None], key=lambda r: r[key], reverse=True)[: a.limit]
            print(f"top {len(rows)} by {a.by}" + (" (er = (likes+comments)/views, derived)" if a.by == "er" else ""))
            for r in rows:
                print(one_line(r))
        elif cmd == "has":
            codes = codes_from(a.codes, a.from_file)
            if not codes:
                sys.exit("give one or more shortcodes/URLs, or --from FILE")
            new = 0
            for code in codes:
                p = lib.db.execute("SELECT * FROM posts WHERE shortcode=?", (code,)).fetchone()
                if not p:
                    new += 1
                    print(f"{code}: NEW")
                    continue
                d = lib.enriched([p])[0]
                ann = "yes" if (p["why_it_works"] or p["takeaways"] or p["replicable_strategy"]) else "no"
                sl = f"  slides transcribed {d.get('slides_transcribed')}/{p['slide_count']}" if p["slide_count"] else ""
                print(f"{code}: IN LIBRARY  @{p['username']}  {p['format']}  level={p['analysis_level']}  annotated={ann}{sl}  "
                      f"{lib.freshness(code, a.stale_days)}  evidence={p['evidence_dir'] or '-'}")
            if len(codes) > 1:
                print(f"-- {len(codes)} checked: {new} new, {len(codes) - new} already in the library")
        elif cmd == "creators":
            q = ("SELECT c.*, (SELECT COUNT(*) FROM posts p WHERE p.username=c.username) AS n FROM creators c"
                 + (" WHERE c.niche=? OR EXISTS (SELECT 1 FROM posts p WHERE p.username=c.username AND p.niche=?)" if a.niche else "")
                 + " ORDER BY followers DESC NULLS LAST")
            for c in lib.db.execute(q, (a.niche, a.niche) if a.niche else ()):
                med, when = lib.creator_median(c["username"])
                print(f"@{c['username']:<26} followers {fmt_n(c['followers']) or '-':>10}  posts in lib {c['n']:>3}  grid median views {fmt_n(int(med)) if med else '-':>8} ({when or '-'})  {c['niche'] or ''}")
        elif cmd == "creator-report":
            u = a.username.lstrip("@")
            c = lib.db.execute("SELECT * FROM creators WHERE username=?", (u,)).fetchone()
            if not c:
                sys.exit(f"@{u}: not in the library")
            rows = lib.enriched(lib.db.execute("SELECT * FROM posts WHERE username=?", (u,)).fetchall())
            print(f"# @{u} ({c['display_name'] or ''})  followers {fmt_n(c['followers'])}  posts {fmt_n(c['posts_count'])}")
            for k in ("niche", "positioning", "audience", "pillars", "posting_pattern", "strengths", "gaps", "notes"):
                if c[k]:
                    print(f"- {k}: {c[k]}")
            snaps = lib.db.execute("SELECT * FROM creator_snapshots WHERE username=? ORDER BY captured_at", (u,)).fetchall()
            if snaps:
                print("\n## snapshots")
                for s in snaps:
                    print(f"{s['captured_at'][:16]}  followers {fmt_n(s['followers']) or '-'}  grid reels {s['grid_reels'] or '-'}  median views {fmt_n(int(s['grid_median_views'])) if s['grid_median_views'] else '-'}  ({s['source']})")
            fm = {}
            for r in rows:
                fm[r.get("format") or "?"] = fm.get(r.get("format") or "?", 0) + 1
            print(f"\n## in library: {len(rows)} posts  {fm}")
            dated = sorted([r for r in rows if r.get("published")], key=lambda r: r["published"])
            if len(dated) >= 3:
                ds = [datetime.strptime(r["published"], "%Y-%m-%d") for r in dated]
                gaps = [(b - a_).days for a_, b in zip(ds, ds[1:])]
                recent = [r for r in dated if (r.get("age_days") or 9999) <= 30]
                print(f"cadence: {len(dated)} dated posts {dated[0]['published']} → {dated[-1]['published']}, median gap {statistics.median(gaps)} d; "
                      f"{len(recent)} in the last 30 days")
            vr = sorted([r for r in rows if r.get("views") and r.get("published")], key=lambda r: r["published"])
            if len(vr) >= 6:
                half = len(vr) // 2
                old, new = statistics.median(r["views"] for r in vr[:half]), statistics.median(r["views"] for r in vr[half:])
                print(f"median views, older half {fmt_n(int(old))} vs newer half {fmt_n(int(new))} ({'+' if new >= old else ''}{round(100 * (new - old) / old)}%)")
            unwatched = [r for r in rows if r.get("analysis_level") == "metadata" and (r.get("outlier_x") or 0) >= 3]
            if unwatched:
                print(f"watch queue (≥3x, not watched): " + ", ".join(f"{r['shortcode']} {r['outlier_x']}x" for r in
                                                                     sorted(unwatched, key=lambda r: -r["outlier_x"])))
            print("\n## top posts")
            for r in sorted(rows, key=lambda r: (r.get("views") or 0, r.get("likes") or 0), reverse=True)[:10]:
                print(one_line(r))
        elif cmd == "matrix":
            cells = matrix(lib, a.niche, a.by, a.level)
            q = ("SELECT COUNT(DISTINCT username) FROM posts WHERE (hook_type IS NOT NULL OR tags IS NOT NULL OR pillar IS NOT NULL)"
                 + (" AND niche=?" if a.niche else ""))
            n_creators = lib.db.execute(q, (a.niche,) if a.niche else ()).fetchone()[0]
            print(f"{a.by} x format{' in ' + a.niche if a.niche else ''}: {len(cells)} cells (sorted by median outlier); "
                  f"{n_creators} creator(s) with annotated posts. Re-uploads are counted with their original.")
            if n_creators < 3:
                print("WARNING: fewer than 3 annotated creators in this niche, so 'few creators' cells reflect missing "
                      "annotation, not real gaps. Annotate more creators before calling anything a gap.")
            else:
                print("Gaps = cells with median outlier ≥3 used by ≤1 creator, or formats nobody uses for a winning value.")
            for c in cells:
                print(f"{c['value'][:44]:<44} {c['format']:<8} posts {c['posts']:>3}  creators {c['creators']:>2}  "
                      f"median outlier {str(c['median_outlier'] or '-'):>6}  median views {fmt_n(c['median_views']) or '-':>9}  {','.join(c['codes'])}")
        elif cmd == "stats":
            q = lambda s: lib.db.execute(s).fetchone()[0]
            print(f"db: {lib.path}")
            print(f"posts {q('SELECT COUNT(*) FROM posts')}  creators {q('SELECT COUNT(*) FROM creators')}  metric snapshots "
                  f"{q('SELECT COUNT(*) FROM metrics')}  slides {q('SELECT COUNT(*) FROM slides')}  comments {q('SELECT COUNT(*) FROM comments')}  "
                  f"patterns {q('SELECT COUNT(*) FROM patterns')}  ideas {q('SELECT COUNT(*) FROM ideas')}")
            for r in lib.db.execute("SELECT format, analysis_level, COUNT(*) n FROM posts GROUP BY 1,2 ORDER BY 1,2"):
                print(f"  {r['format'] or '?':<9} {r['analysis_level']:<9} {r['n']}")
            print(f"  annotated (why/takeaways/strategy written): "
                  f"{q('SELECT COUNT(*) FROM posts WHERE why_it_works IS NOT NULL OR takeaways IS NOT NULL OR replicable_strategy IS NOT NULL')}"
                  f"  ·  with a hook: {q('SELECT COUNT(*) FROM posts WHERE hook_spoken IS NOT NULL OR hook_onscreen IS NOT NULL')}"
                  f"  ·  creators with niche: {q('SELECT COUNT(*) FROM creators WHERE niche IS NOT NULL')}")
        elif cmd == "export":
            md = Path(a.md) if a.md else lib.root / "LIBRARY.md"
            export(lib, md, Path(a.json) if a.json else None)
    finally:
        lib.db.commit()
        lib.db.close()


if __name__ == "__main__":
    main()
