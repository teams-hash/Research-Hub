"""Capture EVERY slide of a public Instagram carousel (or single photo/video post), logged out.

Source: yt-dlp's Instagram extractor with process=False, which lists every carousel entry
(image AND video slides) without a login or cookies. One post request: the same extraction is
reused to download video slides.

Writes, in --out (default ./ig-research/posts/<shortcode>/):
  meta.json            post-level public metadata: creator, @username, date, likes, comments, caption,
                       slide_count, complete (true only if every slide's media was saved)
  slides/slide_NN.jpg  each slide's image file exactly as Instagram serves it (largest uncropped
                       candidate, NOT re-encoded); video slides: their cover image (or first frame)
  slides/slide_NN.mp4  video slides, plus slide_NN_tK.jpg stills at native resolution
  slides.json          slide list: n, id, type, file, width, height, video, duration, has_audio, extra_stills
  sheet_##.jpg         contact sheets (labels are burned into the sheet only, never into slide files)
  report.md            what was captured, what was not

Claude reads the slide images (every one, at full size) and writes the slide-by-slide text into
the research library (ig_library.py annotate). Nothing here guesses slide text.

Usage:
  python carousel_capture.py <post-url> [--out DIR] [--no-video] [--stills 3]
  --no-video  keep cover images only for video slides (capture is then marked complete: false)
Exit code 2 + "COULD NOT ACCESS POST" when Instagram withholds the post from logged-out viewers.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

CODE_RE = re.compile(r"instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]{6,})")
FONT_CANDIDATES = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
                   "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


class _Quiet:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def thumb_score(url: str) -> tuple[int, int]:
    """Rank Instagram image candidates: uncropped beats cropped, then larger beats smaller.
    The candidate whose stp= has no crop (c...) and no size (s/p WxH) is the original."""
    stp = re.search(r"[?&]stp=([^&]+)", url)
    stp = stp.group(1) if stp else ""
    cropped = bool(re.match(r"c\d", stp))
    size = re.search(r"_[sp](\d+)x(\d+)", stp)
    px = int(size.group(1)) * int(size.group(2)) if size else 10**9  # no size param = original
    return (0 if cropped else 1, px)


def probe(path: Path) -> dict:
    p = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    d = json.loads(p.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    return {"width": v.get("width"), "height": v.get("height"),
            "duration": round(float(d.get("format", {}).get("duration") or 0), 2) or None,
            "has_audio": a is not None}


def fetch(url: str, dest: Path, headers: dict) -> None:
    h = {k: v for k, v in (headers or {}).items() if k in ("User-Agent", "Referer", "Accept-Language")}
    h.setdefault("User-Agent", "Mozilla/5.0")
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def still(src: Path, dest: Path, t: float) -> None:
    """One native-resolution frame from a video slide (no scaling, no label)."""
    run(["ffmpeg", "-hide_banner", "-y", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-q:v", "2", str(dest)])


def contact_sheets(out: Path, slides: list[dict], total: int) -> list[str]:
    for old in out.glob("sheet_*.jpg"):
        old.unlink()
    files = [(s["n"], out / s["file"]) for s in slides if s.get("file")]
    if not files:
        return []
    font = next((f for f in FONT_CANDIDATES if os.path.exists(f)), None)
    with tempfile.TemporaryDirectory(prefix="igcar-") as tmp:
        for i, (n, f) in enumerate(files):
            vf = "scale=-2:1080"
            if font:
                ff = font.replace(":", r"\:")
                vf += (f",drawtext=fontfile='{ff}':text='slide {n}/{total}':x=14:y=14:fontsize=h/24:"
                       "fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=8")
            run(["ffmpeg", "-hide_banner", "-y", "-i", str(f), "-vf", vf, "-q:v", "3", str(Path(tmp) / f"s_{i:03d}.jpg")])
        run(["ffmpeg", "-hide_banner", "-y", "-i", str(Path(tmp) / "s_%03d.jpg"), "-vf",
             "scale=-2:540,tile=4x2:padding=6:margin=6:color=white", "-q:v", "3", str(out / "sheet_%02d.jpg")])
    return sorted(p.name for p in out.glob("sheet_*.jpg"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url")
    ap.add_argument("--out")
    ap.add_argument("--no-video", action="store_true", help="video slides: save the cover image only")
    ap.add_argument("--stills", type=int, default=3, help="stills per video slide (default 3)")
    args = ap.parse_args()

    m = CODE_RE.search(args.url)
    if not m:
        sys.exit("not an Instagram post URL")
    code = m.group(1)
    post_url = f"https://www.instagram.com/p/{code}/"
    out = Path(args.out or Path.cwd() / "ig-research" / "posts" / code).resolve()
    sdir = out / "slides"
    sdir.mkdir(parents=True, exist_ok=True)

    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "logger": _Quiet(),
            "format": "bv*+ba/b", "merge_output_format": "mp4",
            "outtmpl": str(sdir / "slide_%(playlist_index)02d.%(ext)s")}
    problems: list[str] = []
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            info = ydl.extract_info(post_url, download=False, process=False)
        except Exception as exc:
            print(f"COULD NOT ACCESS POST: {str(exc).splitlines()[0][:300]}\n"
                  "Do not describe this post's slides; report it as not analyzed.")
            sys.exit(2)
        is_playlist = info.get("_type") == "playlist"
        entries = list(info.get("entries") or [info])
        if is_playlist:
            info["entries"] = entries  # materialised once, reused for the video download below
        else:
            info["playlist_index"] = 1

        slides, video_idx = [], []
        for n, e in enumerate(entries, 1):
            is_video = bool(e.get("formats"))  # image slides carry thumbnails only
            row = {"n": n, "id": e.get("id"), "type": "video" if is_video else "image"}
            thumbs = [t["url"] for t in (e.get("thumbnails") or []) if t.get("url")]
            if not thumbs and e.get("thumbnail"):
                thumbs = [e["thumbnail"]]
            dest = sdir / f"slide_{n:02d}.jpg"
            if thumbs:
                try:
                    fetch(max(thumbs, key=thumb_score), dest, e.get("http_headers") or info.get("http_headers") or {})
                    d = probe(dest)
                    row.update(file=f"slides/{dest.name}", width=d["width"], height=d["height"])
                except Exception as exc:
                    problems.append(f"slide {n}: image download failed ({str(exc)[:120]})")
            if is_video:
                video_idx.append(n)
            slides.append(row)

        if video_idx and not args.no_video:
            try:
                if is_playlist:
                    ydl.params["playlist_items"] = ",".join(map(str, video_idx))
                ydl.process_ie_result(info, download=True)
            except Exception as exc:
                problems.append(f"video slides download failed ({str(exc).splitlines()[0][:160]})")

    for row in slides:
        if row["type"] != "video":
            continue
        vid = sdir / f"slide_{row['n']:02d}.mp4"
        if args.no_video or not vid.exists():
            if not args.no_video:
                problems.append(f"slide {row['n']}: video not downloaded (cover image only)")
            continue
        d = probe(vid)
        row.update(video=f"slides/{vid.name}", duration=d["duration"], has_audio=d["has_audio"],
                   video_width=d["width"], video_height=d["height"])
        dur = d["duration"] or 0
        extra = []
        for k in range(1, max(args.stills, 1)):
            t = dur * k / max(args.stills, 1)
            if t <= 0.3:
                continue
            name = f"slide_{row['n']:02d}_t{k}.jpg"
            still(vid, sdir / name, t)
            if (sdir / name).exists():
                extra.append(f"slides/{name}")
        if not row.get("file"):  # no cover image: use the first frame
            still(vid, sdir / f"slide_{row['n']:02d}.jpg", 0.1)
            row["file"] = f"slides/slide_{row['n']:02d}.jpg"
        row["extra_stills"] = extra

    def captured(s: dict) -> bool:
        return bool(s.get("file")) and (s["type"] == "image" or bool(s.get("video")))

    n_ok = sum(captured(s) for s in slides)
    complete = n_ok == len(entries)
    ts = info.get("timestamp")
    meta = {
        "shortcode": code,
        "url": post_url,
        "type": "carousel" if is_playlist else "single",
        "creator": info.get("uploader"),
        "username": info.get("channel") or info.get("uploader_id"),
        "date": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else None,
        "timestamp": ts,
        "likes": info.get("like_count"),
        "comments": info.get("comment_count"),
        "caption": (info.get("description") or "").strip(),
        "slide_count": len(entries),
        "slides_captured": n_ok,
        "complete": complete,
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "yt-dlp logged out (process=False), no cookies",
    }
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "slides.json").write_text(json.dumps(slides, ensure_ascii=False, indent=2), encoding="utf-8")
    sheets = contact_sheets(out, slides, len(entries))

    r = [f"# Carousel evidence: {code}", "",
         f"- Post: {post_url}",
         f"- @{meta['username']} ({meta['creator']}), published {meta['date']}, likes {meta['likes']}, comments {meta['comments']} (yt-dlp, logged out, {meta['collected_at']})",
         f"- Slides: {n_ok} of {len(entries)} fully captured "
         f"({sum(1 for s in slides if s['type'] == 'image')} image, {sum(1 for s in slides if s['type'] == 'video')} video)",
         f"- Complete: {'YES' if complete else 'NO - see problems' + (' (--no-video: video slides saved as covers only)' if args.no_video else '')}", ""]
    if problems:
        r += ["## Problems", *[f"- {p}" for p in problems], ""]
    r += ["## Contact sheets (labels only here)", *[f"- {s}" for s in sheets], "", "## Slides (original files)"]
    for s in slides:
        extra = (f", video {s.get('duration')} s {s.get('video_width')}x{s.get('video_height')}, audio {s.get('has_audio')}, "
                 f"stills {len(s.get('extra_stills', []))}") if s.get("video") else (" (video not saved)" if s["type"] == "video" else "")
        r.append(f"- {s['n']:>2}. {s['type']:<5} {s.get('file', 'NOT CAPTURED')} {s.get('width')}x{s.get('height')}{extra}")
    r += ["", "## Caption", meta["caption"] or "(none)"]
    (out / "report.md").write_text("\n".join(r) + "\n", encoding="utf-8")
    print("\n".join(r))
    print(f"\nOUTPUT: {out}")


if __name__ == "__main__":
    main()
