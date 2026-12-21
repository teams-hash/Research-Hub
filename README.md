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
2. Add the marketplace and install the plugin. In a Claude Code session type:
   ```
   /plugin marketplace add teams-hash/Research-Hub
   /plugin install ig-research@research-hub
   ```
   Or in a terminal: `claude plugin marketplace add teams-hash/Research-Hub` then
   `claude plugin install ig-research@research-hub`.
   In the desktop app you can then also find it under **+ → Plugins**.
3. Restart the session (or run `/reload-plugins`) and say **"open the research dashboard"**.
   The first time, Claude sets up the Python tools (a few minutes) and tells you if anything is missing.

## Brand & voice

Each client has a **Brand & voice** tab. Drop in PDFs or Word files about the client (business, story, takes, offer,
how they talk) or type it in the box. Claude reads all of it before writing any script, so scripts come out in that
voice. Files are kept in the client's folder under `BRAND`.

## Browsing Instagram with your own account (optional)

By default Claude browses Instagram logged out. On the dashboard's client picker, **How Claude browses Instagram**
switches to **With my account**: press **Sign in to Instagram**, and Claude opens a separate Edge window where you
sign in yourself (Claude never sees your password). That window keeps you signed in between sessions, and Claude
then sees longer Reels grids, more view counts and comments.

Claude only looks: it never likes, follows, comments or messages, goes slowly, and stops if Instagram shows any
warning. Instagram can still limit accounts that browse automatically, so use a spare account, not your main one or
a client's. Video downloads and transcripts always stay logged out.

## Where things are kept

- Python tools: `%USERPROFILE%\.claude\ig-research\.venv` (survives plugin updates).
- Clients and their research: `Desktop\CLIENT RESEARCH`. To share clients with the team, point every computer at the
  same synced folder by setting the `IG_RESEARCH_ROOT` environment variable to it.
- The team's Script Writing SOP: Claude asks for its location once and remembers it in
  `%USERPROFILE%\.claude\ig-research\sop.txt`.

## Updates

When a new version is pushed (with a higher `version` in `plugins/ig-research/.claude-plugin/plugin.json`), run
`/plugin marketplace update research-hub`, then update **ig-research** in `/plugin`, then `/reload-plugins`.
