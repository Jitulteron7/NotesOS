# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-31

### Changed
- **Notes are never made without your yes.** Before anything is paid for, Notes OS shows what is left to write, the cost and now also the time, and asks: in the terminal, on the lesson page and in the extension's popup, and for course summaries. Lessons from the extension used to start by themselves; they now wait in the popup, with a count on the icon and **Make all**. Scripts and piped commands used to go ahead; they now stop with exit code 3 unless `--yes` is given. Update the extension and the server together (reload the extension after `notesos update`).
- Saying no loses nothing: a remake (`--redo-notes`, **Remake notes**) and `--fresh` keep the old notes and downloads until you say yes, and what was spent before is always kept.
- Estimates use what each kind of call has cost and taken you before, so short videos are no longer estimated too low.
- A shorter README. The details moved to guides in `docs/`: setup, browser extension, cost, and how it works.
- Python 3.11 or newer is needed (it was 3.10, which no longer gets updates).

### Fixed
- A video whose chapters are all under 2 minutes is no longer written as one big section, which gave thin notes and few screenshots. Short chapters are now joined into sections of about 8 minutes, and Claude is told all their titles.
- The Docker image builds again: it's back on Python 3.12, because a library it needs has no build for 3.15 yet.
- A caption file YouTube refuses (seen on videos with dubbed audio) no longer stops the whole video: the next captions are tried, then the audio is transcribed. Auto-generated captions in the language actually spoken are now preferred over YouTube's translations.

### Added
- Models from other companies: set `model` to `company:model` (OpenAI, Gemini, Amazon Bedrock, OpenRouter, Ollama and others, through Pydantic AI), or `api_base` for a service that copies OpenAI's API. `notesos setup` can save the key and test the model. Claude stays the default and gets the same requests as before.
- `notes-share.html`: the notes with the screenshots inside one file, to send to someone. `notesos share` makes it for older notes. Timestamps in the notes link to that moment on YouTube.
- A demo video in the README, and a [web page](https://jitulteron7.github.io/NotesOS/) that plays it and shows the notes it made.
- Command reference for the `notesos` CLI in `docs/cli.md` (every command, flag, and the interactive prompt).
- One-line install for macOS and Linux (`install.sh`, using uv), `notesos update` (also updates yt-dlp) and `notesos --version`.
- `notesos setup`, offered on first run: how to reach Claude (an API key kept in the Mac Keychain, `ant auth login`, or Vertex AI), the model with its price per hour of video, where notes go, and ffmpeg/tesseract. `notesos doctor` checks all of it and says how to fix what's missing.
- `notesos` on its own opens a prompt: paste YouTube links or drop video files, with slash commands (`/model`, `/style`, `/history`, `/open`, `/setup`, `/doctor` and more).
- Live progress bars, and a cost screen before Claude starts (`-y` skips it). Ctrl-C stops after the sections already being written.
- `--youtube-login BROWSER` (and `youtube_login`) to reuse a browser's YouTube sign-in for age-restricted or members-only videos.
- Works from any folder: settings in `~/.notesos/config.yaml`, notes next to the video file (or in the current folder for a link).

## [0.1.0] - 2026-12-08

### Changed
- The project is now called **Notes OS** (it was vnotes). The Python package and command are `notesos`, state lives in `~/.notesos/` (copy the token from `~/.notesos/token` into the extension's options after upgrading), the extension header is `X-Notesos-Token`, and the Docker image and service are `notesos`.

### Added
- Notes from YouTube videos and local files: transcript (captions or local Whisper), screenshots of slides and visuals, Claude-written notes, book reader, Markdown and Anki flashcards.
- Chrome extension and `notesos serve` for lessons watched in the browser (Udemy, Coursera, DeepLearning.AI and any HTML5 video), with course books.
- Cost tracking (`notesos cost`) and half-price batch mode.
- A new README with a banner, badges, screenshots of the reader and the extension, a workflow diagram, a features list, a repository overview and contribution areas.
- Sample notes in `docs/demo/sample-notes/`, made from an invented lecture by `docs/demo/build_sample.py` (no video, API key or course material needed).
- Note settings in the extension's options page (style, format, language, model and the rest). Saved in `~/.notesos/note-settings.json` and used for lessons captured in the browser. The popup can remake a lesson with the current settings.
- Docker image and `docker-compose.yml` for the CLI and the capture server.
- `notesos serve --host`, and the `capture_host` and `allowed_hosts` settings, so the server can run in a container or on a server.
- Open-source project files: license (MIT), contributing guide, code of conduct, security and privacy policies, CI.
