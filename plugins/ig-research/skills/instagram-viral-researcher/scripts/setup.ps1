# (Re)build the skill's private Python environment and check external tools.
# Usage: powershell -ExecutionPolicy Bypass -File "<skill folder>\scripts\setup.ps1"
# The venv lives in ~\.claude\ig-research\.venv so plugin updates don't wipe it.
$ErrorActionPreference = 'Stop'
$skill = Split-Path -Parent $PSScriptRoot
$home2 = Join-Path $env:USERPROFILE '.claude\ig-research'
New-Item -ItemType Directory -Force $home2 | Out-Null
$venv = Join-Path $home2 '.venv'
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw 'Python 3.10+ is not installed. Install it from python.org (tick "Add to PATH") and run this again.' }
if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) { python -m venv $venv }
$py = Join-Path $venv 'Scripts\python.exe'
& $py -m pip install --upgrade pip -q
& $py -m pip install -q -r (Join-Path $skill 'requirements.txt')
& $py -m pip install -q -U yt-dlp   # Instagram extractor changes often
foreach ($t in 'ffmpeg', 'ffprobe', 'node', 'npx') {
    if (Get-Command $t -ErrorAction SilentlyContinue) { "ok      $t" } else { "MISSING $t   (ffmpeg: winget install Gyan.FFmpeg / node: winget install OpenJS.NodeJS.LTS)" }
}
& $py -c "import yt_dlp, faster_whisper; print('ok      yt-dlp', yt_dlp.version.__version__); print('ok      faster-whisper', faster_whisper.__version__)"
"ok      Python tools in $venv"
"The plugin brings its own logged-out Playwright browser (needs node/npx)."
