# Research playbook: finding viral Reels in a niche

## 1. Query expansion
From the niche, write 3–6 phrases people actually put in captions and on-screen text, e.g. business funding → "business funding", "business credit", "business line of credit", "small business grants", "LLC funding", "SBA loan". Also try the audience's words ("how I got funded", "0% interest"). Use 2–3 per `discover_reels.py` run. Each phrase costs two searches, and DuckDuckGo throttles bursts.

## 2. Discovery sources (all logged out)
1. `discover_reels.py ... --time w` (last 7 days), then `--time m` (30 days), then `--time y`. DuckDuckGo has no 90-day filter, so the 90-day bucket comes from `age_days` after metrics.
2. `--extra-query 'site:instagram.com/reel "<phrase>" <year>'` for exact variants.
3. `WebSearch` for creator handles: "top <niche> creators Instagram", creator-stats sites. Then visit their Reels grids (step 4).
4. Creator grids: a profile's Reels tab surfaces its other recent Reels with views. This is the best source of outliers.
5. If DuckDuckGo returns HTTP 202 twice, use the logged-out browser on `https://duckduckgo.com/?q=site%3Ainstagram.com%2Freel+<phrase>` and collect `/reel/` links from the results page.

Discard: non-Reel posts (unless they are videos), wrong-language results when the user didn't ask for them, off-niche Reels, ads/promotions that aren't content, and duplicates.

## 3. Metrics and labels
- `reel_metrics.py` output fields: `views` + `views_source`, `likes`, `comments`, `date`, `age_days`, `outlier_x`, `creator_median_views`, `status`.
- Label every number with its source in the library: "Views 23,900 (profile grid, logged out, 2026-10-29)". Likes and comments come from yt-dlp, captured on the same date.
- Likes far below what the views and comments imply usually means the creator hid likes. Write "likes hidden?" rather than treating it as low engagement.
- `status: unavailable` → keep the link only if it came from a search result, and mark "metrics not public (logged out)".
- Never fill gaps by estimating, by using search-snippet numbers without checking them, or by using third-party stats sites as Instagram metrics (you may cite them as "per <site>").

## 4. Ranking
Score qualitatively in this order:
1. Relevance to the user's niche and goal.
2. Verified views and outlier ratio (≥3x the creator's median = outlier; ≥10x = breakout).
3. Engagement: comments/likes. Comment-keyword CTAs inflate comments, so note it.
4. Recency bucket: ≤7 d, ≤30 d, ≤90 d, older. Prioritize recent ones, but keep strong older or pinned formats, labeled with their age.

## 5. Library entries
The library database is the record: save each watched Reel with `ig_library.py annotate` (Workflow L) and
deliver `ig_library.py export` (`ig-research/LIBRARY.md`) plus a chat summary. Do not hand-write a run-folder
`library.md`. The template below is the shape of a chat summary entry only.

### Chat summary entry (one per Reel)

```markdown
### <rank>. <short topic title>
- **Creator:** <display name> (@<username>)
- **Reel:** [instagram.com/reel/<code>](https://www.instagram.com/reel/<code>/)
- **Topic:** <topic>
- **Views:** <n or "not public (logged out)"> · **Likes:** <n> · **Comments:** <n> · **Published:** <YYYY-MM-DD> (<age> days) · source: <grid/yt-dlp>, captured <date>
- **Outlier:** <x>x vs @<username>'s median (<median> views)   ← omit if no grid
- **Original hook:** "<spoken words 0–3 s>" / on-screen: "<text>"   (source: transcript | on-screen | caption only)
- **Format:** <talking head / B-roll + text / podcast clip / ...>
- **Why it's interesting:** <1–2 lines tied to evidence>
- **What we can adapt:** <mechanism, not wording>
```

## 6. Chat summary layout
1. Title, date, niche, method line ("logged out; DuckDuckGo discovery + yt-dlp + profile-grid views; N videos analyzed by frames + transcript").
2. Summary table: rank, clickable Reel, @creator, views, outlier, likes, comments, date, format, hook (short).
3. Patterns: recurring topics, formats, hook types, CTA types, typical length and pace.
4. Top recommendations: the 3–5 best references and what to borrow from each.
5. Entries (template above).
6. Limits: what couldn't be verified and why; how many results were found vs requested.
