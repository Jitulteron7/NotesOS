# Cost reduction plan

**Status (2026-12-06):** phases 0–5 and 7 are built and tested (41 tests). Phase 6 was measured and dropped (see below). Phase 7 uses Anthropic's Batches API, because Vertex AI's Claude docs have no batch API. Real-dollar savings are still to be measured on a real run.

Goal: lower the Claude bill per course **without changing the notes' quality**.
Baseline estimate for a 10-hour course: about $20–30 through the extension, about $12–14 from YouTube or a download.
Target: about $8–12 through the extension, about $6–7 offline.

Rules for every phase:
- Opus 5.5 at medium effort still writes every section's notes.
- Each phase ships with tests that use a fake Claude client and count the calls. No API money is spent in tests.
- Phase 0 goes first, so every later phase is measured in real dollars and not only estimated.

---

## Phase 0 · Cost logging and a cost limit (first)

**Why:** we can't see what anything costs today. Every later phase needs this to prove it worked.

- New `notesos/usage.py`:
  - `record(job_dir, kind, model, usage)` appends one line per Claude call to `jobs/<id>/usage.jsonl`. It stores input, output, cache-read and cache-write tokens, and `kind` (section, overview, chapters, course).
  - A small price table in config (per model: input, output, cache read, cache write; per million tokens) turns tokens into $.
- `llm._call` takes a `kind` and the job folder, and records `resp.usage` after every call, retries included.
- At the end of a job, print one line: `Claude: 7 calls · 61k in / 24k out · ≈ $0.73`.
- `status.json`, the server status and the popup show the lesson's cost.
- New `notesos cost [job|course]` prints a per-job or per-course total.
- **Cost limit:** before writing sections, estimate the cost from the number of sections and images, using the average per section from past `usage.jsonl` files (or a fixed default the first time). If the estimate is over `cost_warn_usd` (default $5):
  - the CLI asks before going on;
  - the server logs a warning and carries on.

**Files:** `usage.py` (new), `llm.py`, `pipeline.py`, `course.py`, `server.py`, `cli.py`, `config.py`, `extension/popup.js`.
**Tests:** usage is recorded on success and on retry; the cost formula; the warning appears.

## Phase 1 · Only rewrite sections that changed (largest waste in live capture)

**Today:** when anything new is captured (watching more, "Make notes now" and then carrying on, "Capture again"), `run_captured` deletes **every** section note, the overview and the chapters, and pays for all of them again.

**Change:**
1. **Each section is cached by what goes into it, not by its number.** Key = hash of the model, effort, style, screenshot setting, language, start and end, chapter, transcript text, and the ids of the candidate frames. Frame ids are already timestamps (`f00123`), so they stay the same across rebuilds. Unchanged sections are reused for free.
2. **Fixed 8-minute grid for captured lessons.** Today the section length is `duration / round(duration / 8 min)`, so when the lesson gets longer *every* boundary moves and every key changes. Captured lessons will use 0–8, 8–16, … instead, with the last section absorbing up to 12 minutes. Watching more then changes only the last section.
3. **The overview and topic chapters** are cached by a hash of the section notes they summarise. They are only re-made when a section actually changed.
4. On a new capture, `run_captured` clears only the local, free files (`transcript.json`, `frames/`, `frames.json`), not `sections/` or the overview.
5. `--redo-notes` / "Capture again" with a deliberate reset still clears everything, as it does today.
6. Section cache files no longer in use are deleted after a successful run, so the folder doesn't grow forever.

**Files:** `pipeline.py`, `chunk.py`, `llm.py`.
**Tests:**
- Capture 10 minutes, make notes, capture 5 more: only one section call is made.
- Same inputs: zero calls.
- Setting changed (style or model): all sections are re-made.

## Phase 2 · Course book: no Claude call after every lesson

**Today:** after each finished lesson (once the course has 2 or more), the server rebuilds the course book. The lesson list changes every time, so the course overview call runs again: about 60 calls for a 60-lesson course.

**Change:**
- After each lesson, rebuild the book page **without** a new Claude call. The lesson pages are added at once, and the last course overview is kept, with a small "summary covers N of M lessons" note.
- Re-write the course overview only when you ask:
  - a **"Refresh course summary"** button in the popup (and on the book page through the local server);
  - `notesos course`, which always refreshes.
- Optional automatic refresh when the course grows by a lot since the last summary (for example 5 lessons or 50%). This keeps the call count to about 6–8 per course instead of 60.

**Files:** `course.py` (a `refresh_overview` flag), `server.py` (new `POST /courses/{name}/refresh`), `extension/popup.js`, `html.py` (the note).
**Tests:** finishing a lesson makes zero course calls; a refresh makes one; a big jump in lessons triggers one.

## Phase 3 · Short lessons: one call instead of two

**Today:** a lesson that fits in one section still makes two calls: the section notes, then an overview that re-reads those notes.

**Change:** when a lesson has exactly one section, use one combined schema (`SectionNotes` plus the `Overview` fields: TL;DR, takeaways, glossary, review questions) in the single section call. Write both `sections/<key>.json` and `overview.json` from it. The prompt adds the overview instructions to the section prompt. The images and transcript are sent only once.

Most course lessons are 3–12 minutes, so through the extension this removes roughly half of all calls.

