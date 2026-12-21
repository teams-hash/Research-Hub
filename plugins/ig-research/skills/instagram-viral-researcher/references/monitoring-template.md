# Monitoring report template (Workflow F)

```markdown
## Competitor monitoring: <D0> → <D1> (logged out)

### Per creator
| Account | Followers D0 → D1 | Grid median D0 → D1 | New posts (reel/carousel/static) | New ≥3x outliers (watched?) | Biggest view gainers (old posts) |
|---|---|---|---|---|---|
| @a | 3,737 → 5,293 | 2,327 → 2,214 | 15 / 2 / 0 | DfTnAYZR7RS 59x (re-upload of DeiJRm1xQtO, watched) | DeiJRm1xQtO 131K → 164K |

### Shifts
| Observed (numbers + dates) | Hypothesis (why) |
|---|---|
| Format/topic mix change, new series, CTA change, cadence change | ... |

### Declining patterns
- <pattern whose new uses fall below the creator's median>, with codes

### Re-uploads detected
- <new code> = <old code> (same duration/cuts, transcript match %)

### 3 tests to run next
1. <idea> · format · reference codes · why (observed vs hypothesis) · how to measure
2. ...
3. ...
```

Sources: `creator-report` (snapshots, cadence, watch queue), `top --creator <u> --by outlier --new-since <D0>`, `show <code>` (metric history), `matrix`. Never compare numbers captured by different methods (e.g. grid views vs estimated views) without saying so.
