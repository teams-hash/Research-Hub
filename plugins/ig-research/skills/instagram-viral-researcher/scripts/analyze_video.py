"""Turn a short video (local file or public Instagram/other URL) into evidence Claude can inspect.

Produces, in --out (default ./ig-research/videos/<id>/):
  video.mp4 / meta.json      downloaded file + public metadata (URLs only; yt-dlp, no login)
  frames/f_###_<t>s.jpg      timestamped stills: dense in the first 3 s, one per detected cut, plus fill
  sheet_##.jpg               4x3 contact sheets of those stills, timestamp burned in
  transcript.txt / .json     faster-whisper transcript with segment and word timestamps
  analysis.json / report.md  duration, cuts, shot length, pace, speech rate, hook words, audio cues

Claude cannot hear audio or watch motion: it reads the stills and transcript. Music/SFX
lines in the report are heuristics from loudness and speech timing, labeled as such.

Usage:
  python analyze_video.py <file-or-url> [--out DIR] [--model small] [--language en]
                          [--max-frames 36] [--scene 0.30] [--quick] [--no-transcript]
  --quick   hook-only pass: first 4 s of stills, transcript of the first 20 s
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def ts_label(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}"


# ----------------------------------------------------------------------------- input


def fetch_url(url: str, out: Path) -> tuple[Path, dict]:
    import yt_dlp

    opts = {
        "outtmpl": str(out / "video.%(ext)s"),
        "format": "bv*[height<=1920]+ba/b",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    path = next((p for p in out.glob("video.*") if p.suffix in (".mp4", ".mkv", ".webm", ".mov")), None)
    if not path:
        raise RuntimeError("download finished but no video file was written")
    keep = ("id", "webpage_url", "uploader", "channel", "uploader_id", "upload_date", "timestamp",
            "like_count", "comment_count", "view_count", "duration", "description", "track", "artist")
    meta = {k: info.get(k) for k in keep if info.get(k) is not None}
    return path, meta


def probe(path: Path) -> dict:
    p = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    data = json.loads(p.stdout or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = str((v.get("tags") or {}).get("rotate") or "")
    for sd in v.get("side_data_list") or []:
        rot = str(sd.get("rotation", rot))
    if rot in ("90", "-90", "270", "-270"):
        w, h = h, w
    return {
        "duration": float(data.get("format", {}).get("duration") or v.get("duration") or 0),
        "width": w,
        "height": h,
        "fps": round(fps, 2),
        "has_audio": a is not None,
    }


# ---------------------------------------------------------------------------- visual


def detect_cuts(path: Path, threshold: float) -> list[float]:
    p = run(["ffmpeg", "-hide_banner", "-i", str(path), "-an", "-vf",
             f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"])
    return sorted({round(float(t), 2) for t in re.findall(r"pts_time:([\d.]+)", p.stderr)})


def plan_frames(duration: float, cuts: list[float], max_frames: int, quick: bool) -> list[tuple[float, str]]:
    end = max(duration - 0.05, 0)
    hook = [t / 2 for t in range(0, 9 if quick else 7)]  # 0.0 .. 3.0 (4.0 in quick)
    planned = [(min(t, end), "hook") for t in hook]
    if not quick:
        planned += [(min(c + 0.12, end), "cut") for c in cuts if c > 3.0]
        budget = max_frames - len(planned)
        if budget > 0:
            step = max(duration / max(budget, 1), 1.0)
            t = 3.0 + step
            while t < end:
                planned.append((t, "fill"))
                t += step
        planned.append((end, "end"))
    planned.sort()
    kept: list[tuple[float, str]] = []
    for t, why in planned:
        if kept and t - kept[-1][0] < 0.35 and why != "hook":
            continue
        kept.append((t, why))
    if len(kept) > max_frames:  # keep every hook frame, thin the rest evenly
        hooks = [k for k in kept if k[1] == "hook"]
        rest = [k for k in kept if k[1] != "hook"]
        n = max_frames - len(hooks)
        rest = [rest[round(i * (len(rest) - 1) / max(n - 1, 1))] for i in range(n)] if n > 0 else []
        kept = sorted(hooks + rest)
    return kept


def drawtext(label: str, font: str | None) -> str:
    if not font:
        return ""
    f = font.replace(":", r"\:")
    return (f",drawtext=fontfile='{f}':text='{label}':x=12:y=12:fontsize=h/22:"
            "fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=8")


def extract_frames(path: Path, plan: list[tuple[float, str]], frames_dir: Path, font: str | None) -> list[dict]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for i, (t, why) in enumerate(plan, 1):
        label = f"{t:05.1f}s {why}"
        name = f"f_{i:03d}_{t:05.1f}s.jpg"
        vf = "scale=-2:960" + drawtext(label.replace(":", ""), font)
        p = run(["ffmpeg", "-hide_banner", "-y", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                 "-vf", vf, "-q:v", "3", str(frames_dir / name)])
        if (frames_dir / name).exists():
            out.append({"file": f"frames/{name}", "t": round(t, 2), "why": why})
        elif p.returncode:
            print(f"frame at {t:.2f}s failed: {p.stderr.strip()[-200:]}", file=sys.stderr)
    return out


def contact_sheets(frames: list[dict], out: Path) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="igvr-") as tmp:
        for i, f in enumerate(frames):
            shutil.copy(out / f["file"], Path(tmp) / f"s_{i:03d}.jpg")
        run(["ffmpeg", "-hide_banner", "-y", "-i", str(Path(tmp) / "s_%03d.jpg"), "-vf",
             "scale=-2:480,tile=4x3:padding=6:margin=6:color=white", "-q:v", "3", str(out / "sheet_%02d.jpg")])
    return sorted(p.name for p in out.glob("sheet_*.jpg"))


# ----------------------------------------------------------------------------- audio


def extract_wav(path: Path, wav: Path, seconds: float | None) -> bool:
    cmd = ["ffmpeg", "-hide_banner", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000"]
    if seconds:
        cmd += ["-t", str(seconds)]
    run(cmd + [str(wav)])
    return wav.exists() and wav.stat().st_size > 1000


def transcribe(wav: Path, model_name: str, language: str | None) -> dict:
    import wave

    import numpy as np
    from faster_whisper import WhisperModel

    # Hand Whisper raw samples: its PyAV decoder breaks on newer PyAV releases.
    with wave.open(str(wav)) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = model.transcribe(audio, language=language, word_timestamps=True, vad_filter=True)
    segs, words = [], []
    for s in segments:
        segs.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()})
        for w in s.words or []:
            words.append({"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()})
    return {"language": info.language, "language_probability": round(info.language_probability, 2),
            "model": model_name, "segments": segs, "words": words}


def loudness(wav: Path) -> list[tuple[float, float]]:
    """Momentary loudness (LUFS) every 0.1 s from ffmpeg's ebur128 filter."""
    p = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav), "-af", "ebur128=framelog=verbose", "-f", "null", "-"])
    return [(float(t), float(m)) for t, m in re.findall(r"t:\s*([\d.]+)\s+TARGET:.*?M:\s*(-?[\d.]+)", p.stderr)]


