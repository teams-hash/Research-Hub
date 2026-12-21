"""Watch a queue of Reels with the skill's analyze_video.py and stream progress to the dashboard.

Usage (run with the skill venv python, from the client's folder):
  python ig-research/dashboard/analyze_queue.py CODE[:quick] CODE ... [--sleep 4]
"""
import json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dash  # noqa: E402

ROOT = os.path.dirname(HERE)                       # ig-research
def _researcher():
    # written by server.py next to this file; points at the instagram-viral-researcher skill wherever it is installed
    try:
        with open(os.path.join(HERE, "tools.json"), encoding="utf-8") as fh:
            p = json.load(fh).get("researcher")
        if p and os.path.isdir(p):
            return p
    except (OSError, ValueError):
        pass
    return os.path.join(os.path.expanduser("~"), ".claude", "skills", "instagram-viral-researcher")


SK = _researcher()
ANALYZE = os.path.join(SK, "scripts", "analyze_video.py")


def set_reel(code, **kw):
    def f(s):
        r = s["reels"].setdefault(code, {"code": code, "status": "found"})
        r.update({k: v for k, v in kw.items() if v is not None})
        if "status" in kw:
            dash.log(s, f"{code} (@{r.get('creator', '?')}) → {kw['status']}", "good" if kw["status"] == "analyzed" else "info")
    dash.update(f)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sleep = 4.0
    if "--sleep" in sys.argv:
        sleep = float(sys.argv[sys.argv.index("--sleep") + 1])
    fails = 0
    for i, item in enumerate(args, 1):
        code, _, mode = item.partition(":")
        out = os.path.join(ROOT, "videos", code)
        dash.update(lambda s: s.__setitem__("phase", f"Watching outlier {i}/{len(args)}: {code}" + (" (hook pass)" if mode == "quick" else " (full breakdown)")))
        set_reel(code, status="downloading")
        cmd = [sys.executable, ANALYZE, f"https://www.instagram.com/reel/{code}/", "--out", out]
        if mode == "quick":
            cmd.append("--quick")
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True, encoding="utf-8", errors="replace")
        switched = False
        tail = []
        for line in p.stdout:
            tail = (tail + [line.rstrip()])[-8:]
            low = line.lower()
            if not switched and any(k in low for k in ("frame", "cut", "transcrib", "whisper", "scene")):
                set_reel(code, status="analyzing")
                switched = True
        p.wait()
        aj = os.path.join(out, "analysis.json")
        if p.returncode == 0 and os.path.exists(aj):
            fails = 0
            with open(aj, encoding="utf-8") as f:
                a = json.load(f)
            hook = (a.get("hook_words_0_3s") or a.get("opening_line") or "").strip()
            frames = sorted(os.listdir(os.path.join(out, "frames"))) if os.path.isdir(os.path.join(out, "frames")) else []
            pick = next((fr for fr in frames if "_001.0s" in fr), frames[1] if len(frames) > 1 else (frames[0] if frames else None))
            set_reel(code, status="analyzed", hook=hook[:160] or None,
                     frame=f"videos/{code}/frames/{pick}" if pick else None,
                     note=f"{a.get('duration_s')}s · {a.get('words_per_minute')} wpm · {a.get('cuts_detected')} cuts")
        else:
            fails += 1
            msg = " / ".join(t for t in tail if t)[-160:]
            set_reel(code, status="unavailable", note=msg)
            if fails >= 3:
                dash.update(lambda s: dash.log(s, "3 downloads failed in a row: stopping (possible rate limit)", "warn"))
                break
        time.sleep(sleep)
    dash.update(lambda s: (s.__setitem__("phase", "Outliers watched: reading the evidence"), dash.log(s, "Watch queue finished", "phase")))


if __name__ == "__main__":
    main()
