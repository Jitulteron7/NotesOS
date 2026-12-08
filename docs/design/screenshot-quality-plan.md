# Screenshot quality plan

**Status (2026-12-07):** All phases (0–6) are built and tested. Phase 5 is off by default. Phase 3's slide crop and Phase 6's smart ranking are on by default, turned on at your request before a notes comparison (`crop: bars` and `smart_ranking: false` turn them off); Phase 6's `min_frame_score` cut-off stays off. The notes comparison ran on 2026-12-07 (3 lessons, about $0.55) and you kept the new settings: on the Google talk the new notes had 22 screenshots against 14, mostly cropped slides instead of faces, with 942 readable words against 368; the two older Coursera and DeepLearning.AI captures came out about even (only ranking could change). Still to do: a fresh capture on each site with the new extension.

Goal: better screenshots in the notes, meaning sharper text, the right moments, no clutter, and nothing important missed. Lower cost is welcome but comes second.

Rules for every phase:
- **Quality first.** A change becomes the default only if it improves the notes or leaves them as good as before. Anything that might lower quality stays off until a side-by-side comparison on real lessons shows no loss.
- Each phase is compared on the same 3 real lessons before and after (Phase 0), using the cost log from the cost plan to see the dollar effect.
- Browser tests use simulated pages and make no Claude calls, apart from the end-to-end test that is already allowed to.
- Every new way of capturing falls back to today's method when it can't work, so no site gets worse.

---

## How it works today

| Step | Where | What it does |
|---|---|---|
| Capture | `extension/background.js` `shoot()` | Every 4 s of video time: a screenshot of the **visible tab** (`captureVisibleTab`), cropped to the player, at most 1280 px wide. The Notes OS bar is hidden while the screenshot is taken. |
| Store | `notesos/server.py` `add_frame` | Saved as `frames_raw/t<ms>.jpg`; one per 4 s slot, so rewatching a part replaces it. |
| Downloads and YouTube | `notesos/frames.py` `_extract` | ffmpeg takes one frame every 4 s, at most 1280 px wide. |
| Filter | `notesos/frames.py` | Screenshots that look alike are merged and the most detailed one is kept. Anything on screen less than 6 s or with little detail is dropped. Repeats are dropped, and step-by-step slide builds are reduced to the finished slide. |
| Choose | `notesos/llm.py` | The top 8 per section (by time on screen and detail) go to Claude at 1024 px. Claude puts in the notes only the ones that add something. |

**The weak points:**
- Screenshot quality depends on how big the player is on your screen.
- Player controls, the captions drawn over the video, and hover effects end up in the screenshot.
- Slides shown for less than 4 s can be missed, and screenshots can land mid-transition.
- Scrolling code is blurred.
- Text in dense code gets small at 1024 px.

---

## Phase 0 · A before-and-after comparison (first) ✅ built

Without it, "better" is a guess.

- **Pick 3 real lessons** you already have, covering different kinds of video:
  - a slide-heavy lecture (for example the Coursera "Secure AI by Design" lesson),
  - a coding or demo video,
  - a talking-head video with a few slides (for example the YouTube MCP video).
