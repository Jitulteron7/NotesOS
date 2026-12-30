<p align="center">
  <img src="docs/assets/banner.png" alt="Notes OS: turn any video or online course into study notes, with the screenshots that matter" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-blue.svg"></a>
  <a href="https://github.com/Jitulteron7/NotesOS/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Jitulteron7/NotesOS/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab.svg">
  <img alt="Chrome extension, Manifest V3" src="https://img.shields.io/badge/Chrome-Manifest%20V3-4285f4.svg">
  <img alt="Status: early" src="https://img.shields.io/badge/status-early%20(0.x)-orange.svg">
  <a href="CONTRIBUTING.md"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg"></a>
</p>

<p align="center">
  <b>Notes OS</b> turns a YouTube video, a video file, or a course lesson you watch in Chrome into study notes:<br>
  a TL;DR, chapters with the right screenshots, a glossary, review questions and Anki flashcards.
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/cli.md">CLI</a> ·
  <a href="#workflow">Workflow</a> ·
  <a href="#browser-extension">Browser extension</a> ·
  <a href="#what-it-costs">Cost</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#contributing">Contributing</a>
</p>

> **Status:** early (0.x). It works day to day, but flags and settings may still change. Notes are written by Claude by default, so you need an Anthropic API key or Claude on Google Cloud Vertex AI. [Other companies' models](#other-ai-models) work too, but only Claude has been tested on real videos.
>
> **Personal study only.** Downloading from YouTube is against YouTube's terms of service, and course sites have their own terms. Don't share notes or screenshots made from paid courses. See [PRIVACY.md](PRIVACY.md) for what is sent where.

## See it in action

https://github.com/user-attachments/assets/da7de50c-86b2-4d9c-b290-ea37ad3024eb

*The demo (1:22, with sound): notes from the command line, then from the Chrome extension. Slow parts are sped up, and the voice is AI-generated. It was recorded before the extension started asking "Make the notes?", with the cost, at the end of a lesson. Example video: "The Secret to Reliable AI Agents: System Design Principles" by [Soheib Kiani](https://www.youtube.com/watch?v=dQymWAUhCWQ).*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/reader-dark.png">
  <img src="docs/assets/screenshots/reader-light.png" alt="The Notes OS book reader: a contents sidebar on the left and one chapter, with its screenshot, on the right" width="100%">
</picture>

*The book reader: one chapter per screen, a contents sidebar, reading progress, and timestamps that link back to the video.*

Want to see a whole result before installing anything? The [sample notes](docs/demo/sample-notes/notes.md) were made by the real renderer from a made-up lecture, so no video, API key or course material is involved. Clone the repo and open `docs/demo/sample-notes/notes.html` in a browser to try the reader.

## Features

- **Three ways in.** A YouTube URL, a local video file, or a lesson you watch in Chrome (Udemy, Coursera, DeepLearning.AI, any page with an HTML5 video).
- **Screenshots that matter.** A frame is kept when the picture changes and settles (a new slide, the next bullet, code after it stops scrolling), ranked by detail and readable text, and cropped to its content. Repeats and intro cards can be skipped.
- **Notes you can study from.** A TL;DR, key takeaways, chapters with screenshots, a glossary and review questions, written by Claude section by section.
- **Several formats.** A book-style HTML reader, one scrolling page, Markdown, a Markdown file per chapter, and `flashcards.tsv` for Anki.
- **Course books.** Finished lessons of a course are merged into one book with a combined overview, glossary and questions.
- **Note settings in the browser.** Style, format, language, model and more, set once in the extension's options.
- **Private by design.** The server listens only on your machine and needs a token. Whisper runs locally. The only outside service called is the AI model you configure ([PRIVACY.md](PRIVACY.md)).
- **No surprise costs.** You see the cost and time and say yes before any notes are made. Every AI call is logged with its price, and batch mode halves the bill for videos you don't need right away.
- **Your choice of AI.** Claude through Anthropic or Vertex AI, or [another company's model](#other-ai-models): ChatGPT, Gemini, Amazon Bedrock, OpenRouter, Ollama and more.
- A **Docker image** for the CLI and the capture server.

## Quick start

On macOS or Linux:

```bash
curl -LsSf https://raw.githubusercontent.com/Jitulteron7/NotesOS/main/install.sh | sh
```

Then, in any folder:

```bash
notesos "https://www.youtube.com/watch?v=VIDEO_ID"
notesos                                        # or a prompt to paste links and drop video files into
```

The installer ([install.sh](install.sh)) does four things:
- **uv:** installs [uv](https://docs.astral.sh/uv/) if it's missing. uv fetches Python and NotesOS's packages into a folder of their own, so nothing else on your machine changes.
- **The command:** installs `notesos` in `~/.local/bin`, and adds that folder to your PATH if it isn't there yet. uv does this by editing your shell profile, so open a new terminal window afterwards.
- **ffmpeg:** installs it with Homebrew if it's missing. On Linux it tells you the command to run instead.
- **Setup:** starts [`notesos setup`](#setup).

| | |
|---|---|
| Update NotesOS (and yt-dlp, which YouTube changes keep breaking) | `notesos update` |
| Which version | `notesos --version` |
| Uninstall | `uv tool uninstall notesos` (settings and cache stay in `~/.notesos`) |
| Install without the script | `uv tool install --python 3.12 git+https://github.com/Jitulteron7/NotesOS` |

Notes go next to the video file, or in the current folder for a link (see [Where files go](#where-files-go)).

To work on NotesOS itself, clone it instead:

```bash
git clone https://github.com/Jitulteron7/NotesOS.git && cd NotesOS
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/notesos setup
```

Inside the clone, notes land in `notes/<video-title>/`. Here `notesos update` runs `git pull`, then reinstalls; it won't pull while you have changes that aren't committed.

## Workflow

```mermaid
flowchart LR
    A["YouTube URL<br/>or video file"] --> D["Download and<br/>transcribe"]
    B["Lesson in Chrome<br/>(Udemy, Coursera)"] --> X["Extension sends<br/>screenshots and<br/>captions to<br/>notesos serve"]
    D --> F["Pick the<br/>frames that<br/>matter"]
    X --> F
    F --> N["Claude writes<br/>each section"]
    N --> O["Overview:<br/>TL;DR, glossary,<br/>questions"]
    O --> R["Book, Markdown,<br/>Anki flashcards"]
```

Every step saves its result, so a run that stops picks up where it left off. [How it works](#how-it-works) has the details of each step.

## Setup

`notesos setup` runs at the end of the install, and is also offered the first time you run `notesos` in a terminal. It asks four things and saves them in `~/.notesos/config.yaml`:

1. **Which AI, and how to reach it.** For Claude, paste an Anthropic API key (create one at https://platform.claude.com/settings/keys; it's kept in your Mac's Keychain, never shown), sign in in the browser with `ant auth login` (no key to copy; setup offers to install `ant` with Homebrew), or use Google Vertex AI (project, region, and a service-account file or your `gcloud` login). An `ANTHROPIC_API_KEY` already in your environment is found and can be kept; it wins over the saved key while it's set. If you also use Claude Code and pick the browser sign-in: when Claude Code warns that its own login is ending, run `/login` there first, or it may switch to this sign-in and bill your Console organization.
2. **Which model**, with what an hour of video costs on each. Opus is the default.
3. **Where notes go**: next to each video, one folder (`~/Documents/NotesOS`), or a folder you choose.
4. **ffmpeg** (needed) and **tesseract** (optional; better screenshot picks), offering `brew install` for missing ones.

It checks the sign-in and that the model is available to your account for free (it lists models). Vertex AI has no free check, so setup asks before sending one tiny test message (well under $0.01). Nothing is saved until the end; Ctrl-C leaves everything as it was. Run it again any time to change answers; other settings in the file are kept.

`notesos doctor` checks everything without changing anything and says how to fix what's missing; `--call` also sends a tiny test message, which shows the account has credits. In the prompt, `/setup` and `/doctor` do the same.

```
✓ ffmpeg        /opt/homebrew/bin/ffmpeg
✓ yt-dlp        2026.11.23
✗ Claude        no API key or sign-in found
                → notesos setup
```

A `config.yaml` in the folder you run `notesos` from (like this repo's) is used instead of `~/.notesos/config.yaml`; see `config.example.yaml` for every setting.

### Other AI models

Set `model` to `company:model` in `config.yaml`, or pass it with `--model`. `notesos setup` can also ask for the key and test the model.

| `model` | Needs |
|---|---|
| `claude-sonnet-5-5` (default) | Claude, through `provider: anthropic` or `vertex` |
| `openai:<model>` | `OPENAI_API_KEY` |
| `gemini:<model>` | `GOOGLE_API_KEY` |
| `vertex:<gemini model>` | the same Google Cloud settings as Claude on Vertex AI |
| `bedrock:<model>` | your AWS sign-in and `AWS_DEFAULT_REGION` |
| `openrouter:<model>` | `OPENROUTER_API_KEY` |
| `ollama:<model>` | [Ollama](https://ollama.com) running on this computer; free |
| `openai:<model>` with `api_base: <address>` | any service that copies OpenAI's API |

[Pydantic AI](https://pydantic.dev/docs/ai/models/overview/) makes the calls, so other companies it supports work the same way (some need an extra library; the error says which). The model has to read images and follow a fixed answer format. Check one with `notesos doctor --call`, then try a short video before a long one: notes quality differs a lot between models. Batch mode is only for Claude.

### With Docker

The image has Python, `ffmpeg` and `tesseract` in it, so the only thing to install is Docker. It runs the backend (the CLI and `notesos serve`); the Chrome extension still runs in your browser.

```bash
export ANTHROPIC_API_KEY=sk-ant-...        # or put it in a .env file next to docker-compose.yml
docker compose up -d --build               # starts notesos serve on http://127.0.0.1:8765
docker compose logs notesos                 # shows the token for the extension
docker compose run --rm notesos "https://www.youtube.com/watch?v=VIDEO_ID"
docker compose run --rm notesos lecture.mp4 # a video in this folder
```

Stop a native `notesos serve` first: both use port 8765. This folder is mounted at `/data` in the container, so `config.yaml`, `jobs/` and `notes/` are the same ones a native install uses, and paths to videos must be inside this folder. For Vertex AI, put the service-account file in `secrets/` (gitignored) and set `vertex_credentials: secrets/<file>.json` in `config.yaml`. On Linux, the container writes files as user id 1000.

To deploy the server elsewhere, run the same image with `--host 0.0.0.0`, a volume for `/data`, and HTTPS in front of it. Add the server's domain to `allowed_hosts` in `config.yaml` and set the extension's server URL to it. See [SECURITY.md](SECURITY.md).

## Use

```bash
.venv/bin/notesos "https://www.youtube.com/watch?v=VIDEO_ID"
.venv/bin/notesos ~/Movies/lecture.mp4 --style cheatsheet
.venv/bin/notesos url1 url2 file.mp4            # several at once
```

Or run `notesos` on its own for a prompt: paste YouTube links or drag video files from Finder into the terminal and press Enter. Each one shows its progress, then its cost and time, and asks before the notes are written, and the prompt comes back when the notes are done (Ctrl-C stops the current video and returns to the prompt).

Every command (`make`, `shell`, `serve`, `finish`, `course`, `cost`, `setup`, `doctor`, `update`) and every flag is in the [CLI reference](docs/cli.md). `notesos --help` and `notesos <command> --help` print the same list from the installed command.

```
╭───────────────────────────────────────────────────────────────────╮
│ NotesOS · claude-sonnet-5-5 · study notes                         │
│ Paste a YouTube link or drop a video file here, then press Enter. │
│ /help for commands · Ctrl-D to quit                               │
╰───────────────────────────────────────────────────────────────────╯
› ~/Downloads/week\ 1\ intro.mp4
```

| Command | What it does |
|---|---|
| `/model [name]` | which Claude model writes the notes, with each one's price for an hour of video |
| `/style`, `/language` | kind of notes (study, summary, cheatsheet); language to write them in (`auto`: the video's) |
| `/batch` | half-price batch mode on or off (needs an Anthropic API key) |
| `/youtube-login chrome` | reuse a browser's YouTube sign-in (also `--youtube-login` on the command line) |
| `/settings`, `/cost` | what's in use and where notes go; what Claude has cost so far |
| `/history`, `/open [n]`, `/redo n` | recent videos; open their notes; write them again |
| `/setup`, `/doctor` | change how Claude is reached, the model and the notes folder (saved); check everything |
| `/clear`, `/exit` | clear the screen; quit (or Ctrl-D) |

Commands also work without the slash (`help`, `clear`, `exit`). Settings changed at the prompt last for the session. Tab completes file paths and commands, and ↑ brings back earlier lines.

#### Videos that need a YouTube sign-in

Public and unlisted videos download without signing in. Age-restricted and members-only videos, or a "Sign in to confirm you're not a bot" check, need a signed-in viewer: `/youtube-login chrome` (or `--youtube-login chrome`, or `youtube_login: chrome` in the settings) reuses the YouTube sign-in already in that browser on this machine. No password is typed or stored; your Mac may ask to allow access to the browser's saved data.

Each video gets a folder named after it (see [Where files go](#where-files-go)):

- `notes.html` (format `book`): a reader with one chapter per screen, a contents sidebar, Previous/Next (or ← →), and read chapters ticked off.
- `notes.md`: everything in one file: TL;DR, key takeaways, contents, chapters with screenshots, glossary, review questions. Timestamps link to that moment on YouTube.
- `images/`: the screenshots used in the notes.
- `notes-share.html`: the notes with the screenshots inside the file. Send this one on WhatsApp or by email; `notes.html` on its own arrives without pictures. For notes made earlier: `notesos share notes/<folder>`.
- `flashcards.tsv`: review questions and glossary terms; import into Anki with File → Import.

### Where files go

It depends on where you run `notesos`:

| Run from | Settings | Cache (downloads, transcripts) | Notes |
|---|---|---|---|
| A folder with a `config.yaml` (like this repo) | that `config.yaml` | `jobs/` in that folder | `notes/` in that folder |
| Anywhere else | `~/.notesos/config.yaml` (optional) | `~/.notesos/jobs/` | next to the video file; for a YouTube link, the folder you're in; for lessons captured in the browser, `~/Documents/NotesOS/` |

`-o <folder>` (or `output_dir:` in the settings) always puts the notes there, and `-c <file>` uses another settings file. `NOTESOS_DIR=<folder>` makes a folder act like one with a `config.yaml` (the Docker image uses this for `/data`).

Copy `config.example.yaml` to `config.yaml` (or `~/.notesos/config.yaml`) to change defaults. Useful flags:

| Flag | What it does |
|---|---|
| `--format book,page,markdown,chapters-md` | How to read the notes (one or several; default `book`) |
| `--chapters time\|topic` | Chapters by time/YouTube chapters, or grouped by topic by Claude |
| `--style study\|summary\|cheatsheet` | How detailed the notes are |
| `--screenshots off\|slides\|important` | Which visuals to keep |
| `--notes-language English` | Write notes in another language |
| `--section-minutes 5` | Smaller sections = more detail |
| `--redo-notes` | Keep the download and transcript, rewrite the notes |
| `--fresh` | Start this video from scratch |

## Browser extension

For lessons you can't download (Udemy, Coursera, DeepLearning.AI and any page with an HTML5 video), the Chrome extension in `extension/` sends screenshots and captions while you watch, and a local server turns each lesson into the same notes. Design and roadmap: `docs/design/live-capture-plan.md`.

<table>
  <tr>
    <td align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/popup-recording-dark.png">
        <img src="docs/assets/screenshots/popup-recording-light.png" alt="The extension popup while a lesson is being recorded" width="300">
      </picture><br>
      <sub><b>Recording a lesson</b><br>screenshots and caption lines as you watch</sub>
    </td>
    <td align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/popup-done-dark.png">
        <img src="docs/assets/screenshots/popup-done-light.png" alt="The extension popup after the notes are ready, with Open notes, Remake notes and Course book buttons" width="300">
      </picture><br>
      <sub><b>Notes ready</b><br>open the notes or the course book, remake with new settings</sub>
    </td>
  </tr>
</table>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/options-dark.png">
    <img src="docs/assets/screenshots/options-light.png" alt="The extension options page with note settings: style, format, language, model and effort" width="560">
  </picture><br>
  <sub><b>Note settings</b>: defaults for every lesson, saved on your server. Changed values are tagged.</sub>
</p>

<sub>The screenshots show the real extension pages with demo data.</sub>

1. Start the server and keep it running: `.venv/bin/notesos serve` (prints a token).
2. In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and choose the `extension` folder.
3. In the extension's **Options**, paste the token and click **Save and test**. The same page has **Note settings**: style, format, language, model and the rest of the note options. What you save there is the default for every lesson you capture. It is stored in `~/.notesos/note-settings.json` on the machine running the server, and anything you leave alone keeps following `config.yaml`. The command line is unchanged.
4. Play a lesson. A card asks **Make notes from this video?** Click **Start** (or **Always on this site**). A pill shows it's recording; when the video ends, or you click **Make notes now**, it shows the cost and time. Click **Make notes** and **Open notes** appears when they're done; **Not now** leaves the lesson waiting in the popup. Moving on to the next lesson keeps recording.

The extension reads the captions the player has already loaded (its subtitle track, or the caption file it downloads) and takes a screenshot whenever the picture changes and settles (a new slide, the next bullet, code after it stops scrolling), read from the video itself at full size. Where the page can't read the video's pixels (DRM, video from another site), it screenshots the tab every 4 seconds of video instead. On Udemy, Coursera and DeepLearning.AI it also names the course, so lessons are grouped in `notes/<course>/`. Pages that were open before you installed the extension need a reload.

When two or more lessons of a course have notes, `notesos serve` also keeps a course book at `notes/<course>/index.html`: every finished lesson in the order you watched it, with a course overview, one merged glossary and review questions across lessons (the popup's **Course book** button opens it). To build it yourself:

```bash
.venv/bin/notesos course                   # list courses
.venv/bin/notesos course "machine learning" # build that course's book (name or part of it)
```

If a lesson has no captions at all, the extension records the video's sound instead (only that video, never the microphone), in pieces tied to the video time, and `notesos serve` transcribes it with Whisper on your Mac. If a player won't give its sound to the page, click the Notes OS toolbar button once on that tab and Chrome lets the extension record the tab's sound instead (Chrome then shows its "sharing this tab" marker).

```bash
.venv/bin/notesos finish cap-1a2b3c4d5e6f   # rebuild notes for a captured lesson by hand
```

Captured lessons are saved in `jobs/cap-<id>/`. Their notes go to `notes/<course>/<lesson>/`. The server listens only on your own machine (unless you deploy it, see Docker above), and every request except `/health` and `/notes` needs the token in `~/.notesos/token`.

## How it works

1. **Ingest**: downloads with yt-dlp (plus captions and chapters), or uses the local file.
2. **Transcribe**: uses YouTube captions when available, otherwise Whisper runs locally.
3. **Frames** (ranked also by readable text and the speaker pointing at the screen, `smart_ranking`, on by default; optional: `skip_intro_outro` and `skip_course_repeats` leave out title/end cards and slides already in another lesson of the course): takes a frame whenever the picture changes and settles (at least one every 12 s), groups identical frames, keeps visuals that stay on screen and have fine detail (slides, code, diagrams), sends those with small text to Claude at full size (up to 1920 px, the rest at 1024), and crops each to its content: black borders trimmed, and a slide shown beside a webcam box cut to just the slide (`crop: bars` or `off` in config.yaml to turn that down). A slide that builds up bullet by bullet is kept once, in its finished state.
4. **Sections**: splits by YouTube chapters or every ~8 minutes. A video of 12 minutes or less is one section.
5. **Notes**: each section's transcript and candidate frames go to Claude in parallel; Claude writes the notes and chooses which frames to include and where.
6. **Overview**: one more call writes the TL;DR, takeaways, glossary and review questions. A one-section video gets these in the same call as its notes.

Every step saves its result in `jobs/<video-id>/`. If a run stops, run the same command again and it continues where it left off. In a terminal each step shows a progress bar (download, transcription, screenshots, sections written) and is ticked off with how long it took; piped output and `notesos serve` print plain lines. Ctrl-C stops after the sections Claude is already writing are saved (they are paid for); press it again to quit at once. Each section's notes are saved under a fingerprint of what was sent to Claude, so when you capture more of a lesson only the sections that changed are written again.

## What it costs

Every AI call is logged with its tokens and price in `jobs/<id>/usage.jsonl`. Each run ends with a line like `Claude: 3 calls · 41k in / 9k out · ≈ $0.35`, and the extension popup shows each lesson's cost.

```bash
.venv/bin/notesos cost                      # every job, plus the total
.venv/bin/notesos cost cap-1a2b3c4d5e6f     # one job
.venv/bin/notesos cost "machine learning"   # one course (its lessons and course book)
```

Claude prices are Anthropic's list prices; Vertex AI bills separately and may differ. Other companies' prices come from the list that ships with Pydantic AI. Set `prices:` in config.yaml for other rates.

**You always say yes first.** Downloading, the transcript and the screenshots are free, so they're done first. Then Notes OS shows the cost and the time, and waits:

```
  10 sections to write · 3 already done · then the summary
  Cost: about $0.42–$0.68 with claude-sonnet-5-5 (from your past runs; list prices)
  Time: about 1–2 minutes
  Enter start · b batch, half price (usually done within an hour) · m model · n not now ›
```

- `n` spends nothing and keeps everything done so far. Remaking notes keeps the old ones until you say yes.
- `m` lists the models with this video's price on each. `b` appears when an Anthropic API key (or `ant auth login`) is available. With several videos, `a` says yes to all of them.
- Above `cost_warn_usd` (default $5), or when the model's price isn't known, Enter alone doesn't start: type `y`.
- Scripts and piped commands can't answer, so they show the estimate and stop with exit code 3. Add `--yes` to go ahead.
- In the extension, the same question appears on the lesson page. If you leave without answering, the lesson waits in the popup, where **Make all** says yes to every waiting lesson.
- If anything changes before your yes (more captured, another model or note setting), you get a new estimate.

**Half price for videos you don't need right away:** `notesos <url or file> --batch` sends all sections as one batch to Anthropic's Message Batches API at 50% of the normal price. Most batches finish within an hour (at most 24 hours). You can stop with Ctrl-C and run the same command later: it picks the same batch up again. Vertex AI's Claude docs offer no batch API, so this needs an Anthropic API key or `ant auth login` (`notesos setup`), billed by Anthropic rather than Google Cloud. Normal runs keep using `provider`. Lessons from the extension never use batch.

The course book is rebuilt after every finished lesson for free. A new course summary is due only when the course has grown a lot (5 more lessons, or 50% more); its cost is then part of that lesson's question. You can also ask for one with **Refresh course summary** in the popup or `notesos course`; both show the cost first.

## Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pre-commit install
.venv/bin/python -m pytest       # unit tests, no Claude calls
.venv/bin/ruff check .
```

The browser tests for the extension are in [tests/extension/](tests/extension/README.md). [docs/architecture.md](docs/architecture.md) maps each module to its job, and `docs/design/` has the plans behind the bigger features.

### Repository overview

```text
├── notesos/            # The Python package: CLI, pipeline, capture server, HTML templates
├── extension/          # The Chrome extension (Manifest V3): popup, options page, content script
├── tests/              # Unit tests, extension browser tests (tests/extension), quality checks
├── docs/
│   ├── cli.md          # Every notesos command, flag, and the interactive prompt
│   ├── architecture.md # Each module and what it does
│   ├── design/         # Plans behind the bigger features
│   ├── demo/           # Builds the sample notes (build_sample.py) and holds the result
│   └── assets/         # Banner, logo and README screenshots
├── config.example.yaml # Every setting, with its default; copy to config.yaml
├── Dockerfile          # CLI and capture server in one image
├── docker-compose.yml
└── .github/            # CI, issue and pull request templates, Dependabot
```

## Documentation

| | |
|---|---|
| [CLI](docs/cli.md) | Every `notesos` command, flag, and the interactive prompt |
| [Architecture](docs/architecture.md) | How the CLI, pipeline, server and extension fit together |
| [Design plans](docs/design/) | Live capture, screenshot quality, cost tracking and note settings |
| [Sample notes](docs/demo/sample-notes/notes.md) | What a finished result looks like |
| [Extension tests](tests/extension/README.md) | Browser tests against real course-site layouts |
| [Privacy](PRIVACY.md) · [Security](SECURITY.md) | What is sent where, and how to report a problem |
| [Changelog](CHANGELOG.md) | What changed in each version |

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) to get set up, and follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately as described in [SECURITY.md](SECURITY.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

These are the main areas where help is useful:

- **More sites.** Detection and captions for other course platforms (`extension/content.js`, with page fixtures in `tests/extension/sites/`).
- **Screenshot quality.** Choosing, ranking and cropping frames (`notesos/frames.py`, `notesos/rank.py`, `notesos/crop.py`).
- **Note quality.** Prompts and structure for the notes, glossary and review questions (`notesos/llm.py`).
- **Output formats.** The reader and other formats (`notesos/render.py`, `notesos/templates/`).
- **Tests and docs.** More test cases and clearer explanations.

Found a bug or have an idea? Open an [issue](https://github.com/Jitulteron7/NotesOS/issues/new/choose).

## Built with

[Claude](https://www.anthropic.com/claude) for the notes, [yt-dlp](https://github.com/yt-dlp/yt-dlp) for downloads, [faster-whisper](https://github.com/SYSTRAN/faster-whisper) for local transcription, [FastAPI](https://fastapi.tiangolo.com/) and [Typer](https://typer.tiangolo.com/) for the server and CLI, and [Pillow](https://python-pillow.org/) and [imagehash](https://github.com/JohannesBuchner/imagehash) for the screenshots.

## License

[MIT](LICENSE). Downloading from YouTube is against YouTube's terms of service; use Notes OS for personal study only.
