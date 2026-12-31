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
  <a href="#quick-start">Quick start</a> ·
  <a href="#features">Features</a> ·
  <a href="#browser-extension">Browser extension</a> ·
  <a href="#what-it-costs">Cost</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#contributing">Contributing</a>
</p>

## See it in action

https://github.com/user-attachments/assets/da7de50c-86b2-4d9c-b290-ea37ad3024eb

*The demo (1:22, with sound): notes from the command line, then from the Chrome extension. Slow parts are sped up, and the voice is AI-generated. It was recorded before the extension started asking "Make the notes?", with the cost, at the end of a lesson. Example video: "The Secret to Reliable AI Agents: System Design Principles" by [Soheib Kiani](https://www.youtube.com/watch?v=dQymWAUhCWQ).*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/reader-dark.png">
  <img src="docs/assets/screenshots/reader-light.png" alt="The Notes OS book reader: a contents sidebar on the left and one chapter, with its screenshot, on the right" width="100%">
</picture>

*The book reader: one chapter per screen, a contents sidebar, reading progress, and timestamps that link back to the video.*

Want to see a whole result first? Read the [real notes](https://jitulteron7.github.io/NotesOS/demo/ai-agents-notes/notes.html) Notes OS made from the demo's video.

## Quick start

You need macOS or Linux and an AI key, such as [Anthropic's](https://platform.claude.com/settings/keys).

**1. Install.** This also starts `notesos setup`, which asks how to reach your AI and where notes go.

```bash
curl -LsSf https://raw.githubusercontent.com/Jitulteron7/NotesOS/main/install.sh | sh
```

**2. Make notes** from a link or a video file. You see the cost and say yes before anything is paid for.

```bash
notesos "https://www.youtube.com/watch?v=VIDEO_ID"
notesos ~/Movies/lecture.mp4
```

Or run `notesos` on its own for a prompt you can paste links and drop files into. Something not working? `notesos doctor` says what's missing and how to fix it. To update, run `notesos update`.

What the installer does, Docker, other AI models and where files go: [Setup guide](docs/setup.md).

## Features

- **Three ways in.** A YouTube link, a video file, or a lesson you watch in Chrome (Udemy, Coursera, DeepLearning.AI, any page with an HTML5 video).
- **Screenshots that matter.** Slides, code and diagrams are picked once they're complete, cropped, and placed next to the text they explain.
- **Notes you can study from.** A TL;DR, key takeaways, chapters, a glossary and review questions, with timestamps that link back to the video.
- **Several formats.** A book-style reader, one page, Markdown, Anki flashcards, and one file you can send to a friend.
- **Course books.** Finished lessons of a course are joined into one book.
- **No surprise costs.** You see the cost and time, and say yes, before any notes are made.
- **Your choice of AI.** Claude by default, or [ChatGPT, Gemini, Bedrock, OpenRouter, Ollama and more](docs/setup.md#other-ai-models). Only Claude has been tested on real videos.
- **Private by design.** It runs on your computer. The transcript and screenshots go only to the AI you choose ([PRIVACY.md](PRIVACY.md)).

## Browser extension

For lessons you can't download, the Chrome extension takes screenshots and captions while you watch, and turns them into the same notes.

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


1. Run `notesos serve` and leave it running. It prints a token.
2. Get the code: `git clone https://github.com/Jitulteron7/NotesOS.git`
3. In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and choose the `extension` folder.
4. In the extension's **Options**, paste the token and click **Save and test**.
5. Play a lesson and click **Start**. When it ends, you see the cost; click **Make notes**.

More: [Browser extension guide](docs/extension.md).

## What it costs

Notes OS is free. You pay your AI provider for each video, and you see an estimate first:

```
  10 sections to write · 3 already done · then the summary
  Cost: about $0.42–$0.68 with claude-sonnet-5-5 (from your past runs; list prices)
  Time: about 1–2 minutes
```

The 20-minute video in the demo cost about $0.19 with Claude Sonnet 5.5. Batch mode halves the price if you can wait, and `notesos cost` shows what you've spent. More: [What it costs](docs/cost.md).

## How it works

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

Every step saves its result, so a run that stops picks up where it left off. The details of each step are in [Architecture](docs/architecture.md#how-it-works).

## Documentation

| | |
|---|---|
| [Setup](docs/setup.md) | Installing, signing in, other AI models, Docker, where files go |
| [CLI](docs/cli.md) | Every `notesos` command, flag, and the interactive prompt |
| [Browser extension](docs/extension.md) | Setting it up, what it captures, course books |
| [What it costs](docs/cost.md) | Estimates, saying yes, half-price batches |
| [Architecture](docs/architecture.md) | How it works, and how the code fits together |
| [Privacy](PRIVACY.md) · [Security](SECURITY.md) | What is sent where, and how to report a problem |
| [Changelog](CHANGELOG.md) | What changed in each version |

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) to get set up and run the tests, and follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately as described in [SECURITY.md](SECURITY.md).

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
