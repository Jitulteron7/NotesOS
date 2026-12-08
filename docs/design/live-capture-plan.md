# Plan: notes from videos you can't download (live capture)

**Goal:** while you watch a lesson on Udemy, Coursera, DeepLearning.AI (or any site with an HTML5 `<video>`), capture the screen and transcript as you go, then produce the same notes Notes OS makes today: book reader, `notes.md`, screenshots, flashcards.

**Idea in one line:** after the download step, the pipeline only needs *screenshots with times*, a *transcript with times*, and a *title*. A Chrome extension collects those while you watch. A local server stores them and runs the existing pipeline from the frames step onward.

```
Course tab ──► Chrome extension ──► notesos serve (localhost:8765) ──► existing pipeline ──► notes/<course>/<lesson>/
   <video>       screenshots + captions      jobs/cap-<id>/                group → sections → notes → overview → render
```

---

## 1. Components

### 1.1 Chrome extension (`extension/`, Manifest V3)

| File | Job |
|---|---|
| `manifest.json` | Permissions: `tabs`, `storage`, `offscreen`, `tabCapture` (M5). Content scripts on all sites (needed to notice videos by themselves). Host permission for `http://127.0.0.1:8765/*`. |
| `content.js` | Finds the main `<video>` (largest one that is playing). Listens for `play`, `pause`, `seeked`, `ratechange`, `ended`. Reports `currentTime`, `duration` and the video's on-screen rectangle. Detects lesson changes in single-page apps (URL changes without a reload). Shows the "Start notes?" prompt (1.4). |
| `prompt.js` | The in-page prompt card, drawn inside a shadow DOM so the site's CSS can't change how it looks. |
| `sites/*.js` | One small adapter per site: lesson title, course name, and where captions live. `generic.js` covers any other site. |
| `background.js` | Service worker. Saves the frames `content.js` reads from the video when the picture changes (see docs/design/screenshot-quality-plan.md, Phases 1–2); where that isn't allowed, every `frame_interval` seconds: `chrome.tabs.captureVisibleTab` → crop to the video rectangle (OffscreenCanvas) → JPEG. POSTs to the server with the video time. Sends captions, the timeline of changes and lifecycle events. |
| `popup.html/js` | Status (site detected · capturing · N frames · captions found yes/no), a Pause/Resume capture button, **Make notes now**, and **Open notes** once they're ready. |
| `options.html/js` | Server URL and access token. |

**Why `captureVisibleTab` and not drawing the `<video>` onto a canvas:** drawing the video fails for cross-origin video (the canvas becomes unreadable) and for DRM video. A tab screenshot works on most players. Limits: Chrome allows at most 2 calls a second, and the tab has to be the one in front.

**Captions:** see 1.5.

### 1.2 Local server: `notesos serve` (new `notesos/server.py`)

- FastAPI + uvicorn. Listens on `127.0.0.1` only.
- On its first run it creates a random token and saves it to `~/.notesos/token`. You paste the token into the extension's options once. Every request has to carry it.
- Lesson **job id** = `cap-` + hash of the lesson URL, so reopening a lesson resumes the same job.

| Endpoint | Body | Effect |
|---|---|---|
| `GET /health` | – | Lets the popup show whether the server is running |
| `POST /sessions` | `{url, title, course, site, duration}` | Creates or resumes `jobs/cap-<id>/`, writes `source.json` |
| `POST /sessions/{id}/frames` | JPEG + `t` (video seconds) + `scene` | Saves `frames_raw/t{milliseconds:09d}.jpg`; removes any screenshot within 1 s, and for timer screenshots (`scene` false) any other in the same `frame_interval` slot |
| `POST /sessions/{id}/scenes` | `{spans: [{id, start, end, changes}]}` | Timeline of picture changes, one span per stretch of continuous playing; saved to `scenes.json` |
| `POST /sessions/{id}/captions` | `[{start, end, text}]` | Merges into `captions.json`, keyed by start time |
| `POST /sessions/{id}/audio` | WebM chunk + start time (phase 4) | Saves the chunk for Whisper |
| `POST /sessions/{id}/finish` | – | Runs the pipeline in a background thread |
| `GET /sessions/{id}` | – | `{state: capturing\|working\|done\|error, frames, caption_segments, notes_path, error}` |
| `GET /notes/...` | – | Serves `notes/` so the popup can open `notes.html` |

Replacing the screenshot in the same slot means rewatching a part **replaces** its screenshots instead of adding duplicates. Pauses produce no frames. Seeking leaves gaps.

### 1.3 Pipeline changes (existing `notesos/` code)

