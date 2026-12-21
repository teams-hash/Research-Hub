# Research Hub

Claude Code plugin marketplace with one plugin, **ig-research**:

- **Research dashboard**: the dark "Screening room", one per client. Add creators, scan their Reels,
  see outliers, play and download videos, read captions, and have Claude write scripts from a video.
- **Instagram viral researcher**: find and analyse Reels, carousels and creators, logged out, read only.

Windows only for now.

## Install (once per person)

1. Install these if you don't have them:
   - Python 3.10 or newer from python.org (tick "Add python.exe to PATH")
   - Node.js LTS: `winget install OpenJS.NodeJS.LTS`
   - ffmpeg: `winget install Gyan.FFmpeg`
   - Git: `winget install Git.Git`
2. This repo is private, so git on your computer must be signed in to GitHub with an account that has access.
   The easiest way: `winget install GitHub.cli`, then `gh auth login` and `gh auth setup-git`.
3. Add the marketplace and install the plugin. In a Claude Code session type:
   ```
   /plugin marketplace add teams-hash/Research-Hub
   /plugin install ig-research@research-hub
   ```
   Or in a terminal: `claude plugin marketplace add teams-hash/Research-Hub` then
   `claude plugin install ig-research@research-hub`.
   In the desktop app you can then also find it under **+ → Plugins**.
4. Restart the session (or run `/reload-plugins`) and say **"open the research dashboard"**.
   The first time, Claude sets up the Python tools (a few minutes) and tells you if anything is missing.

## Where things are kept

- Python tools: `%USERPROFILE%\.claude\ig-research\.venv` (survives plugin updates).
- Clients and their research: `Desktop\CLIENT RESEARCH`. To share clients with the team, point every computer at the
  same synced folder by setting the `IG_RESEARCH_ROOT` environment variable to it.
- The team's Script Writing SOP: Claude asks for its location once and remembers it in
  `%USERPROFILE%\.claude\ig-research\sop.txt`.

## Updates

When a new version is pushed (with a higher `version` in `plugins/ig-research/.claude-plugin/plugin.json`), run
`/plugin marketplace update research-hub`, then update **ig-research** in `/plugin`, then `/reload-plugins`.