- **New script `tests/quality/compare.py <job> --a <config> --b <config>`:** remakes the screenshots and notes for one job under two settings, then writes a single page showing the two sets of notes side by side. It also lists, for each version:
  - the screenshots chosen,
  - their size,
  - how much text can be read from them (macOS's own text recognition, run locally),
  - the Claude cost (from the cost log).
- For extension phases (1–2) the lessons have to be captured again in the browser, so the comparison uses a new capture against the old one.
- **Your review decides.** The numbers only point at where to look.
- **Built:** `tests/quality/compare.py`.
  - "Readable words" uses tesseract in sparse-text mode, counting only confident words: a slide scored 28, a talking-head frame 2.
  - It runs each side on a copy under `jobs/_compare/`, so your jobs and notes are never touched.
  - It asks before spending.

**Cost:** one notes run per version, per lesson. That's about $0.30–1.50 per comparison, so roughly $3–10 for the whole plan.

---

## Phase 1 · Take the frame from the video itself (extension) ✅ built

Draw the `<video>` element onto a canvas in the page and save that, instead of screenshotting the tab.

- **Full resolution:** the video's own size, often 1920×1080, however small the player is on screen. The server's 1280 px limit is raised to 1920 for these.
- **Nothing on top:** no player controls, no captions drawn over the slide, no Notes OS bar, so there's no hiding and redrawing either.
- **Background tabs:** not used yet. Chrome may stop decoding the picture of a video in a background tab, so capture still waits for the tab to be in front.
- **Fallback:** when the page isn't allowed to read the video's pixels, it uses today's tab screenshot for that lesson. That happens with DRM (the image comes out black) and with video from another site that doesn't permit it (the canvas refuses to export). The pill shows which method is in use only when it matters.
- **Code:** `content.js` gets a new `grabFrame(v)` that returns a JPEG, or nothing to fall back; it is sent to the service worker the same way as sound pieces. The service worker uploads it, and `shoot()` stays as the fallback.
- **Built:**
  - `content.js` `grabFrame()`; `background.js` `saveVideoFrame()`.
  - If the video's pixels come out black, a tab screenshot decides: black too means the picture really is black; otherwise it's DRM, so switch to tab screenshots for the lesson.
  - Frames are kept up to 1920 px at JPEG quality 90 (was 1280 px at 85), so a lesson's screenshots take more disk space until Phase 2 cuts how many are taken.
  - **Test:** `tests/extension/grab.js`. A same-site video in a 480 px player with a red box over it gives 1280 px frames with no red; video from another site gives 480 px tab screenshots; an all-black video gives none and says "blocked". The course-site, YouTube and pause/speed tests still pass, and course-site frames are now 1280×720.
- **Originally planned tests:**
  - New cases in `sites.js`: a same-site video (canvas path), a cross-site video without permission (fallback), and a black DRM-like video (fallback, notes from captions).
  - Check the size of the saved screenshot and that the Notes OS bar isn't in it.

**Quality:** better. **Cost:** none, unless Phase 4 sends larger images to Claude.

---

## Phase 2 · Capture when the picture changes ✅ built

Watch for changes instead of shooting blind every 4 s. Works only where Phase 1 can read the video's pixels; elsewhere the 4 s timer stays.

- **Detect:** every 0.5 s, shrink the video to a 32×18 greyscale thumbnail (well under 1 ms) and compare it with the last one.
  - A **change** is when more than about 10% of the thumbnail differs noticeably.
  - **Settled** means two thumbnails in a row match again.
- **Capture:** one full-quality frame once the picture has settled after a change. That catches slides shown for only 2–3 s, and nothing is taken mid-fade.
- **Scrolling code:** a picture that keeps shifting vertically counts as moving; it's captured when the scrolling stops.
- **Backup:** if the picture never settles (talking head, live demo), take one every 12 s so moving demos are still covered.
- **Small movements are ignored:** the presenter's face in a corner, a mouse pointer or a blinking cursor stay under the threshold. The threshold is checked on the test pages and on the 3 real lessons.
- **How long each screenshot stayed on screen:** the ranking in `frames.py` uses this, and today it comes from the regular 4 s spacing. The extension also sends a short timeline of changes (time, changed or settled) to a new `POST /sessions/{id}/scenes`. `frames.py` uses it to know exactly when each picture appeared and was replaced.
- **Server:**
  - Today, rewatching replaces "one per 4 s slot". That becomes: replace a screenshot within 1 s of the new one.
  - The change-detection settings go in `config.yaml`.
- **Downloads and YouTube (offline path):** the same idea with ffmpeg. Sample at 1–2 frames per second at low resolution, find where the picture changes and settles, then take full-resolution frames only at those moments. Downloads then also get full-resolution frames.
- **Tests:** a simulated lesson with:
  - a 2 s slide (must be caught),
  - a crossfade (no half-faded frame),
  - a scrolling code page (one sharp frame after the scroll),
  - a talking head (backup frames only),
  - a pause and seek (timeline still right).

**Quality:** better: short slides caught, no blur. **Cost:** neutral. The filter on your Mac still decides what reaches Claude; there are fewer raw screenshots to process.

**Built** (`notesos/scenes.py` offline, `sceneTick` in `content.js`; the same rules in both):
- **Thumbnails:** 64×36 grey (32×18 was too coarse to see one new line of text), every 0.5 s of video.
- **Rules:** a screenshot when at least 1% of the picture is new compared with the last screenshot and has been still for a second, while the picture as a whole is settled: no change for two samples in a row, so nothing is taken mid-fade or mid-scroll. "Still" is strict (a pixel may vary by 8 of 255), so slow fades don't pass for still.
- **Webcam boxes and talking heads:** a pixel that keeps starting to move is "busy", and so are the pixels within 2 of it. Busy pixels never trigger a screenshot. Each burst of movement counts once, so a fade or a slide change doesn't make a pixel busy.
- **Backup:** at least one every 12 s of video.
- **Timeline:** big changes (over 10% of the picture at once) go into `scenes.json`, one span per stretch of continuous playing. `frames.py` uses it: a screenshot's picture runs from the last change before it until the next screenshot's picture starts. Same-layout slides can change by less than 10%. They are still caught as new content, but their start time is when the screenshot was taken, up to about a second late.
- **Settings:** `capture_on_change`, `change_threshold` and `backup_interval` in `config.yaml`. The extension reads them from the server.
- **Server:** a screenshot taken on change replaces only those within 1 s; timer screenshots still replace their 4 s slot.
- **Offline (downloads and YouTube):** ffmpeg makes the thumbnails at 2 per second, then takes full-size frames only at the chosen moments. Jobs already sampled keep their old frames.
- **Real video check** (27-minute Google talk with webcam boxes, animated slides and several presenters):
  - The old timer took 413 frames, 46 of which became candidates. The new method took 284, with 55 candidates.
  - The new candidates show finished slides where the old ones were half-built (for example "Inside a skill" with all its parts), and five slides the timer missed entirely.
  - The run took about 45 s.
- **Tests:**
  - `tests/test_scenes.py`: short slide, fade, webcam box, new bullet, head moving now and then, talking head, seek, timeline, ffmpeg.
  - `tests/extension/scenes.js`, on a test lesson drawn by `make_scenes_clip.py`. It catches the 2 s slide, takes nothing mid-fade or mid-scroll, catches the new bullet, takes only backups during the talking head, and splits the timeline at a pause and seek.
  - The other browser tests still pass. The sites test now expects at least 5 screenshots instead of 10.

---

## Phase 3 · Crop to the content ✅ built

- **Black bars:** trim the black or plain borders around the picture. This is safe and always on.
- **Slide inside a larger frame** (slide plus webcam box, or a slide on a background): find the slide's rectangle (a large area with strong straight edges) and crop to it, keeping a small margin.
  - Crop only when the detection is confident; otherwise keep the whole frame.
  - The presenter's webcam box is dropped only when it's clearly separate from the slide.
- **Tests:**
  - Unit tests on made-up frames: letterboxed, side-by-side slide and webcam, full-frame slide (must not be cut), and a diagram running to the edge (must not be cut).
  - Then the Phase 0 comparison.

**Quality:** better: the slide fills the image, so text is larger at the same size. **Cost:** slightly lower, since there are fewer pixels to send.

**Built** (`notesos/crop.py`, applied in `frames.py` when a candidate is saved; the raw frames are kept whole):
- **Setting:** `crop` in `config.yaml`: `off`, `bars` or `slide` (the default).
- **Black bars:** border rows and columns that are black and even are trimmed. Text is never even, so it can't be cut.
- **Slide on a background** (`crop: slide`): a rectangle with straight edges on all four sides (each along at least 75% of its side) that covers 25–92% of the frame and is shaped from square to 2.4:1. The crop is made only if everything outside it is plain background, apart from other boxes such as a webcam box: not a single 16×16 patch of text or picture may be outside. A rectangle split by a line across its inside is two boxes, not a slide.
- **On by default** at your request (2026-12-07), ahead of the notes comparison. Every crop on the real frames checked by eye was correct, and when unsure it leaves the frame whole. `crop: bars` goes back to trimming borders only.
- **Real frames:**
  - On the 27-minute Google talk, 32 of 55 candidates were cropped, all correctly. Slides beside a webcam box were cut to the slide card, and some talking-head frames to the content card inside a decorative border.
  - A cropped slide reaches Claude about 25% larger on that 720p video.
  - On all 73 frames from your Coursera, DeepLearning.AI and YouTube captures, nothing was cropped. Their slides fill the frame. One Coursera slide, a framed panel under a title, was wrongly cropped by an early version; the patch rule now prevents that.
  - About 20–80 ms per candidate.
- **Tests:** `tests/test_crop.py`:
  - **Cropped:** letterbox, pillarbox, and a slide beside a webcam box on a gradient.
  - **Left whole:** a full slide, a panel on a full slide, a diagram running to the edges, a screen share with a file list, dark-theme code, and an all-black frame.
- **Build steps:** collapsing a slide's build steps compares the uncropped frames, so a crop on one step and not the next doesn't break it.

---

## Phase 4 · Sharper images for dense code and tables ✅ built

- Today every image goes to Claude at 1024 px wide. For frames with dense small text, send them at up to 1568 px. Dense text is measured from edge density and, if Phase 6 is built, the amount of readable text.
- Needs Phases 1 and 2 first; without full-resolution capture there's nothing extra to send.

**Quality:** better: fewer misread characters in code. **Cost:** slightly higher for those frames only (about 1,600 tokens instead of about 800 each). This is accepted under the quality-first rule.

**Built:**
- **Size:** the current models (Sonnet and Opus 5.5) read images up to 2576 px, so the 1568 px cap planned above no longer applies.
  - Frames with small text go at their own size, up to `dense_image_width` (1920, the largest we capture).
  - Everything else stays at `image_width` (1024).
- **"Small text"** (`frames.py` `_fine`, stored as `fine` on each candidate after cropping): the % of pixels that change by a clear step when the frame is shrunk to 1024 and enlarged back. That is exactly the detail shrinking would lose.
  - On 40 frames from the 1080p Stanford lecture: screen-recorded slides with small print scored 0.9–2.6, slides filmed on a projector 0.5–1.2, and talking heads 0.22–0.46.
  - `dense_threshold: 0.6` sends every slide frame full size and keeps faces at 1024.
- **Only for frames wider than 1024.** Old captures at 843–1280 px gain little, and a cropped slide from a 720p video is already under 1024, so it goes at its own size. Full-HD captures (Phase 1) and 1080p downloads are where it shows.
- **Cost:** a 1920×1080 frame is about 2,800 image tokens instead of about 800, so about $0.004 more per frame on Sonnet 5.5 ($0.008 on Opus 5.5). A 70-minute lecture with slides throughout costs at most about $0.30 more on Sonnet.
- **Old candidates:** candidates made before this have no `fine` value and are sent at 1024 as before, until their notes are remade.
- **Tests:** `tests/test_dense.py`. Small text scores over the threshold and a face under it. In a section, a dense frame goes at 1920, a face at 1024, and an old candidate at 1024.

---

## Phase 5 · Skip what never belongs in notes (needs a comparison before turning on) ✅ built, off

- **Course-wide repeats:** a slide identical to one already used in an earlier lesson of the same course (the course banner, the same agenda) isn't sent again.
- **Intro and outro cards:** title cards, logo screens and "subscribe" end screens in the first and last moments of a video, when they have almost no readable text.

Turn this on only if the Phase 0 comparison shows the notes lose nothing.

**Built** (`notesos/skip.py`, run in `frames.py` after the filter; both off: `skip_intro_outro`, `skip_course_repeats`):
- **Intro and outro cards:** a candidate that appears in the first or last 5% of the video (10–30 s) and has at most 5 readable words is left out.
- **Course repeats:** a slide is left out when it looks the same (perceptual hash) as a candidate kept in another lesson of the same course, and has the same words (at least 90% in common).
  - The words check was added after the real check below.
  - A lesson only sees other lessons' kept candidates, so the first lesson made keeps the slide.
- **Readable words:** `notesos/ocr.py` reads them with tesseract, shared with `compare.py`. Without tesseract, neither rule skips anything.
- **What was left out, and why,** goes to `frames_skipped.json` and the log.
- **Real check** (your 10 lessons, no Claude calls):
  - **Intro/outro would leave out 5 frames, all reasonable.** They are talking heads or presenters with no text in the first or last seconds (the Google talk ×3, Stanford ×1, DeepLearning.AI ×1).
  - **Course repeats:** a first version that compared looks only would have dropped two sparse SOAR slides with different titles ("Playbooks: Playbook Menu" and "Environments: Configuration") and the per-lesson title cards. With the words check it leaves out nothing in that course, which is right: no slide there really repeats.
- **Tests:** `tests/test_skip.py`:
  - **Intro/outro:** a welcome card and an end card are left out; a text slide near the start and a card mid-video are kept.
  - **Course repeats:** the course banner is left out; a same-layout slide with other words is kept, and so is a slide from another course.

**Quality:** neutral if detection is right. **Cost:** small saving.

---

## Phase 6 · Smarter ranking ✅ built, on (cut-off off)

- **Readable text** per candidate, using macOS's built-in text recognition (local, free). Frames full of text rank higher; a face with no text ranks lower.
- **Transcript cues:** frames on screen while the speaker says "this slide", "as you can see", "here's the code", "this diagram" and similar rank higher.
- **Only after both work well:** send only candidates above a score threshold instead of always the top 8. Keep at least the top 2 per section, so a section is never left without a strong image.

**Quality:** neutral at best, and could drop a useful image if too strict, so it stays off until the comparison is clean. **Cost:** about 8–12% lower when on.

**Built** (`notesos/rank.py`, run in `pipeline.py` once the transcript is known):
- **Settings:** `smart_ranking` (on since 2026-12-07, at your request, before a notes comparison) and `min_frame_score` (off). Without tesseract installed, ranking falls back to time on screen and detail (plus cues).
- **Score:** time on screen (up to 1) + half the detail score (up to 0.5) + readable words (up to 1, at 40 words) + 0.3 for a cue.
  - Words are read with tesseract (`notesos/ocr.py`), 4 at a time, and saved in `frames.json` so they're read once.
  - A cue is the speaker pointing at the screen while the candidate is shown ("this slide", "as you can see", "here's the code", "on the left"...).
- **Threshold:** `min_frame_score` sends only candidates scoring at least that much, but always the best 2 of each section.
- **Dry run** (4 lessons, no Claude calls; OCR took 1–4 s a lesson):
  - Smart ranking changed the top 8 in 9 of 14 sections. Every swap put a slide in place of a talking head:
    - the Google talk's "The harness", "Guard", "Review", "Overloaded context" and "Instant skills" slides;
    - the Stanford lecture's welcome, instructors and "Today's lecture" slides.
  - The one exception swapped one talking head for another.
  - **The threshold is not ready.** Slides scored 0.59–1.4 and faces 0.4–0.52, because tesseract reads only part of the small text in 720p video. A trial threshold of 1.2 would have dropped real slides ("The harness" scored 0.75). Leave `min_frame_score` empty; if it's ever used, it belongs around 0.55, after a comparison.
- **Tests:** `tests/test_rank.py`:
  - cues are found, and "how we got here" doesn't count as one;
  - a slide with text and a cue outranks a longer-shown face, and word counts are saved;
  - the threshold always keeps the best 2.

---

## Not doing (could lower quality)

- Sending slide text instead of the image: loses layout, highlights and arrows.
- Sending simple slides at smaller sizes.

We'll revisit these only if a comparison ever shows no difference.

---

## Order and expected effect

| Order | Phase | Size | Quality | Cost |
|---|---|---|---|---|
| 1 | 0 · Comparison script | small | — (measuring) | one-off ~$3–10 for the whole plan |
| 2 | 1 · Frame from the video | medium | **much better** | none |
| 3 | 2 · Capture on change (+ offline) | large | **better** | neutral |
| 4 | 3 · Crop to content | medium | better | slightly lower |
| 5 | 4 · Sharper dense images | small | better | slightly higher |
| 6 | 5 · Skip repeats, intros and outros | small | neutral | slightly lower (after a comparison) |
| 7 | 6 · Smarter ranking and threshold | medium | neutral | ~8–12% lower (after a comparison) |

**Net:** clearly better screenshots. The cost ends up roughly the same until Phase 6, then about 5–10% lower.

---

## Risks and limits

- **Sites that block reading the video's pixels** (DRM, cross-site video) keep today's tab screenshots and the 4 s timer. No worse than now.
- **Unusual players:** players that draw the video on a WebGL canvas instead of a `<video>` element fall back to tab screenshots.
- **Threshold tuning:**
  - Too sensitive, and a talking head triggers captures; the backup interval and the filter on your Mac absorb that.
  - Too dull, and a small change on a slide (one new line of code) is missed, so the 12 s backup catches it later.
  - Phase 2's tests cover both.
- **Real sites change:** after each extension phase, capture one real lesson on Udemy, Coursera, DeepLearning.AI and YouTube.

## Done means

- All the browser tests (existing and new) and unit tests pass.
- ✅ The Phase 0 comparison on 3 real lessons shows the new notes are at least as good, judged by you, for every phase that is turned on by default. (2026-12-07: kept.)
- One real lesson captured on each site after the extension changes.
- README and `docs/design/live-capture-plan.md` updated.