| File | Change |
|---|---|
| `ingest.py` | `Source` gets `kind: "video" \| "capture"` and `video_path: str \| None`. Capture jobs read `source.json` (written by the server). No download step. |
| `transcribe.py` | For `kind == "capture"`: build `transcript.json` from `captions.json` (cleaned up with the existing `_merge_short`). Otherwise use Whisper on the saved audio chunks, shifting each chunk's times by its video start time. |
| `frames.py` | If `frames_raw/.done` is missing and `kind == "capture"`, skip ffmpeg. The time comes from the file name (`t<ms>.jpg`). `_group` sorts by time and **ends a group at any gap** (unwatched or skipped part), so a skip never counts as "stayed on screen". `_select` stays the same. |
| `pipeline.py` | `run_captured(job_dir, cfg)`: same stages, starting from the capture input. `run()` stays as it is. |
| `render.py` | `_link`: no `&t=` link for non-YouTube URLs (the sites don't support it). Plain timestamps plus a link to the lesson page. `_front` shows site, course and lesson URL. Output folder is `notes/<course-slug>/<lesson-slug>/`. |
| `cli.py` | New subcommand `notesos serve [--port 8765]`. Also `notesos finish <job-id>` to rerun notes for a captured job. Existing usage doesn't change. |
| `config.py` | `capture_port: 8765`, `capture_auto_finish: true`, `capture_min_watched: 0.8`. |
| `pyproject.toml` | Add `fastapi`, `uvicorn`, `python-multipart`. |

No changes to `llm.py`, `chunk.py` or `html.py`. They already get sections and frame candidates.

### 1.4 Automatic "Start notes?" prompt

The extension watches every page by itself. You don't need to open it first.

**When it asks.** The content script runs on all pages and asks only when a video looks like a lesson:
- a `<video>` **starts playing** (or a `<video>` is ready on a known course site),
- it is **large**: at least 400×225 on screen, or fullscreen,
- it is **long**: `duration` ≥ 2 minutes, or unknown (a stream),
- it is **not an ad or a muted preview**: not muted on autoplay, not inside a known ad container.

Pages that are open but don't meet these conditions get no prompt.

**What it shows.** A small card in the top-right corner of the page:

```
┌────────────────────────────────────────────┐
│ 📝 Make notes from this video?               │
│ “Lesson 3 – Gradient Descent” · Coursera    │
│ [Start]  [Always on this site]  [Not now]  ⌄ │
│                          ⌄ Never on this site │
└────────────────────────────────────────────┘
```

- **Start:** begin capturing this lesson. The card shrinks to a small "● Recording notes · Pause · Make notes now" pill.
- **Always on this site:** start right away, and from now on start automatically on this site with no question (a short "Recording notes" toast still shows).
- **Not now:** don't ask again for this lesson.
- **Never on this site:** stop asking on this site. Undo it in the options page.
- The card hides by itself after 15 s if ignored, which counts as "Not now". The video keeps playing the whole time; the card doesn't pause it.
- If the server isn't running, the card says "Start `notesos serve` first" with a **Retry** button.
- Choices are kept in `chrome.storage.sync`.
- The toolbar icon shows **REC** while capturing.

**Why a card in the page and not the extension's popup:** Chrome only opens an extension's popup when you click the toolbar icon. An extension can't reliably open it by itself. A card drawn by the content script always works, is visible in fullscreen, and doesn't steal focus.

**Next lesson.** When the site moves to the next lesson (same course, new URL), capture continues on its own if you pressed Start on the previous lesson. You get a toast instead of a new question.

### 1.5 Where the transcript comes from

**Nothing is downloaded.** Audio is recorded only when the video has no captions. In order of preference:

1. **Captions the player has already loaded (`video.textTracks`).** To show subtitles, the player itself already fetches a caption file (WebVTT) with every line and its time. The extension reads that file from the page; it doesn't fetch anything new. Setting the track to `hidden` makes the browser load it without showing subtitles on screen. Result: the **whole lesson's** transcript at once, even parts you skip. Coursera and DeepLearning.AI usually work this way.
2. **The site's transcript panel.** Udemy, Coursera and DeepLearning.AI have a "Transcript" tab that shows the whole text with times. The site adapter reads it from the page. It covers players that draw subtitles themselves instead of using `<track>`. Also the whole lesson at once.
3. **Subtitles as they appear on screen.** If the player draws subtitles in the page, a `MutationObserver` collects each line with `currentTime`. This covers only the parts you actually watch, with subtitles on.
4. **No captions at all → record the tab's audio** (M5). `chrome.tabCapture` records only this tab's sound while the video plays, never the microphone. The server transcribes it on your Mac with Whisper, as Notes OS already does for local files. Each continuous stretch of playing is recorded with the video time it started at, so pausing and seeking still give correct times. Chrome shows its own "this tab is being shared" marker while recording.

The popup and the pill show which source is in use ("Captions: from player", "from transcript panel", "recording audio").

---

## 2. When a lesson becomes notes

- **The video ends** (`ended` event) → the extension calls `/finish`.
- **You move to the next lesson** → finish the previous one if at least `capture_min_watched` (80%) of it was captured. Otherwise keep it open, and the popup shows "partially captured".
- **You click "Make notes now"** → finish right away, whatever is captured so far.
- After finishing, the popup shows progress and an **Open notes** button. Finishing again later (more watched) rewrites the notes, using the same caching as `--redo-notes`.

---

## 3. Edge cases

| Case | Handling |
|---|---|
| **DRM video (black frames)** | If ≥ 3 frames in a row have near-zero brightness while playing, stop sending frames. The popup shows "screenshots blocked by this player; notes from transcript only". We don't try to get around DRM. |
| Player controls or mouse over the video | Hide the cursor isn't possible. Frames are grouped by perceptual hash, and the most detailed frame of each group wins. Good enough. Optional: skip a frame if the mouse moved in the last 2 s. |
| Tab in the background or window minimised | Capture pauses, and the popup says so. Captions from `textTracks` still cover the whole lesson. |
| Fullscreen | The video rectangle is the whole viewport. Works the same. |
| Playback at 1.5× / 2× | Times come from `currentTime`, so the timeline is right. At 2× the interval in video seconds stays 4 s, and screenshots are taken every 2 s of real time. That's within the 2-per-second limit. |
| Server not running | The popup shows "Start the server: `notesos serve`". The extension keeps the last ~50 frames in memory and sends them when the server is back. |
| Quizzes, readings, notebooks (no video) | Ignored in v1. |

---

## 4. Milestones

| # | Milestone | Done when |
|---|---|---|
| **M1** ✅ | **Pipeline accepts captured input.** `Source.kind`, capture branches in transcribe/frames, `run_captured`, render tweaks. | A fake capture job (frames copied from an existing job + captions JSON) produces the same kind of `notes.html` with `notesos finish <id>`. |
| **M2** ✅ | **`notesos serve`.** Endpoints, token, background finish, status. | `curl` scripts can create a session, upload frames and captions, finish it, and get notes. |
| **M3** ✅ | **Extension MVP (generic site).** Video detection, the automatic "Start notes?" card with per-site choices, timed screenshots, `textTracks` captions, popup, auto-finish. | On a local test page (`extension/test/page.html` playing one of the mp4s here, with a `.vtt` track), watching produces notes that match running Notes OS on the same file. |
| **M4** 🟡 | **Site adapters.** Udemy, Coursera, DeepLearning.AI: titles, course names, transcript panel, on-screen subtitles, SPA lesson changes, DRM detection. | One real lesson on each site gives readable notes, or a clear "transcript only" message where the video is DRM-protected. |
| **M5** ✅ | **Audio fallback.** `tabCapture` → offscreen `MediaRecorder` → chunks per continuous play run → Whisper with time offsets. | A lesson with no captions still gets a transcript. |
| **M6** ✅ | **Course book.** `notesos course <course>` merges finished lessons into one `notes.html`, with one part per lesson and an overall overview and glossary. | A 5-lesson course reads as one book. |

M1–M3 is the usable core, and it's built: the test lesson in `tests/extension/` goes from the prompt to finished notes.

**M4 status (built; checked on simulated pages, not yet on the real sites):**
- Course and lesson names come from the URL (`/course/<course>/learn/lecture/<id>`, `/learn/<course>/lecture/<id>/<lesson>`, `/courses/<course>/lesson/<id>/<lesson>`), with the page's own titles where found (Udemy).
- Videos are found inside players' shadow DOM (e.g. `<mux-player>`) and same-origin iframes, with the screenshot crop adjusted for the iframe's position.
- **Captions, changed from 1.5:** instead of reading each site's transcript panel (which changes often and, on some sites, has no times), the extension notices the caption file (`.vtt`/`.srt`) the player downloads to show subtitles, reads the same file, and sends its lines. It works the same on every site and gives the whole lesson's timed transcript. Thumbnail-sprite `.vtt` files are ignored. `<track>` captions still work as before.
- Not handled: video in a *cross-origin* iframe (e.g. an embedded Vimeo player); subtitles drawn only on screen with no caption file. Neither is expected on the three target sites.
- Real DeepLearning.AI lesson page inspected (Dec 2026, signed out; free lessons play without an account): plain `<video>` with `<track>`s in four languages pointing at HLS subtitle playlists (`.m3u8` → one whole-lesson `.vtt`). The player switches tracks back off, so `textTracks` gives nothing; the extension now hands the English track's file to the service worker, which reads playlists too. Caption files in other languages (the viewer turned on Spanish CC) are skipped. Course name comes from the tab title.
- Real Udemy lesson inspected (signed in): `<video>` in the page itself (no iframe), no `<track>`; the player downloads the English `.vtt` from `vtt-c.udemycdn.com/…/en_US/…` on load (plus a `thumb-sprites.vtt`, ignored). Course and lesson names from the page matched. Udemy adds `?start=<s>` to resume, so lesson addresses now drop the hash and position/tracking parameters (`start`, `t`, `utm_*`…): same lesson, same job.
- Real Coursera lesson inspected (signed in): `<video>` with an English `<track>` (`subtitleAssetProxy…?fileExtension=vtt`); setting it to `hidden` loads the cues. Course name now read from the lesson page's link to the course home (the slug gave "Packt Agentic Ai For…"). Lessons can be 35 s long, so on known course sites the minimum video length is 30 s (120 s elsewhere).
- Still to do: one full capture on each real site with the extension loaded.

**M5 status (built; checked in a test browser):**
- Chrome only lets an extension use `tabCapture` after you click its toolbar button (or open its popup) on that tab; the in-page card doesn't count. So the first choice is now `video.captureStream()` in the content script: it records only the video's own sound, needs no click, and shows no "sharing" banner. Pieces go to the service worker as base64 and are uploaded like screenshots (queued while the server is down).
- Fallback for players that refuse `captureStream` (DRM, cross-origin media): `tabCapture` → offscreen document → `MediaRecorder`, which works once you've opened the Notes OS popup on that tab; the pill says so.
- Recording starts after 8 s of capturing playback with no captions, and stops if captions turn up (captions win). A piece ends on pause, seek, speed change, buffering, or after 60 s; each piece's start is the video time when recording actually began.
- Server: `POST /sessions/{id}/audio` (`t`, `rate`, WebM) → `jobs/<id>/audio/a<ms>.webm` + `.json`; the same start replaces the piece. `transcribe.py` maps Whisper's times as `t + s × rate`; where rewatched pieces overlap, the earlier piece wins.
- Checked: 3 pieces (1.5×, after a pause, after a seek) → Whisper text matched the reference transcript at the same video times 98%. Not checked: the `tabCapture` fallback, and a real site with no captions.

---

## 5. Testing

- **Unit:** frame grouping with gaps and rewatches (slot naming, a group ending at a gap). Merging captions. `Source` round trip for capture jobs.
- **Same result as today:** split an existing local video into 4 s frames + captions, send them through the capture path, and compare chapter count and chosen screenshots with the normal run.
- **Manual:** the local test page first. Then one lesson on each site, including pause, seek back, 1.5× speed, a background tab, and fullscreen.

---

## 6. Risks and limits

- **DRM:** some Udemy (and possibly other) courses give black screenshots. Those lessons get notes from the transcript only.
- **Site changes:** a site can change its page and break an adapter. `generic.js` (`<video>` + `textTracks`) is the fallback, so title or transcript-panel bugs degrade the result instead of stopping it.
- **Terms of service:** these platforms forbid recording or redistributing their content. This tool is for your own study notes. Don't share the screenshots or notes publicly.
- **Chrome only** for v1. Edge and Brave should work as-is, since they're Chromium. Safari and Firefox aren't planned.

**M6 status (built):**
- `notesos course` lists courses; `notesos course "<name or part>"` writes `notes/<course>/index.html` (book reader, one page per lesson: "Lesson 2 of 5"), `course.md` and `flashcards.tsv`.
- Lessons are the finished captured lessons of that course (`status.json` done), in the order they were first watched (earliest screenshot). Course names that slugify the same are one course.
- Each lesson page reuses the lesson's own notes and images (no copies): its chapters, its TL;DR as an intro, a link to its own notes and the lesson page. Its own title page, contents, glossary and review questions are left out; the course has one Claude call for a course overview, a merged glossary and review questions that connect lessons, cached in `course-overview.json` until the lessons change.
- `notesos serve` refreshes the book after each lesson's notes finish, once the course has two or more lessons; the popup shows a **Course book** button.
- Checked: 22 Python tests; a real three-lesson book (one Claude call) looked right in the browser, all images loading from the lesson folders.