def audio_cues(curve: list[tuple[float, float]], words: list[dict], cuts: list[float]) -> dict:
    if not curve:
        return {}
    def speaking(t: float) -> bool:
        return any(w["start"] - 0.15 <= t <= w["end"] + 0.15 for w in words)
    no_speech_sound, spans = [], []
    for t, m in curve:
        if m > -40 and not speaking(t):
            no_speech_sound.append(t)
    for t in no_speech_sound:  # merge 0.1 s ticks into spans >= 0.8 s
        if spans and t - spans[-1][1] <= 0.25:
            spans[-1][1] = t
        else:
            spans.append([t, t])
    spans = [(round(a, 1), round(b, 1)) for a, b in spans if b - a >= 0.8]
    spikes = []
    for i in range(10, len(curve)):
        t, m = curve[i]
        base = statistics.median(x[1] for x in curve[i - 10:i])
        if m - base >= 8 and m > -30 and (not spikes or t - spikes[-1] > 0.5):
            spikes.append(round(t, 1))
    on_cut = [s for s in spikes if any(abs(s - c) <= 0.25 for c in cuts)]
    levels = [m for _, m in curve if m > -70]
    return {
        "sound_without_speech_spans": spans,
        "loudness_spikes": spikes,
        "spikes_on_cuts": on_cut,
        "median_loudness_lufs": round(statistics.median(levels), 1) if levels else None,
        "note": "Heuristic. Sound without speech suggests music/SFX/ambience; spikes on cuts suggest whoosh/impact SFX. Claude did not hear the audio.",
    }