**Files:** `llm.py` (new `LessonNotes` model, a branch in `write_sections` / `write_overview`), `pipeline.py`.
**Tests:** a one-section lesson makes 1 call and renders the same page structure (TL;DR, glossary, questions present); a multi-section lesson still makes N + 1 calls.
**Quality check:** run once on one real short lesson and compare it side by side with the existing two-call notes.

## Phase 4 · Section sizing

- A lesson up to 12 minutes is never split. Today 12 minutes becomes two 6-minute calls, because `round(1.5) = 2`. This is folded into the Phase 1 grid.
- Very short tail sections (under 60 s) are already folded in; I'll raise that to 2 minutes.
- Longer sections (10 minutes instead of 8) mean fewer calls and fewer repeated instructions, but more material per call. That is an **experiment after Phase 0**, not a default change.

**Files:** `chunk.py`. **Tests:** the boundary cases (11:59, 12:00, 12:01, 16:30).

## Phase 5 · Skip progressive slide builds

**Today:** frames already skip repeats of the same slide across the whole video. A slide that builds up bullet by bullet still produces several near-identical frames in a row, each sent as a separate image of about 790 tokens. Claude normally keeps only the last one.

**Change:** in `frames_for`, when frames in a row are close (small phash distance) and the later one has more detail, keep only the latest one, the complete slide.

**Quality check, free:** replay the filter on the existing jobs in `jobs/`. Every frame Claude actually chose before must still be sent. If any is dropped, tighten the threshold until none is.
**Files:** `frames.py`. **Tests:** a build sequence collapses to its final frame; different slides are untouched.

## Phase 6 · Prompt caching — measured, dropped

Measured with count_tokens on Vertex: the part every section request shares is 432 tokens (system prompt and guides), about 790 if the output schema counts too. That's above Opus 5.5's 512-token caching minimum, but caching it saves at most $0.003 per call, about $0.25 per 10-hour course. With 4 sections starting at once, and lessons minutes apart in live capture, many calls would pay the 1.25× cache-write fee without ever reading it back, so it could even cost more. Not built.

### Original idea

Reorder each section request so that everything that is the same for every section comes first: system prompt, style guide, screenshot guide, language, output format. Mark the end of that block as cacheable. The section-specific parts (title, time range, frames, transcript) follow it.

**Check first:** caching only works above a minimum prompt length for the model. If the fixed part is shorter than that (likely, at about 1–2k tokens), caching gives nothing and this phase is dropped. Phase 0's logs show `cache_read_input_tokens`, which settles it. Expected saving if it applies: small (about $0.50–1 per 10 hours).

**Files:** `llm.py`.

## Phase 7 · Half-price batch processing for offline jobs (YouTube / downloads)

Offline jobs don't need answers within seconds, so their section calls can go through a batch API at about 50% off. Live capture through the extension stays on normal calls.

**Decision needed before building:**
- **A. Vertex AI batch prediction for Claude.** It stays on your current Google Cloud billing. I need to confirm it's offered for Opus 5.5 in your region, and how jobs are submitted (Cloud Storage or BigQuery input).
- **B. Anthropic Message Batches** through the direct Anthropic API. This needs an `ANTHROPIC_API_KEY` and separate billing.

**Design (either option):**
- `notesos run --batch` (or `batch: auto` in config for CLI runs) submits every section that isn't cached as one batch job.
- It shows progress while it waits and saves the batch id in the job folder, so stopping and re-running picks the same batch back up.
- When the batch is done, it writes the section files, then makes the overview as one normal call.
- It falls back to normal calls if batch submission fails.

**Files:** `llm.py` (or a new `batch.py`), `pipeline.py`, `cli.py`, `config.py`.

---

## Experiments after Phase 0 (each tried on one real lesson and compared side by side before adopting)

| Experiment | Expected saving | Risk |
|---|---|---|
| Overview and chapter calls at low effort | 10–15% of those calls | Low: they summarise finished notes |
| Sonnet 5.5 for the overview and course summary only | About half of those calls | Low–medium |
| 10-minute sections instead of 8 | Fewer calls, less repeated overhead | Medium: more material per call |
| Send at most 6 frame candidates instead of 8 | About 1.5k input tokens per section | Medium: only if the logs show the 7th and 8th are almost never chosen |

## Order, size and expected effect

| Phase | Size | Saving (10-hour course) |
|---|---|---|
| 0 Logging and limit | S | Measurement; prevents surprise bills |
| 1 Per-section cache | M | Up to 100% of a rebuild; typically $1–5 |
| 2 Course book on demand | S | About $5–9 (extension) |
| 3 One call for short lessons | M | About $4–6 (extension) |
| 4 Section sizing | S | About $1–3 (extension) |
| 5 Progressive slides | S | About $0.50–1 |
| 6 Prompt caching | S | $0–1 (only if over the minimum) |
| 7 Batch | M | About half of offline jobs (about $6–7) |

Phases 0–5 change no settings you've chosen and need no new account. Phase 7 waits on the A/B decision above.

## Done means

- All existing tests still pass, plus the new call-count tests for each phase.
- One real lesson (captured) and one short YouTube video run end to end. Their `usage.jsonl` costs are compared with the baseline run made right after Phase 0.
- The README gets a short "What it costs" section with `notesos cost`.
