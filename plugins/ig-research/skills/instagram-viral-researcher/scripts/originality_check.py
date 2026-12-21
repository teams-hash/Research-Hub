"""Flag word sequences a script shares with its reference transcripts and captions.

Usage:
  python originality_check.py scripts.md --refs ig-research/videos/<code> annotations/<carousel>.json [...] [--metrics metrics.json] [-n 6]
Each --refs folder contributes transcript.json and meta.json (caption); an annotation .json contributes its
carousel slide text, hooks and CTA; --metrics adds every caption in it.
Exit code 1 if any shared n-gram is found. Rewrite those lines, then run again.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9$%']+", text.lower().replace("’", "'"))


def ngrams(tokens: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script")
    ap.add_argument("--refs", nargs="*", default=[])
    ap.add_argument("--metrics")
    ap.add_argument("-n", type=int, default=6)
    args = ap.parse_args()

    # Only check what will be spoken or shown: drop the REFERENCE VIDEOS sections, which quote hooks on purpose.
    text = Path(args.script).read_text(encoding="utf-8")
    text = re.sub(r"### REFERENCE VIDEOS.*?(?=### SCRIPT\b)", "", text, flags=re.S)
    text = re.sub(r"### REFERENCES.*?(?=### DESIGN SYSTEM\b)", "", text, flags=re.S)  # carousel template
    mine = ngrams(words(text), args.n)

    sources: dict[str, str] = {}
    for d in map(Path, args.refs):
        if d.is_file() and d.suffix == ".json":  # annotation file: carousel slide text (+ hooks)
            ann = json.loads(d.read_text(encoding="utf-8"))
            txt = " ".join(s.get("text") or "" for s in ann.get("slides", []))
            txt += " " + " ".join(str(ann.get(k) or "") for k in ("hook_spoken", "hook_onscreen", "cta"))
            sources[f"{d.stem} slides/annotation"] = txt
            continue
        if (d / "transcript.json").exists():
            tr = json.loads((d / "transcript.json").read_text(encoding="utf-8"))
            sources[f"{d.name} transcript"] = " ".join(s["text"] for s in tr.get("segments", []))
        if (d / "meta.json").exists():
            sources[f"{d.name} caption"] = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("description", "")
    if args.metrics:
        for r in json.loads(Path(args.metrics).read_text(encoding="utf-8")).get("reels", []):
            if r.get("caption"):
                sources[f"{r['shortcode']} caption"] = r["caption"]

    hits = 0
    for name, src in sources.items():
        shared = mine & ngrams(words(src), args.n)
        for g in sorted(shared):
            hits += 1
            print(f"SHARED with {name}: \"{' '.join(g)}\"")
    print(f"checked {len(sources)} reference texts, {args.n}-word overlap: {hits} hit(s)")
    sys.exit(1 if hits else 0)


if __name__ == "__main__":
    main()
