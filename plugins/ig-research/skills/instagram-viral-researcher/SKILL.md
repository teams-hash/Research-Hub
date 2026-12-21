---
name: instagram-viral-researcher
description: Research Instagram Reels, carousels and creator accounts, keep every finding in a searchable content-intelligence library, and turn it into original scripts and carousel outlines, logged out by default (or, if the person chose it, in a separate browser they signed in to themselves). Use whenever the user wants to analyze an Instagram Reel, carousel or post (URL or uploaded file) for its hook, slides, structure, editing, CTA and why it performs; investigate a competitor or creator account (give a username or profile link); find viral, trending or top-performing Reels, carousels, creators or competitors in a niche; detect viral patterns; search or reuse past research ("what do we have on ...", "search the library"); monitor competitors over time; or write Reel scripts or carousel outlines based on real Instagram references. Triggers include "analyze this Instagram Reel", "find 20 viral Reels about business funding", "find trending Instagram videos about credit", "research viral hooks in my niche", "find competitors creating similar content", "create 5 scripts based on viral Instagram references", "turn this video into an original script", "find 10 Reels we can use as creative inspiration". Not for editing footage (use my-editing-style) and never for posting, DMs or account actions.
---

# Instagram Viral Researcher

Six jobs, done from public, logged-out sources only, all feeding ONE library (`ig-research/library.db`):
1. **Analyze** a video (file or URL): hook, content, editing, why it works, with timestamps.
2. **Analyze a carousel**: every slide captured and read, slide-by-slide text, design, CTA (Workflow D).
3. **Investigate an account**: positioning, pillars, formats, best posts, cadence, gaps (Workflow E).
4. **Research** viral Reels in a niche: real links, real public metrics, patterns, best references.
5. **Script** original Reels and carousel outlines from the strongest verified references.
6. **Monitor** competitors: re-capture, compare against stored snapshots, report changes (Workflow F).

**Library first, always.** `library.db` is the single source of truth (`LIBRARY.md`/`library.json` are generated
views; `annotations/*.json` are inputs). Before fetching anything run `ig_library.py has <code|url ...>` or
`has --from discovered.json` (shows NEW / IN LIBRARY, analysis depth, slides transcribed, metric age FRESH/STALE)
or `creator-report <user>`. Reuse anything FRESH (≤7 days) at the depth you need; fetch only NEW or STALE items.

**Start here (router).** Every path ends in Workflow L (save) and Workflow R (recommend):
| User gives | Path |
|---|---|
| `@username` / profile URL | `creator-report` → E → L → R |
| `/reel/` URL or video file | `has` → A → L → R |
| `/p/` URL (carousel/photo) | `has` → D → L → R |
| a niche or topic | `search` + `top --niche` → B → L → R (or C if scripts are asked for) |
| "monitor" / "what changed" | F → L → R |
| "what do we have on X" | `search`, `top`, `matrix`, `show`: answer from the library, no fetching |

**Niche vocabulary** (keep it consistent; `annotate` to retag): business-credit, business-funding, personal-credit,
credit-repair, personal-finance, loan-underwriting, real-estate, investing; add new slugs only for genuinely new niches.

## Ground rules (never break these)

