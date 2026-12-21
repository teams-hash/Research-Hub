# Carousel outline template

Use this structure for every carousel. Slide text must be final copy, ready to lay out.

```markdown
## CAROUSEL <n>: <TITLE>

**OBJECTIVE:** saves | leads | follows | shares | sales   (one primary; drives the CTA, see script-template.md table)
**SLIDES:** <6-10>   **WORDS PER SLIDE:** ≤40 (cover ≤12)

### REFERENCES
1. **<Creator> (@username)**: [instagram.com/p/<code>](https://www.instagram.com/p/<code>/)
   - Likes / comments: <n / n (yt-dlp, date)>; slide count <n>; views: not public (logged out)
   - What makes it effective: <evidence, 1 line, e.g. "slide 2 ends on a question that opens the loop">
   - What we're adapting: <mechanism: cover formula / data slide / catch box / grid template / CTA>
2. ... (2-4 references; Reels are fine as references for the angle)

### DESIGN SYSTEM
- Palette: <2-3 colours + accent>   Type: <display font for headlines, sans for body>
- Grid: <e.g. headline top, 1-3 panels, footer source/disclaimer>   Size: 1080x1350 (4:5)
- Recurring devices: <swipe cue on cover, numbered badge, 'THE CATCH' box, source line>

### SLIDES
**1 · COVER (hook)**
- Headline: <≤12 words: tension, number or contrarian question>
- Sub-line: <promise of what the swipe gives>
- Visual: <image/illustration>
- Swipe trigger: <"»" / "swipe" / unanswered question>

**2 · <role: proof / problem / context>**
- Headline: ...
- Body: ...
- Visual: ...
- Swipe trigger: <open loop into slide 3>

... one block per slide ...

**N · CTA**
- Headline: <payoff restated in one line>
- CTA: <one action from the objective table> + on-slide keyword if leads
- Visual: <brand/handle>

### CAPTION
<2-4 lines that restate the hook, add one fact not on the slides, and repeat the CTA (keyword in quotes if leads)>

### WHY THIS CAROUSEL COULD WORK
- Observed: <reference metrics + structure they share, with dates>
- Hypothesis: <why the adaptation should work for this audience>
- Test: <what to compare after posting, e.g. saves vs the account's last 5 carousels>
```

## Rules
Reference, originality and no-invented-facts rules are the same as in `script-template.md`. Carousel-specific:
- Every slide earns the next swipe: end slides 1 to N-1 on an open loop, a number, or an incomplete list.
- Cite data on the slide (footer "Source: …"); number items in order (a reference showed SITE 03 before SITE 02).
- Originality check: pass the reference carousels' annotation files (`annotations/<code>.json`) to `originality_check.py --refs`.
- Face-led account with weak carousels: test a face-photo cover and a comment-keyword CTA before dropping the format.
