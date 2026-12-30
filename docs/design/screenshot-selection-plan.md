# Screenshot selection plan

**Status (2026-12-29):** proposed, nothing built. Follows on from [screenshot-quality-plan.md](screenshot-quality-plan.md), whose rules still apply: quality first, and a change becomes the default only after a before/after comparison.

**Goal:** no part of a video loses its screenshots, and the ones that reach the notes are the finished, relevant ones.

## The problem

Capturing works: a screenshot is taken when the picture changes. Choosing is the weak part. On the 70-minute Vizuara talk (a shared screen with a whiteboard):

- 505 screenshots were captured, but only 16 reached Claude, and 7 of 14 chapters had none in the notes.
- **Cause:** `_group` and `_select` in `notesos/frames.py` treat two pictures as the same when their perceptual hashes are close (`dedupe_threshold: 6`). That hash is a rough summary of the whole picture. On a shared screen the browser bars and white background dominate it, so different parts of the board look the same.
- **Side effect:** without the screenshots Claude relied on the captions, and wrote "~100 tokens" where the screen showed ~800.
- `dedupe_threshold: 0` rescued this video, but let near-duplicates through. It isn't a good default.

## What was tested first (free, no Claude calls)

**Comparing tiles.** Two pictures count as the same only if the hash is close **and** fewer than X of 192 tiles (16×12) have changed. Candidates found:

| Video | Today | X = 30% | X = 20% | X = 12% |
|---|---|---|---|---|
| Vizuara, shared screen (70 min) | 16 | **123** | 127 | 134 |
| ...its 20 YouTube chapters with no candidate | 9 | **0** | 0 | 0 |
| Google talk, slides + webcam (28 min) | 45 | 48 | 43 | 10 ✗ |
| AI-assisted forecasting (60 min) | 38 | 49 | 47 | 50 |
| IBM medallion, lightboard (8 min) | 23 | 24 | 25 | 32 |
| IBM AI trends, lightboard (18 min) | 63 | 65 | 66 | 66 |
| IBM cybersecurity, lightboard (20 min) | 80 | 81 | 85 | 90 |
| Coursera, state of AI adoption (16 min) | 3 | 4 | 4 | 4 |
| Course lesson, SOAR playbooks (6 min) | 10 | 10 | 10 | 10 |

30% fixes the broken video and hardly touches the others. 12% breaks the Google talk: its pictures split into pieces too short to count (`min_on_screen`). These counts skip cropping, so they can differ slightly from a real run.

**Ignoring the parts that never change** (the first idea) did not work. The speaker also switches tabs and apps, so the "changing" area was still 93% of the screen, and it found the same 16.

**Matching on-screen words to speech.** Share of a screenshot's readable words that are also spoken within 10 s of it, against the same check at another time in the video:

| Video | Words read (median) | Right time | Another time |
|---|---|---|---|
| Coursera, typed slides | 54 | 64% | 21% |
| Google talk, some slides | 3 | 37% | 11% |
| Vizuara, handwriting + typed | 13 | 19% | 6% |
| IBM cybersecurity, lightboard | 0 | 2% | 1% |

The signal is real (about 3× higher at the right time) but only where text can be read. So it can raise a screenshot's rank, never lower it or remove it.

## Steps

### 1 · Fix the repeat check
- `notesos/frames.py`: one `_same(a, b)` used by both `_group` and `_select`: hash close **and** changed tiles below `dedupe_tiles` (new setting, default 0.30; `1.0` = today's behaviour).
- Applies to downloads and browser captures alike, as both go through `find_frames`.
- **Tests:** two board positions under the same browser bars are different; the same slide with a moving webcam is the same; returning to an earlier slide is still a repeat.
- **Done when:** the table above holds in a real run, with no video losing candidates it needs.

### 2 · Keep finished drawings, drop near-duplicates
- More candidates means more half-drawn steps. `_collapse_builds` only catches steps shown back to back with no scrolling.
- Extend it to also merge steps when a few seconds pass between them, keeping the last state.
- **Never merge** when something in the earlier picture was erased or scrolled away.
- **Tests:** a list growing line by line gives one picture; a diagram that is erased and redrawn gives two.

### 3 · Spread them over the section
- Today the best 8 per section can all come from the same two minutes.
- `frames_for`: pick the best from each part of the section first, then fill up by score.
- `max_frames_per_section` stays at 8.
- **Tests:** a section with one busy minute still gets pictures from its other parts.

### 4 · Use the captions to rank
- `notesos/rank.py`: a bonus for words that are both on screen and being spoken (common words ignored). It only adds to the score.
- Needs the words themselves, not just their count: store them with the candidates in `frames.json`. The text is already read today, so there's no extra time.
- **Tests:** the matching slide outranks a non-matching one; a screenshot with no readable text keeps its score.

### 5 · Trust the screen for numbers
- `notesos/llm.py`: one line in the instructions: when a number or name on screen differs from the captions, use the one on screen and note the difference.
- Claude did this by itself in the remade Vizuara notes once it had the screenshot; this makes it reliable.

### 6 · Compare, then decide
- `tests/quality/compare.py` on 3 videos: Vizuara (shared screen), the Google talk (slides + webcam), one IBM video (lightboard).
- Look at: chapters without screenshots, near-duplicates, wrong numbers, cost. **Your review decides** what becomes the default.

## Left out, and why
- **Choosing moments from captions or sound alone:** people talk before or after they draw, so the picture is often unfinished or gone. Sound adds almost nothing beyond its captions.
- **Asking Claude to look at every screenshot:** hundreds of images per video for something that can be done locally.
- **Cropping out browser bars and webcam:** makes text larger, but a wrong cut loses content. Worth its own test after this.

## Cost
- Steps 1–5 run on your computer, with no extra Claude calls.
- Videos that were missing screenshots will cost more, because Claude now gets them. For Vizuara, $0.33 → at most about $0.54 (the remake sent up to 12 per section; this plan keeps 8). Others should stay about the same.
- The comparison in step 6 makes each video's notes twice: roughly $1.50–2 in total. It asks before spending.

## Risks
| Risk | Guard |
|---|---|
| Too many near-duplicates | Step 2, and the limit of 8 per section |
| Talking-head videos split into many "different" pictures | 30% rather than stricter; the Google talk is in the comparison |
| Old notes change | They don't: finished jobs keep their screenshots until remade |
| A new default makes some video worse | `dedupe_tiles: 1.0` goes back to today's behaviour |

## Order
Build [evaluation-plan.md](evaluation-plan.md) first and save its baseline; its full check replaces the comparison in step 6.

1 → 2 → 3 (fixes missing screenshots), then 4 → 5 (better choice and accuracy), then 6. Each step has its own tests and can be stopped after.