# ---------------------------------------------------------------------------- report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="local video path or public URL")
    ap.add_argument("--out", help="output folder")
    ap.add_argument("--model", default="small", help="faster-whisper model: tiny, base, small, medium, large-v3")
    ap.add_argument("--language", help="ISO code to force (default: auto-detect)")
    ap.add_argument("--max-frames", type=int, default=36)
    ap.add_argument("--scene", type=float, default=0.30, help="cut-detection threshold (lower = more cuts)")
    ap.add_argument("--quick", action="store_true", help="hook-only pass")
    ap.add_argument("--no-transcript", action="store_true")
    ap.add_argument("--refresh", action="store_true", help="re-download even if video.* + meta.json already exist")
    args = ap.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found on PATH")

    is_url = re.match(r"https?://", args.source) is not None
    if is_url:
        m = re.search(r"/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", args.source)
        slug = m.group(1) if m else re.sub(r"\W+", "_", args.source)[-40:]
    else:
        slug = Path(args.source).stem
    out = Path(args.out or Path.cwd() / "ig-research" / "videos" / slug).resolve()
    out.mkdir(parents=True, exist_ok=True)

    meta: dict = {}
    cached = next((p for p in out.glob("video.*") if p.suffix in (".mp4", ".mkv", ".webm", ".mov")), None)
    if is_url and cached and (out / "meta.json").exists() and not args.refresh:
        video = cached  # quick -> full upgrade or re-run: reuse the download (no Instagram request)
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        print(f"reusing downloaded {video.name} + meta.json (use --refresh to re-download)")
    elif is_url:
        try:
            video, meta = fetch_url(args.source, out)
        except Exception as exc:
            sys.exit(f"COULD NOT ACCESS VIDEO: {str(exc).splitlines()[0][:300]}\n"
                     "Do not describe this video's content; report it as not analyzed.")
        (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        video = Path(args.source).resolve()
        if not video.exists():
            sys.exit(f"file not found: {video}")

    info = probe(video)
    if not info["duration"]:
        sys.exit("ffprobe could not read a duration; the file is not a readable video")
    dur = info["duration"]

    cuts = [] if args.quick else detect_cuts(video, args.scene)
    font = next((f for f in FONT_CANDIDATES if os.path.exists(f)), None)
    frames_dir = out / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    for old in out.glob("sheet_*.jpg"):
        old.unlink()
    frames = extract_frames(video, plan_frames(dur, cuts, args.max_frames, args.quick), frames_dir, font)
    sheets = contact_sheets(frames, out)

    tr: dict = {"segments": [], "words": []}
    cues: dict = {}
    if info["has_audio"] and not args.no_transcript:
        with tempfile.TemporaryDirectory(prefix="igvr-a-") as tmp:
            wav = Path(tmp) / "a.wav"
            if extract_wav(video, wav, 20 if args.quick else None):
                tr = transcribe(wav, args.model, args.language)
                cues = audio_cues(loudness(wav), tr["words"], cuts)
        (out / "transcript.json").write_text(json.dumps(tr, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "transcript.txt").write_text(
            "\n".join(f"[{ts_label(s['start'])} - {ts_label(s['end'])}] {s['text']}" for s in tr["segments"]),
            encoding="utf-8")

    words = tr.get("words", [])
    spoken_span = (words[-1]["end"] - words[0]["start"]) if words else 0
    shots = [b - a for a, b in zip([0.0] + cuts, cuts + [dur])]
    stats = {
        "source": args.source,
        "file": str(video),
        "duration_s": round(dur, 2),
        "resolution": f"{info['width']}x{info['height']}",
        "aspect": "vertical" if info["height"] > info["width"] else "horizontal/square",
        "fps": info["fps"],
        "has_audio": info["has_audio"],
        "cuts_detected": None if args.quick else len(cuts),
        "cut_times": cuts,
        "cuts_in_first_3s": None if args.quick else sum(1 for c in cuts if c <= 3),
        "avg_shot_length_s": None if args.quick else round(statistics.mean(shots), 2),
        "cuts_per_10s": None if args.quick else round(len(cuts) / dur * 10, 2),
        "scene_threshold": args.scene,
        "language": tr.get("language"),
        "first_word_at_s": words[0]["start"] if words else None,
        "words": len(words),
        "words_per_minute": round(len(words) / spoken_span * 60) if spoken_span > 1 else None,
        "hook_words_0_3s": " ".join(w["word"] for w in words if w["start"] < 3.0),
        "opening_line": tr["segments"][0]["text"] if tr.get("segments") else None,
        "audio_cues": cues,
        "frames": frames,
        "contact_sheets": sheets,
        "quick": args.quick,
    }
    (out / "analysis.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    r = [f"# Video evidence: {slug}", "",
         f"- Source: {args.source}",
         f"- Duration {stats['duration_s']} s, {stats['resolution']} ({stats['aspect']}), {stats['fps']} fps, audio: {info['has_audio']}"]
    if meta:
        r.append(f"- Public metadata: @{meta.get('channel') or meta.get('uploader_id')} ({meta.get('uploader')}), "
                 f"date {meta.get('upload_date')}, likes {meta.get('like_count')}, comments {meta.get('comment_count')}, views {meta.get('view_count')}")
    if not args.quick:
        r.append(f"- Cuts detected: {len(cuts)} (threshold {args.scene}); {stats['cuts_in_first_3s']} in first 3 s; "
                 f"avg shot {stats['avg_shot_length_s']} s; {stats['cuts_per_10s']} cuts/10 s")
        r.append(f"- Cut times: {', '.join(ts_label(c) for c in cuts) or 'none'}")
    if words:
        r.append(f"- Speech: {stats['language']}, first word at {stats['first_word_at_s']} s, {len(words)} words, ~{stats['words_per_minute']} wpm")
        r.append(f"- Words in first 3 s: \"{stats['hook_words_0_3s']}\"")
    elif info["has_audio"] and not args.no_transcript:
        r.append("- Speech: none detected (music-only, text-on-screen or silent video)")
    if cues:
        r.append(f"- Sound without speech (heuristic music/SFX): {', '.join(f'{a}-{b}s' for a, b in cues['sound_without_speech_spans']) or 'none'}")
        r.append(f"- Loudness spikes (heuristic SFX/beat hits): {', '.join(map(str, cues['loudness_spikes'])) or 'none'}; on cuts: {', '.join(map(str, cues['spikes_on_cuts'])) or 'none'}")
    r += ["", "## Contact sheets (read these images)", *[f"- {s}" for s in sheets],
          "", "## Frames", *[f"- {f['t']:>6.2f}s  {f['why']:<5} {f['file']}" for f in frames]]
    if tr.get("segments"):
        r += ["", "## Transcript", *[f"[{ts_label(s['start'])}] {s['text']}" for s in tr["segments"]]]
    (out / "report.md").write_text("\n".join(r) + "\n", encoding="utf-8")
    print("\n".join(r))
    print(f"\nOUTPUT: {out}")


if __name__ == "__main__":
    main()
