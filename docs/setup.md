# Setup

Installing, signing in, other AI models, Docker, and where files go. For the short version, see the [quick start](../README.md#quick-start).

## Install

The installer ([install.sh](../install.sh)) does four things:
- **uv:** installs [uv](https://docs.astral.sh/uv/) if it's missing. uv fetches Python and Notes OS's packages into a folder of their own, so nothing else on your machine changes.
- **The command:** installs `notesos` in `~/.local/bin`, and adds that folder to your PATH if it isn't there yet. uv does this by editing your shell profile, so open a new terminal window afterwards.
- **ffmpeg:** installs it with Homebrew if it's missing. On Linux it tells you the command to run instead.
- **Setup:** starts [`notesos setup`](#notesos-setup).

| | |
|---|---|
| Update Notes OS (and yt-dlp, which YouTube changes keep breaking) | `notesos update` |
| Which version | `notesos --version` |
| Uninstall | `uv tool uninstall notesos` (settings and cache stay in `~/.notesos`) |
| Install without the script | `uv tool install --python 3.12 git+https://github.com/Jitulteron7/NotesOS` |

To work on Notes OS itself, clone it instead:

```bash
git clone https://github.com/Jitulteron7/NotesOS.git && cd NotesOS
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/notesos setup
```

Inside the clone, notes land in `notes/<video-title>/`. Here `notesos update` runs `git pull`, then reinstalls; it won't pull while you have changes that aren't committed.

## `notesos setup`

`notesos setup` runs at the end of the install, and is also offered the first time you run `notesos` in a terminal. It asks four things and saves them in `~/.notesos/config.yaml`:

1. **Which AI, and how to reach it.** For Claude, paste an Anthropic API key (create one at https://platform.claude.com/settings/keys; it's kept in your Mac's Keychain, never shown), sign in in the browser with `ant auth login` (no key to copy; setup offers to install `ant` with Homebrew), or use Google Vertex AI (project, region, and a service-account file or your `gcloud` login). An `ANTHROPIC_API_KEY` already in your environment is found and can be kept; it wins over the saved key while it's set. If you also use Claude Code and pick the browser sign-in: when Claude Code warns that its own login is ending, run `/login` there first, or it may switch to this sign-in and bill your Console organization.
2. **Which model**, with what an hour of video costs on each. Setup suggests Opus (best notes). If you skip setup, Sonnet (`claude-sonnet-5-5`) is used.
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

A `config.yaml` in the folder you run `notesos` from (like this repo's) is used instead of `~/.notesos/config.yaml`; see [config.example.yaml](../config.example.yaml) for every setting.

## Other AI models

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

## Docker

The image has Python, `ffmpeg` and `tesseract` in it, so the only thing to install is Docker. Run these in a clone of the repo. The image runs the backend (the CLI and `notesos serve`); the Chrome extension still runs in your browser.

```bash
export ANTHROPIC_API_KEY=sk-ant-...        # or put it in a .env file next to docker-compose.yml
docker compose up -d --build               # starts notesos serve on http://127.0.0.1:8765
docker compose logs notesos                 # shows the token for the extension
docker compose run --rm notesos "https://www.youtube.com/watch?v=VIDEO_ID"
docker compose run --rm notesos lecture.mp4 # a video in this folder
```

Stop a native `notesos serve` first: both use port 8765. This folder is mounted at `/data` in the container, so `config.yaml`, `jobs/` and `notes/` are the same ones a native install uses, and paths to videos must be inside this folder. For Vertex AI, put the service-account file in `secrets/` (gitignored) and set `vertex_credentials: secrets/<file>.json` in `config.yaml`. On Linux, the container writes files as user id 1000.

To deploy the server elsewhere, run the same image with `--host 0.0.0.0`, a volume for `/data`, and HTTPS in front of it. Add the server's domain to `allowed_hosts` in `config.yaml` and set the extension's server URL to it. See [SECURITY.md](../SECURITY.md).

## Where files go

It depends on where you run `notesos`:

| Run from | Settings | Cache (downloads, transcripts) | Notes |
|---|---|---|---|
| A folder with a `config.yaml` (like this repo) | that `config.yaml` | `jobs/` in that folder | `notes/` in that folder |
| Anywhere else | `~/.notesos/config.yaml` (optional) | `~/.notesos/jobs/` | next to the video file; for a YouTube link, the folder you're in; for lessons captured in the browser, `~/Documents/NotesOS/` |

`-o <folder>` (or `output_dir:` in the settings) always puts the notes there, and `-c <file>` uses another settings file. `NOTESOS_DIR=<folder>` makes a folder act like one with a `config.yaml` (the Docker image uses this for `/data`).

Copy [config.example.yaml](../config.example.yaml) to `config.yaml` (or `~/.notesos/config.yaml`) to change defaults.
