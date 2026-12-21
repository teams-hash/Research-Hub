# Competitor comparison template (Workflow E step 6)

Build it from the library (`creators --niche`, `creator-report`, `top --niche --by outlier`, `matrix`). Every number carries its capture date. Missing data stays blank or "not public (logged out)".

```markdown
## <niche>: competitor comparison (<date>, logged out)

| Account | Followers (date) | Grid median views | Top outlier (x, link) | Cadence (posts / 30 d) | Format mix (reel/carousel/static) | Pillars | Main hook type | Main CTA type |
|---|---|---|---|---|---|---|---|---|
| @a | ... | ... | ... | ... | ... | ... | ... | ... |

### What wins across the niche (observed)
- <pattern> (n posts / m creators, links)

### How the accounts differ
- Positioning, voice, production level, offer/funnel (bio link, community, DM keyword)

### Gaps and opportunities
| Gap | Evidence (codes, numbers) | How many creators do it | Test idea |
|---|---|---|---|
| <topic or format that outperforms (≥3x) but ≤1 creator uses> | ... | ... | ... |
| <format a competitor skips, e.g. no carousels / no series> | ... | ... | ... |
| <recurring unanswered question in comment samples> | ... | ... | ... |

### Hypotheses (not verified)
- <why a creator wins; audience guesses>
```

## Table input
Only creators with a grid snapshot (`creators --niche <n>` rows that show a grid median); re-capture any snapshot older than 7 days first. One-post accounts picked up by search are not competitors until profiled.

## Gap method
1. `matrix --niche <n> --by pillar` (and `--by hook_type`, `--by cta_type`, `--by tag`): cells with median outlier ≥3 and ≤1 creator are candidate gaps, **only when ≥3 creators in the niche have annotated posts** (`matrix` warns otherwise). Re-uploads count with their original.
2. Formats: a winning pillar that exists only as Reels (no carousel version), or only as talking head (no text-on-B-roll version).
3. Comments: questions repeated in `show <code>` comment samples that the creator never answered in a post.
4. Re-runs: competitors' re-uploads show which ideas they consider evergreen.