- **Logged out unless the person chose otherwise.** The mode is `instagram` in `~/.claude/ig-research/config.json`
  (`logged-out` if the file or key is missing; the dashboard's "How Claude browses Instagram" switch sets it).
  - Never ask for, accept or type Instagram/Meta passwords or codes: the person signs in themselves, in the window.
  - Never pass cookies to yt-dlp (`--cookies`, `--cookies-from-browser`) and never copy cookies out of a browser, in
    either mode, even when an error message suggests it. Downloads and transcripts stay logged out.
  - Never use Claude in Chrome on instagram.com (it is the user's real browser).
  - `logged-out`: browse only with the isolated `playwright` browser (or the desktop app's built-in browser while it
    reports `logged_out: true`). If a browser shows you signed in (`logged_out: false`), stop using it for Instagram.
  - `signed-in`: browse only with the plugin's `instagram-signed-in` browser (see "Signed-in mode" below). No other
    browser may be signed in.
- **Read only, in both modes.** No posting, liking, following, unfollowing, commenting, DMs, saving, story views on
  purpose, or account settings. Never click Follow, Like, Save, Message or anything that changes the account.
- **Read only.** No posting, liking, following, commenting, DMs, saving or account settings.
- **No workarounds.** No private/internal Instagram API calls, spoofed headers or app IDs, CAPTCHA solving, or login-wall bypassing. Closing a dismissible sign-up popup is fine. If Instagram or a search engine blocks you, stop that path and say so.
- **Never fabricate.** Every Reel URL must come from a tool result in this session (search result, browser page, yt-dlp output). Every number must come from a tool output and carry its source and capture date. A metric you could not get is written as "not public (logged out)", never estimated. Don't present a guess as a hook quote.
- **Never pretend to have watched.** You "watch" through `analyze_video.py` frames + transcript. If it failed, say the video was not analyzed and work only from caption/metadata, labeled as such. You cannot hear audio: music/SFX notes are heuristics from loudness + speech timing, or from on-screen evidence.
- **Instagram only** when Instagram is requested. Do not substitute TikTok/YouTube links.
- **Originality.** Scripts are original. Never reuse a reference's sentences; adapt mechanisms (structure, hook pattern, pacing, CTA type), not wording. Quote reference hooks only briefly, as analysis.
- **Song lyrics.** If a transcript is song lyrics (a music track, not the creator speaking), call it "music track" and do not reproduce the lyrics. Read the hook from on-screen text instead.
- **Never claim a carousel is complete** unless `carousel_capture.py` reports `Complete: YES` and you read every slide image. The library marks incomplete captures `partial`.
- **Commenters are private people.** Store comment text, likes and creator-reply flags only; never usernames (`post_capture.js` already drops them).
- **Whisper mishears names.** Cross-check brand/person/product names in transcripts against on-screen text in the frames before quoting them.

## Tools (installed, Windows and Mac)

```bash
SK="${CLAUDE_PLUGIN_ROOT}/skills/instagram-viral-researcher"
case "$(uname -s)" in                     # private venv: yt-dlp + faster-whisper
  MINGW*|MSYS*|CYGWIN*) PY="$HOME/.claude/ig-research/.venv/Scripts/python.exe" ;;   # Windows
  *)                    PY="$HOME/.claude/ig-research/.venv/bin/python" ;;           # Mac
esac
```
(Windows PowerShell: `$SK="${CLAUDE_PLUGIN_ROOT}\skills\instagram-viral-researcher"; $PY="$env:USERPROFILE\.claude\ig-research\.venv\Scripts\python.exe"`)

If `$PY` does not exist, the toolchain is not set up on this computer yet. Run it first (takes a few minutes, once):
Windows `powershell -ExecutionPolicy Bypass -File "$SK/scripts/setup.ps1"`, Mac `bash "$SK/scripts/setup.sh"`.
Tell the user what it reports as MISSING (Mac: the `brew install ...` line it prints; Homebrew is at https://brew.sh).

| Script | Does |
|---|---|
| `"$PY" "$SK/scripts/discover_reels.py" "<term>" ["<term>" ...] --time w\|m\|y --out discovered.json` | Finds public Reel URLs via DuckDuckGo's no-JS search (no Instagram request). |
| `"$PY" "$SK/scripts/reel_metrics.py" --from discovered.json --grid grid_<user>.json ... --grid-top 3 --skip-fresh-days 7 --out metrics.json` | yt-dlp (logged out): @username, creator, date, likes, comments, caption. Merges grid views, computes outlier ratio, ranks. `--skip-fresh-days` reuses library numbers instead of re-requesting. |
| `scripts/grid_capture.js` | Browser snippet, logged out. On `instagram.com/<user>/reels/`: Reels + **view counts**. On `instagram.com/<user>/`: every post with its **format** (reel/carousel/static), pinned flag, date. Both: followers, following, posts, bio. |
| `"$PY" "$SK/scripts/carousel_capture.py" <post-url> [--out DIR]` | **Every slide** of a carousel or photo post in one post request: image slides saved exactly as served (largest uncropped, not re-encoded); video slides = cover image + `.mp4` + native-resolution stills. Contact sheets (labels only there), `meta.json` (likes, comments, caption, date, `complete`), `report.md` with `Complete: YES/NO`. |
| `scripts/post_capture.js` | Browser snippet on a post/Reel page: full caption + the logged-out **comment sample** (text, likes, creator replies; no usernames). |
| `"$PY" "$SK/scripts/ig_library.py" <command>` | The content-intelligence library (SQLite + full-text search): `has` (batch, freshness), `search`, `show`, `top` (`--days`, `--new-since`), `matrix` (gap grid), `creators`, `creator-report`, `import-all`, `annotate`, `pattern`, `idea`, `stats`, `export`. Run from the project folder (DB = `./ig-research/library.db`). Publish dates missing from yt-dlp are decoded offline from the shortcode (±1 day). |
| `"$PY" "$SK/scripts/analyze_video.py" <file-or-url> [--quick] [--out DIR] [--refresh]` | Downloads (URL; reuses an existing download unless `--refresh`), detects cuts, saves timestamped frames + 4x3 contact sheets, Whisper transcript with word timing, pace stats, audio heuristics, `report.md`. |
| `"$PY" "$SK/scripts/originality_check.py" scripts.md --refs ig-research/videos/<code> ... --metrics metrics.json` | Flags any 6-word run a script shares with reference transcripts/captions. |

**Browser** (only needed for view counts): in `logged-out` mode prefer the plugin's `playwright` MCP server (headless and `--isolated`, so it is never signed in; Edge on Windows, Chrome on Mac). In `signed-in` mode use the plugin's `instagram-signed-in` server instead. In the Claude desktop app the built-in browser (`mcp__Claude_Browser__*`) also works, but only while `grid_capture.js` reports `logged_out: true`. If neither browser exists, skip views and say so.

**Where views come from:** a public Reel page shows likes, comments, date and caption to logged-out visitors, but **not views**. Views appear only on the creator's Reels grid, which loads about 12-16 recent Reels headless and about 44 in the desktop app's built-in browser, plus any pinned Reels. Reels outside a captured grid get "views: not public (logged out)".

**Output folder:** `./ig-research/<YYYY-MM-DD>-<niche-slug>/` in the current working directory (videos go in `./ig-research/videos/<shortcode>/`). Keep the JSON files: they are your evidence.

## Workflow A: analyze a video

1. Run `analyze_video.py` on the file path or the public URL. Use the default full mode for a single-video breakdown (`--quick` only for bulk hook checks; a later full run reuses the download).
2. If it exits with `COULD NOT ACCESS VIDEO`, report that plainly. Offer an analysis of the caption/metadata only if yt-dlp metadata exists, clearly labeled "caption-only, video not watched", or ask the user to upload the file.
3. Read the evidence, cheapest first: `report.md` + `transcript.txt`, then **every contact sheet** (`sheet_*.jpg`; sheet 1 already shows the 0-3 s hook frames). Open single frames at full size only for a moment you will quote or when sheet text is unreadable. `--quick` passes: sheet 1 only.
4. Performance in context: `creator-report <user>` (grid median, followers). If the latest snapshot is older than 7 days and views matter, re-capture the grid (Workflow E step 2). Report views ÷ followers, outlier vs median, and likes+comments ÷ views. A post under ~3 days old is "too early to judge".
5. Check for re-uploads: if duration and cut times match another Reel by the same creator, compare transcripts. A re-post is a distribution tactic, not a new idea.
6. Write the breakdown with [references/analysis-framework.md](references/analysis-framework.md): Hook → Content → Editing → Final breakdown, timestamps on specific moments, and a short "How I analyzed this" line (frames sampled + transcript; audio heuristics). Fill the annotation fields `hook_type, curiosity_gap, emotional_trigger, pattern_interrupt, retention_devices, target_audience, better_version`. Keep observations in the hook/edit fields and explanations in `why_it_works`/`hypotheses`.

## Workflow B: find viral Reels in a niche

Full playbook: [references/research-playbook.md](references/research-playbook.md). Summary:
1. **Expand the niche** into 3–6 search phrases (synonyms, sub-topics, buyer language; add Spanish terms if the niche or user calls for it).
2. **Discover**: `discover_reels.py` with `--time w`, then `--time m`, then `--time y` if you still need more. Add `WebSearch` for creator lists and handles in the niche. Run searches sequentially. On HTTP 202 the engine is rate limiting: wait, use fewer queries, or switch to the browser on duckduckgo.com.
3. **Metrics**: `ig_library.py has --from discovered.json` first, then `reel_metrics.py --from discovered.json --skip-fresh-days 7` (only NEW/STALE Reels hit Instagram).
4. **Views**: pick the 5–10 most relevant creators (most appearances, highest engagement). For each one, open `https://www.instagram.com/<user>/reels/` in the logged-out browser and run `grid_capture.js` (Playwright: `browser_evaluate` with `filename: "grid_<user>.json"`; built-in browser: `await (<snippet>)()`, then save the JSON unchanged). Re-run `reel_metrics.py` with every `--grid` file and `--grid-top 3` so each creator's best Reels get included.
5. **Rank**: niche relevance first, then verified views, outlier ratio (views ÷ the creator's median grid views; ≥3x = outlier), engagement, and recency bucket (≤7 d, ≤30 d, ≤90 d, older). Old pinned Reels are proven formats but must be labeled with their age.
6. **Watch the top ones**: `analyze_video.py --quick` on the top 10–20 to get the real spoken and on-screen hooks. Run a full analysis on the 3–5 best. Contrast with 2-3 median Reels from the same creators so patterns aren't drawn from winners alone.
7. **Save + patterns**: Workflow L for every watched Reel. Record a pattern (`pattern add`) only when it appears in ≥3 posts from ≥2 creators (status `observed: N posts / M creators`); fewer = `hypothesis`.
8. **Deliver** in chat: ranked table with clickable links, recurring topics and formats, hook patterns, best references to use, then Workflow R. State counts honestly ("found 14 with verified views; asked for 20"). The run-folder record is the regenerated `LIBRARY.md` (no hand-written `library.md`).

## Workflow C: write scripts

0. **Know who it's for.** If the library has no `creator <self>` profile, ask the user once for: their handle, audience, offer/goal, and any compliance line (finance/credit topics). Store it with `ig_library.py creator <handle> --json` (`notes: "self"`), and track their own grid in Workflow F as the baseline.
1. If the user gave reference videos, analyze them (Workflow A). Otherwise pull references from the library (`search`, `top --niche --by outlier`, `matrix`) and research only if fewer than 2 fit (Workflow B, a smaller pass is fine). Never write "research-based" scripts without real references.
2. Choose 2–5 verified references per script. Each reference shows creator, clickable URL, views (or "not public"), original hook, why it works, and the element you are adapting.
3. Reels: use [references/script-template.md](references/script-template.md) exactly. Carousels: use [references/carousel-template.md](references/carousel-template.md) (slide-by-slide). Pick the CTA from the objective table in the script template.
4. Originality check before delivering: run `originality_check.py` against every reference folder (Reel transcripts and carousel `slides`/annotation text) + `metrics.json`, and rewrite any flagged line until it reports 0 hits. Also check that the angle and examples are new, and that claims are generic or user-supplied (don't invent stats, testimonials or results; mark placeholders like `[your number]`).
5. Save to `scripts.md` in the run folder, register each with `ig_library.py idea add` (`ref_codes`, `pattern_ids`, `status: scripted`), and show the scripts in chat.

## When something fails

- yt-dlp "empty media response" or "login required" means that Reel is withheld from logged-out viewers. Mark it unavailable; never add cookies. Many failures in a row mean rate limiting: pause and try later.
- Update yt-dlp when Instagram changes: `"$PY" -m pip install -U yt-dlp`.
- Rebuild the toolchain: Windows `powershell -ExecutionPolicy Bypass -File "$SK/scripts/setup.ps1"`, Mac `bash "$SK/scripts/setup.sh"`.
- The first transcription downloads the Whisper `small` model (~460 MB) to `~/.cache/huggingface`. Use `--model base` on slow machines, or `--language es` (etc.) to force a language.
- `carousel_capture.py` exits 2 with `COULD NOT ACCESS POST` when the post is withheld logged out. Report it; never analyze a carousel from its cover or caption alone without labelling it "caption-only, slides not viewed".
- Grid snippets return `logged_out: false` in `logged-out` mode → that browser is signed in: stop and switch to the isolated Playwright browser.
- Grid snippets return `logged_out: true` in `signed-in` mode → the session expired: ask the person to sign in again (dashboard → Sign in to Instagram), and scan logged out meanwhile only if they say so.

## Signed-in mode

The person turned on "With my account" so Claude can see more (longer Reels grids, more view counts, comments).
- **Browser:** only the `instagram-signed-in` MCP server (a visible browser window, Edge on Windows and Chrome on Mac,
  with its own saved profile in the plugin's data folder; it is not the person's normal browser profile and keeps the
  sign-in between sessions).
- **Signing in:** open `https://www.instagram.com/accounts/login/` in that browser and tell the person: "Sign in to
  Instagram yourself in the browser window that just opened, then tell me when you're done." Never type into the login
  form, never read or repeat codes, and never handle 2FA, "Was this you?" or checkpoint pages: the person does them.
  When they say done, open `https://www.instagram.com/` and run `grid_capture.js` on any public profile; confirm
  `logged_out: false`.
- **Pace like a person:** one profile at a time, at most ~20 profiles an hour, wait 20–40 s between profiles, no
  parallel tabs, no rapid scrolling beyond what `grid_capture.js` does.
- **Stop at once** on a CAPTCHA, "Try again later", "We restrict certain activity", a checkpoint or a sign-out: tell the
  person what the page says, and do not retry that day unless they ask.
- **Privacy:** what you see signed in still follows the comment rule (no commenter usernames). Private accounts stay
  out of research even if the signed-in account follows them.
- Numbers seen signed in are labelled "seen signed in" in notes; everything else (sources, dates, never inventing)
  is unchanged.

## Workflow D: analyze a carousel (every slide)

1. `ig_library.py has <url>`. If it is already at level `slides`, annotated, with all slides transcribed, reuse it; refresh metrics only if STALE.
2. `carousel_capture.py <url>`. Check `report.md` says `Complete: YES` (N of N slides). If not, say which slides are missing.
3. Read **every** `slides/slide_NN.jpg` at full size (the contact sheet is not enough for verbatim text) and transcribe each slide's text verbatim, punctuation included. Video slides: the cover is enough for text; open the `_tK` stills only if you describe motion, otherwise write "motion not reviewed".
4. Optional: `post_capture.js` on the post page for the comment sample (keyword-CTA share, debate, questions).
5. Analyze: cover hook, slide-to-slide flow and open loops, text density (words per slide), typography/colour/layout system, consistency, educational value, final slide + CTA, and any errors (e.g. numbering out of order). Performance in context: likes/comments vs the creator's followers and vs their Reels (carousel views are not public logged out).
6. Save (Workflow L) with a `slides` array: `[{"n":1,"text":"...","design_notes":"..."}]` (annotate refuses slides that were never captured).

## Workflow E: investigate an account (username or profile URL)

1. `ig_library.py creator-report <user>`: reuse stored strategy notes, snapshots and the watch queue. If the latest snapshot is ≤7 days old, skip step 2.
2. In the logged-out Playwright browser: open `instagram.com/<user>/` → `grid_capture.js` → save `profile_<user>.json` (formats + pinned); open `instagram.com/<user>/reels/` → `grid_capture.js` → save `grid_<user>.json` (views). Save both in the run folder `ig-research/<YYYY-MM-DD>-<niche>/` (or add `niche.txt` with the niche slug).
3. `ig_library.py import-all`, then `top --creator <user> --by outlier` to pick what to watch: the top 3-5 outliers, 2-3 median Reels (for contrast) and the 1-3 most recent carousels. Dates come from the shortcode, so `--days` works without extra requests.
4. Watch Reels (Workflow A, `--quick` for contrast picks) and capture carousels (Workflow D). Likes/comments come from those tools' `meta.json`; run `reel_metrics.py --skip-fresh-days 7` only for picks you are not downloading.
5. Write the account profile with `ig_library.py creator <user> --json` (niche, positioning, audience, pillars, posting_pattern, strengths, gaps, notes): every claim tied to posts in the library; audience and "why" fields labelled as hypotheses.
6. Compare and find gaps with [references/competitor-template.md](references/competitor-template.md): `creators --niche <n>`, `top --niche <n> --by outlier`, `matrix --niche <n> --by pillar` (and `--by hook_type`, `--by cta_type`). Record cross-post patterns with `pattern add` (≥3 posts / ≥2 creators = observed; otherwise hypothesis).

## Workflow F: monitor competitors

1. For each tracked creator: re-run Workflow E step 2 into a new dated run folder, then `import-all`. Note the previous run date (D0).
2. `creator-report <user>`: follower and grid-median snapshots over time, cadence, older-vs-newer median views, watch queue.
3. `top --creator <user> --by outlier --new-since <D0>` (posts first seen since the last run) and `--days 14`. Watch every new ≥3x outlier (Workflow A, `--quick` is fine) and check whether it is a re-upload (Workflow A step 5).
4. `show <code>` on previous winners for their metric history (still growing or flat).
5. Write the report with [references/monitoring-template.md](references/monitoring-template.md): observations (numbers with dates) separated from hypotheses, then 3 tests to run next (Workflow R).
6. Recurring monitoring can be scheduled (scheduled-tasks) if the user asks.

## Workflow L: save to the library (after every workflow)

1. `ig_library.py import-all` (idempotent; imports new run folders, `videos/`, `posts/`, grids, metrics, comments; fills creator niches; decodes missing publish dates).
2. Write `annotations/<code>.json` in the run folder with the analysis fields (`niche, pillar, topic, angle, target_audience, hook_spoken, hook_onscreen, hook_visual, hook_type, curiosity_gap, emotional_trigger, pattern_interrupt, retention_devices, framework, cta, cta_type, creative_style, editing_notes, design_notes, takeaways, why_it_works, hypotheses, replicable_strategy, better_version, tags, analysis_source`, optional `slides`, optional `creator`), then `ig_library.py annotate <code> annotations/<code>.json`. Explanations go in `why_it_works`/`hypotheses`, never in hook or slide fields. `format`, `published` and `analysis_level` come from evidence and cannot be annotated.
   Use fixed vocabularies (comma-separated) so `matrix` can compare across creators:
   - `hook_type`: result-first, number-first, how-to-promise, listicle-promise, secret-insider, contrarian, stop-doing-x, question, call-out, negative-identity, story-in-media-res
   - `cta_type`: comment-keyword, dm-keyword, save, follow, share, link-in-bio, community, none
   - `tags`: lowercase-hyphenated format/device words (e.g. talking-head, text-on-broll, props, numbered-list, flowchart); tag a re-post `re-upload`.
3. `ig_library.py export` regenerates `ig-research/LIBRARY.md` (best references, watch queue, patterns, ideas, creators, tag index, niche → format → performance). Add `--json ig-research/library.json` only when a page or tool needs the data.

## Workflow R: recommend (end of every A, B, D, E, F run)

1. Gather inputs from the library, not memory: `pattern list --niche <n>`, `top --niche <n> --by outlier --days 90`, `matrix --niche <n> --by pillar`, the user's `creator <self>` profile if it exists.
2. Produce 3-5 ideas. Each idea gets: title, format (Reel talking head / B-roll text / carousel), hook (spoken + on-screen), a 3-6 beat outline or slide list, CTA chosen by objective (table in [references/script-template.md](references/script-template.md)), `ref_codes` (verified posts), `pattern_ids`, and **why it is worth testing**: observed evidence (numbers with dates) separated from the hypothesis.
3. Prefer gaps: high-outlier values few creators use, formats competitors skip, recurring unanswered questions in comment samples, and re-runs of the user's own winners.
4. Save each with `ig_library.py idea add ideas.json` (`status: idea`); when the user picks one, write it with Workflow C (`status: scripted`).
