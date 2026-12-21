# Video analysis framework

Evidence comes from `analyze_video.py`: frames, contact sheets, transcript, `analysis.json` and, for URLs, `meta.json`. Tie every claim to evidence: a timestamp, a frame, a transcript line or a stat. Write "not observable" when the evidence can't show something, e.g. exact music or a zoom happening between two sampled frames.

## Reading the evidence

- **Hook frames** `f_001`–`f_007` (0.0–3.0 s, every 0.5 s): first visual, on-screen text, face/eye contact, motion, props, framing changes.
- **Contact sheets**: the whole video at a glance. Look for text overlays, captions style, B-roll vs talking head, scene/location changes, graphics, end card.
- **Cuts** (`cut_times`, `avg_shot_length_s`, `cuts_per_10s`): editing pace. 0 cuts + a speaker is a one-take or podcast clip. Punch-in zooms often do NOT register as cuts. Compare framing between consecutive frames to spot zooms.
- **Transcript** (word timestamps): exact opening line, when speech starts (`first_word_at_s`; >0.5 s means a silent or visual opener), words per minute (≥170 fast, 130–170 conversational, <130 slow), where the payoff and CTA land.
- **Audio heuristics**: `sound_without_speech_spans` = likely music, SFX or ambience. `spikes_on_cuts` = likely whoosh or impact SFX on transitions. Always label these "inferred". A transcript of song lyrics means a music track carries the video. Say "music track" and don't quote lyrics.
- **Metadata**: caption (often the hook rewritten plus a keyword CTA), likes and comments (comments ≫ likes usually means a "Comment KEYWORD" lead-magnet CTA), date.
- **Watermarks, handles and logos** in frames: a reposted clip or podcast excerpt (credit the original speaker if visible), templates, brand deals.

## Output structure

### Snapshot
Creator / @username · URL · duration · format (talking head, B-roll + text, podcast clip, green screen, skit, carousel-style text, voiceover tutorial) · views/likes/comments/date with source · how analyzed (N frames + transcript; audio inferred).

### 1. Hook analysis (0–3 s)
- **Opening statement**: exact spoken words (time-stamped) and/or on-screen text.
- **Visual opener**: what fills the first frame.
- **Pattern interrupt**: what breaks the scroll (bold claim, contradiction, unexpected visual, movement, direct address, controversy, number).
- **Curiosity gap**: what question it opens and when (or if) it closes.
- **Emotional trigger**: fear/loss, aspiration, identity, anger/injustice, relief, humor, FOMO.
- Hook type: label it (e.g. negative-identity statement, listicle promise, "stop doing X", secret/insider, result-first, story-in-media-res, question, contrarian).

### 2. Content analysis
Main topic · target audience (who is spoken to, how you can tell) · storytelling structure with timestamps (e.g. Hook 0–3 s → Problem 3–9 s → Reframe 9–15 s → Proof → Payoff → CTA) · main message · retention techniques (open loops, numbered lists, "but here's the thing", rapid pacing, text that rewards pausing, loopable ending) · payoff (what the viewer gets and when) · CTA (exact, time-stamped, type: comment keyword / follow / save / share / link in bio).

### 3. Editing analysis
Cuts and transitions (count, avg shot length, where) · zoom-ins/punch-ins (frames compared) · B-roll (what, when) · captions (style: word-by-word, sentence blocks, keyword highlights, position) · text overlays (title card, list, labels) · sound effects (inferred) · background music (inferred / music-track) · editing pace (fast/medium/slow with the numbers).

### 4. Final breakdown
- **Why it might perform well**: 3–5 reasons, each tied to evidence and to the metrics (e.g. a 4.5x outlier vs the creator's median).
- **What makes it engaging**.
- **What we can learn**: transferable principles.
- **How to make a better original version**: concrete upgrades (stronger first frame, faster hook, clearer payoff, better CTA, proof element, tighter edit). Not a copy.

Use timestamps like `0:02.5` everywhere a specific moment is discussed.
