#!/usr/bin/env bash
# (Re)build the skill's private Python environment and check external tools. Mac (and Linux).
# Windows uses setup.ps1 instead.
# Usage: bash "<skill folder>/scripts/setup.sh"
# The venv lives in ~/.claude/ig-research/.venv so plugin updates don't wipe it.
set -euo pipefail
SKILL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOME2="${IG_RESEARCH_HOME:-$HOME/.claude/ig-research}"
VENV="$HOME2/.venv"
mkdir -p "$HOME2"

# Apps started from the Dock don't always see Homebrew; add its usual places for this script.
for d in /opt/homebrew/bin /usr/local/bin; do
  if [ -d "$d" ]; then case ":$PATH:" in *":$d:"*) ;; *) PATH="$d:$PATH" ;; esac; fi
done
export PATH

venv_python() {
  if [ -x "$VENV/bin/python" ]; then echo "$VENV/bin/python"; else echo "$VENV/Scripts/python.exe"; fi
}

# A Python 3.10 or newer (the Mac's own python3 is often 3.9, too old).
PYBASE=""
for c in python3.12 python3.13 python3.11 python3.10 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    PYBASE="$(command -v "$c")"
    break
  fi
done

PY="$(venv_python)"
# A venv breaks when Homebrew upgrades or removes the Python it was made from: make it again then.
if [ -e "$VENV" ] && ! "$PY" -c 'import sys' >/dev/null 2>&1; then
  echo "note    the Python tools were made with a Python that is gone; making them again"
  rm -rf "$VENV"
fi
if [ ! -e "$VENV" ]; then
  if [ -z "$PYBASE" ]; then
    echo "MISSING Python 3.10 or newer. Mac: brew install python@3.12  (or the installer from python.org), then run this again." >&2
    exit 1
  fi
  "$PYBASE" -m venv "$VENV"
fi
PY="$(venv_python)"

"$PY" -m pip install --upgrade pip -q
"$PY" -m pip install -q -r "$SKILL/requirements.txt"
"$PY" -m pip install -q -U yt-dlp certifi   # Instagram extractor changes often

# python.org's Mac Python ships without HTTPS certificates until "Install Certificates" is run.
# If HTTPS fails for that reason, point this venv (only) at certifi's certificates.
cert_check() {
  "$PY" - <<'EOF'
import ssl, sys, urllib.request
try:
    urllib.request.urlopen("https://pypi.org/simple/", timeout=20).close()
except Exception as e:
    sys.exit(2 if isinstance(getattr(e, "reason", e), ssl.SSLCertVerificationError) else 3)
EOF
}
rc=0; cert_check || rc=$?
if [ "$rc" -eq 2 ]; then
  SITE="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
  echo "import os, certifi; os.environ.setdefault('SSL_CERT_FILE', certifi.where())" > "$SITE/ig_research_certs.pth"
  rc=0; cert_check || rc=$?
fi
case "$rc" in
  0) echo "ok      HTTPS certificates" ;;
  2) echo "MISSING HTTPS certificates   (python.org Python: open /Applications/Python 3.x/Install Certificates.command)" ;;
  *) echo "note    could not reach pypi.org to test HTTPS" ;;
esac

hint() {
  case "$1" in
    ffmpeg|ffprobe) echo "brew install ffmpeg" ;;
    *) echo "brew install node" ;;
  esac
}
for t in ffmpeg ffprobe node npx; do
  if command -v "$t" >/dev/null 2>&1; then echo "ok      $t"; else echo "MISSING $t   ($(hint "$t"))"; fi
done
if command -v node >/dev/null 2>&1 && ! node -e 'process.exit(+process.versions.node.split(".")[0] >= 18 ? 0 : 1)'; then
  echo "MISSING Node.js 18 or newer (found $(node -v))   (brew upgrade node)"
fi

# Claude's own Instagram browser (plugin's Playwright servers) uses Google Chrome, or Microsoft Edge.
if [ "$(uname -s)" = "Darwin" ]; then
  if [ -d "/Applications/Google Chrome.app" ] || [ -d "$HOME/Applications/Google Chrome.app" ]; then
    echo "ok      Google Chrome (Claude's Instagram browser uses its own separate profile)"
  elif [ -d "/Applications/Microsoft Edge.app" ] || [ -d "$HOME/Applications/Microsoft Edge.app" ]; then
    echo "ok      Microsoft Edge (Claude's Instagram browser uses its own separate profile)"
  else
    echo "MISSING Google Chrome   (install it from google.com/chrome; Claude's Instagram browser needs it)"
  fi
fi

"$PY" -c "import yt_dlp, faster_whisper; print('ok      yt-dlp', yt_dlp.version.__version__); print('ok      faster-whisper', faster_whisper.__version__)"
echo "ok      Python tools in $VENV"
echo "The plugin brings its own Playwright browser tools (needs node/npx)."
