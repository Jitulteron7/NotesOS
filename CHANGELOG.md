# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Note settings in the extension's options page (style, format, language, model and the rest). Saved in `~/.notesos/note-settings.json` and used for lessons captured in the browser. The popup can remake a lesson with the current settings.
- Docker image and `docker-compose.yml` for the CLI and the capture server.
- `notesos serve --host`, and the `capture_host` and `allowed_hosts` settings, so the server can run in a container or on a server.
- Open-source project files: license (MIT), contributing guide, code of conduct, security and privacy policies, CI.

## [0.1.0]

### Added
- Notes from YouTube videos and local files: transcript (captions or local Whisper), screenshots of slides and visuals, Claude-written notes, book reader, Markdown and Anki flashcards.
- Chrome extension and `notesos serve` for lessons watched in the browser (Udemy, Coursera, DeepLearning.AI and any HTML5 video), with course books.
- Cost tracking (`notesos cost`) and half-price batch mode.
