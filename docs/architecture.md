# Architecture

Notes OS has two ways in and one pipeline:

```
YouTube URL / video file ──► notesos (CLI) ───────────────────┐
                                                             ├──► pipeline ──► notes/<title>/
Lesson in Chrome ──► extension ──► notesos serve (HTTP API) ──┘
```

Both write to `jobs/<id>/` (a cache of every step) and `notes/` (the result). The Python backend is the same whether it runs natively or in Docker. The extension always runs in Chrome. The command-line app is `notesos` ([CLI reference](cli.md)): `make`, `shell`, `serve`, `finish`, `course`, `cost`, `setup`, `doctor`, and `update`.

## Repository layout

| Path | What's there |
|---|---|
| `notesos/` | The Python package: CLI, pipeline, capture server |
| `extension/` | Chrome extension (Manifest V3), plain JavaScript, no build step |
| `tests/` | Unit tests (`pytest`, no Claude calls); `tests/extension/` browser tests; `tests/quality/` notes comparisons |
| `docs/` | This page, the [CLI](cli.md), [setup](setup.md), [extension](extension.md) and [cost](cost.md) guides, and `docs/design/` (the design plans written while building each feature) |
| `Dockerfile`, `docker-compose.yml` | The backend image |

## How it works

1. **Ingest**: downloads with yt-dlp (plus captions and chapters), or uses the local file.
2. **Transcribe**: uses YouTube captions when available, otherwise Whisper runs locally.
3. **Frames** (ranked also by readable text and the speaker pointing at the screen, `smart_ranking`, on by default; optional: `skip_intro_outro` and `skip_course_repeats` leave out title/end cards and slides already in another lesson of the course): takes a frame whenever the picture changes and settles (at least one every 12 s), groups identical frames, keeps visuals that stay on screen and have fine detail (slides, code, diagrams), sends those with small text to Claude at full size (up to 1920 px, the rest at 1024), and crops each to its content: black borders trimmed, and a slide shown beside a webcam box cut to just the slide (`crop: bars` or `off` in config.yaml to turn that down). A slide that builds up bullet by bullet is kept once, in its finished state.
4. **Sections**: splits by YouTube chapters or every ~8 minutes. A video of 12 minutes or less is one section.
5. **Notes**: each section's transcript and candidate frames go to Claude in parallel; Claude writes the notes and chooses which frames to include and where.
6. **Overview**: one more call writes the TL;DR, takeaways, glossary and review questions. A one-section video gets these in the same call as its notes.

Every step saves its result in `jobs/<video-id>/`. If a run stops, run the same command again and it continues where it left off. In a terminal each step shows a progress bar (download, transcription, screenshots, sections written) and is ticked off with how long it took; piped output and `notesos serve` print plain lines. Ctrl-C stops after the sections Claude is already writing are saved (they are paid for); press it again to quit at once. Each section's notes are saved under a fingerprint of what was sent to Claude, so when you capture more of a lesson only the sections that changed are written again.

## The pipeline (`notesos/`)

`pipeline.py` runs these stages in order. Each saves its result in `jobs/<id>/`, so a rerun picks up where the last one stopped.

| Stage | Module | Does |
|---|---|---|
| Ingest | `ingest.py` | Downloads with yt-dlp (plus captions and chapters) or reads a local file |
| Transcribe | `transcribe.py` | YouTube or player captions, otherwise local Whisper (faster-whisper) |
| Frames | `scenes.py`, `frames.py` | Screenshot when the picture changes and settles; keep visuals that stay on screen |
| Clean up | `crop.py`, `skip.py`, `rank.py`, `ocr.py` | Crop to the slide, drop title cards and repeats, rank by readable text |
| Sections | `chunk.py` | Split by chapters or every `section_minutes` |
| Notes | `llm.py`, `models.py`, `batch.py` | One model call per section in parallel (or one batch), then an overview call |
| Render | `render.py`, `html.py` | `notes.md`, the HTML book or page, `flashcards.tsv` |

Around it:

| Module | Does |
|---|---|
| `cli.py` | The `notesos` command. Commands and flags: [CLI reference](cli.md) |
| `shell.py` | Interactive prompt (`notesos` with no arguments, or `notesos shell`) |
| `setup.py` | `notesos setup` and `notesos doctor` |
| `update.py` | `notesos update` and `notesos --version` |
| `config.py` | Settings from `config.yaml`, overridden by flags |
| `server.py` | FastAPI capture server for the extension |
| `course.py` | Course books that join a course's lessons |
| `models.py` | The AI model: any company Pydantic AI supports. The only file that uses it |
| `approval.py` | The yes before any paid call. `llm._call` and `batch.run_batch` refuse to run without one, so a new feature can't forget to ask |
| `ask.py` | The question itself: what is left to write, cost and time |
| `usage.py` | Cost and time of every AI call, in `jobs/<id>/usage.jsonl` |
| `util.py` | Small shared helpers (JSON files, logging, subprocess) |

## Capture server (`notesos/server.py`)

- Receives sessions, screenshots, captions, audio pieces and a timeline of picture changes, and stores them in `jobs/cap-<id>/`.
- When a lesson ends, it runs the same pipeline from the frames stage onward and serves the notes under `/notes`.
- Every request except `/health` and `/notes` needs the token from `~/.notesos/token`. A Host check guards against DNS rebinding; `allowed_hosts` adds names for a deployed server.
- Listens on `127.0.0.1` by default; `--host 0.0.0.0` (as in Docker) to be reachable from outside the process.

## Chrome extension (`extension/`)

| File | Does |
|---|---|
| `content.js` | Runs in every page: finds the lesson video, asks whether to make notes, decides when to take screenshots, collects captions, records sound when there are none |
| `background.js` | Service worker: takes and crops screenshots, talks to the server |
| `offscreen.js` | Hidden page that records the tab's sound (service workers can't) |
| `captions.js` | Parses WebVTT and SRT |
| `api.js` | Server URL and token, HTTP calls |
| `popup.*`, `options.*` | Toolbar popup and settings page |

Site-specific behavior (course name, lesson title, captions on Udemy, Coursera, DeepLearning.AI and YouTube) lives in `content.js`. The simulated pages in `tests/extension/sites/` show what each site's page looks like to it.

## Design history

`docs/design/` keeps the plans behind the bigger features: live capture, screenshot quality and cost. They explain why things work the way they do, but the code and this page are the current truth.
