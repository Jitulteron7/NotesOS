# CLI

`notesos` is the Notes OS command-line app. It turns a YouTube URL or a video file into notes, and it also runs the capture server the Chrome extension talks to.

The script is declared in `pyproject.toml` (`notesos = "notesos.cli:main"`) and implemented in `notesos/cli.py`. [install.sh](../install.sh) puts it on your PATH (`~/.local/bin`). Inside a clone of this repo, use `.venv/bin/notesos` until you install the tool. The Docker image uses the same command: its entrypoint is `notesos`, and `docker compose up` runs `notesos serve`.

```bash
notesos --help
notesos make --help          # help for one command
notesos --version            # or -V
```

With nothing after it, in a terminal, `notesos` opens the [interactive prompt](#interactive-prompt) (the same as `notesos shell`). If input or output is not a terminal, it prints the help instead.

`notesos <url or file>` is short for `notesos make <url or file>`. Any word that is not a command name is treated as something to make notes from.

## Commands

| Command | What it does |
|---|---|
| `notesos` | Prompt: paste links or drop video files. Same as `notesos shell`. |
| `notesos make URL_OR_FILE...` | Make notes. `make` can be left out. |
| `notesos finish JOB...` | Rebuild notes for a lesson captured in the browser (`cap-...` or its folder in `jobs/`). |
| `notesos serve` | Capture server for the Chrome extension (default `127.0.0.1:8765`). |
| `notesos course [NAME]` | List courses, or build one course book from finished lessons. |
| `notesos share FOLDER...` | Make one HTML file with the screenshots inside, for sending. New notes get it already. |
| `notesos cost [TARGET]` | What AI calls have cost: one job, one course, or everything. |
| `notesos setup` | Choose how to reach Claude, the model, and where notes go. |
| `notesos doctor` | Check that ffmpeg, yt-dlp, Claude and the rest are in place. |
| `notesos update` | Update Notes OS, and yt-dlp with it. |
| `notesos shell` | The interactive prompt, when you want to name it. |

## Making notes

```bash
notesos "https://www.youtube.com/watch?v=VIDEO_ID"
notesos ~/Movies/lecture.mp4 --style cheatsheet
notesos url1 url2 file.mp4                 # several, one after another
notesos lecture.mp4 --redo-notes           # keep the download and transcript
notesos lecture.mp4 --fresh                # ignore cached work for this video
notesos lecture.mp4 --batch -y             # half price; make them without asking
notesos --youtube-login chrome "https://www.youtube.com/watch?v=VIDEO_ID"
```

Flags override `config.yaml` for that run. The same flags work on `notesos finish`, except `--fresh` and `--youtube-login` (a captured lesson cannot be downloaded again).

| Flag | What it does |
|---|---|
| `-c, --config FILE` | Settings file. Default: `./config.yaml` if the current folder has one, otherwise `~/.notesos/config.yaml`. |
| `-o, --output-dir DIR` | Where to write notes. Default: next to the video file, or the current folder for a link. |
| `-s, --style` | `study` (default), `summary`, or `cheatsheet`. |
| `--screenshots` | `off`, `slides`, or `important` (default). |
| `-f, --format` | `book`, `page`, `markdown`, `chapters-md`, comma-separated. Default `book`. `notes.md` and `flashcards.tsv` are always written. |
| `--chapters` | `time` (default): by time or YouTube chapters. `topic`: Claude groups them by subject. |
| `--section-minutes N` | Section length. Smaller means more detail. Default 8. |
| `--model ID` | Claude model, or `company:model` for [another company](setup.md#other-ai-models). Default `claude-sonnet-5-5`. |
| `--effort` | `low`, `medium` (default), `high`, `xhigh`, or `max`. |
| `--notes-language NAME` | Write the notes in this language. Default: the video's language. |
| `--whisper-model SIZE` | Whisper size when there are no captions: `tiny`, `base`, `small` (default), `medium`, `large-v3`. |
| `--youtube-login BROWSER` | Reuse that browser's YouTube sign-in (`chrome`, `safari`, `firefox`, `edge`, `brave`, `chromium`, `opera`, `vivaldi`). `make` only. |
| `--batch` | Claude only. Send the sections as one Anthropic batch at half price. Usually under an hour, at most 24. Needs an API key or `ant auth login`. |
| `--redo-notes` | Keep the download and transcript; rewrite the notes. |
| `--fresh` | Ignore cached work for these videos. `make` only. |
| `-y, --yes` | Make the notes without asking. The cost and time are still shown. Also works on `notesos course`. |

Nothing is paid for without your yes. In a terminal, Notes OS shows the cost and time and waits (`Enter` to start, `b` for batch, `m` to pick a model, `n` for not now, `a` for all when there are several videos). Above `cost_warn_usd` (default $5), or when the price isn't known, type `y`. Without a terminal (scripts, pipes, output to a file) it shows the estimate and stops with exit code 3; run it again with `--yes`. Ctrl-C stops after the sections already being written are saved; press it again to quit at once. Finished steps are kept, so the same command resumes.

`notesos setup` is offered the first time you run `notesos` or `notesos make` in a terminal, when Claude, ffmpeg or a notes folder still needs choosing.

### What you get

Each video gets a folder named after it (see [Where files go](setup.md#where-files-go)):

- `notes.html` (format `book`): a reader with one chapter per screen, a contents sidebar, Previous/Next (or ← →), and read chapters ticked off.
- `notes.md`: everything in one file: TL;DR, key takeaways, contents, chapters with screenshots, glossary, review questions. Timestamps link to that moment on YouTube.
- `images/`: the screenshots used in the notes.
- `notes-share.html`: the notes with the screenshots inside the file. Send this one on WhatsApp or by email; `notes.html` on its own arrives without pictures. For notes made earlier: `notesos share notes/<folder>`.
- `flashcards.tsv`: review questions and glossary terms; import into Anki with File → Import.

### Videos that need a YouTube sign-in

Public and unlisted videos download without signing in. Age-restricted and members-only videos, or a "Sign in to confirm you're not a bot" check, need a signed-in viewer: `/youtube-login chrome` (or `--youtube-login chrome`, or `youtube_login: chrome` in the settings) reuses the YouTube sign-in already in that browser on this machine. No password is typed or stored; your Mac may ask to allow access to the browser's saved data.

## Interactive prompt

```bash
notesos
notesos shell
notesos shell -c ~/.notesos/config.yaml
```

Paste a YouTube link or drop a video file, then press Enter. Several sources on one line are fine. Tab completes paths and commands. ↑ brings back earlier lines. Ctrl-C stops the video in progress and returns to the prompt. Ctrl-D quits.

Settings you change here last for the session. `config.yaml` stays as it is, except `/setup`, which writes `~/.notesos/config.yaml`.

| Command | What it does |
|---|---|
| `/help` | This list. Also `?`. |
| `/model [name]` | Which Claude model writes the notes, with a price for an hour of video. |
| `/style [study\|summary\|cheatsheet]` | How detailed the notes are. |
| `/language [name\|auto]` | Language to write them in. `auto`: the video's. |
| `/batch` | Half-price batch mode on or off. |
| `/youtube-login [browser\|off]` | Reuse a browser's YouTube sign-in. |
| `/settings` | What's in use, and where notes go. |
| `/history` | Videos you've made notes for. |
| `/open [n]` | Open the last notes, or number `n` from `/history`. |
| `/redo n` | Write the notes for history item `n` again. |
| `/cost` | What Claude has cost so far. |
| `/setup` | How to reach Claude, the model, and the notes folder. Saved. |
| `/doctor` | Check that everything is in place. |
| `/clear` | Clear the screen. Also `cls`. |
| `/exit` | Quit. Also `/quit`, `/q`, `/bye`, or Ctrl-D. |

The slash is optional when the word isn't a file (`help`, `exit`, `clear`).

## Browser capture

```bash
notesos serve                          # prints a token; leave it running
notesos serve -p 8799                  # another port
notesos serve --host 0.0.0.0           # reachable outside this process (a container or a server)
notesos finish cap-1a2b3c4d5e6f        # rebuild one captured lesson
notesos course                         # list courses that have finished lessons
notesos course "machine learning"      # build that course's book
notesos course "machine learning" -o ~/Documents/NotesOS
```

`notesos serve` listens on `127.0.0.1` and port `8765` unless you pass `--host`, `--port`, or set `capture_host` and `capture_port`. The extension's options page gets the token from `~/.notesos/token`. See [Browser extension](extension.md) and [SECURITY.md](../SECURITY.md) before binding anything other than localhost.

## Setup, checks, and updates

```bash
notesos setup            # asks questions; must be a terminal
notesos doctor           # report only
notesos doctor --call    # also send Claude one tiny test message (well under $0.01)
notesos update           # git pull in a clone, or uv tool upgrade; also updates yt-dlp
notesos --version
```

`notesos doctor` exits with an error if something it needs is missing, and prints how to fix it. `notesos setup` exits with an error when it isn't a terminal, or when you cancel.

## Cost

```bash
notesos cost                         # every job, plus the total
notesos cost cap-1a2b3c4d5e6f        # one job id, or its folder
notesos cost "machine learning"      # lessons of that course, and the course book
```

Claude prices are Anthropic's list prices; Vertex AI bills separately. Other companies' come from the list that ships with Pydantic AI. Set `prices:` in the settings file for other rates. See [What it costs](cost.md).

## Where settings come from

1. `-c` / `--config`, if you pass it.
2. Otherwise `./config.yaml` when you run `notesos` from a folder that has one (this repo, and the Docker image's `/data`).
3. Otherwise `~/.notesos/config.yaml`.

`NOTESOS_DIR` points at a project folder the way a local `config.yaml` does. Copy [config.example.yaml](../config.example.yaml) for every setting. Flags win over the file for that run. The extension's note settings (`~/.notesos/note-settings.json`) apply to captured lessons only; the CLI does not read them.

## Docker

```bash
docker compose run --rm notesos "https://www.youtube.com/watch?v=VIDEO_ID"
docker compose run --rm notesos lecture.mp4 --style summary
docker compose run --rm notesos cost
docker compose run --rm notesos --help
```

`docker compose up` starts `notesos serve` and keeps it running. `docker compose run` runs any other `notesos` command in the same image. Video paths have to be inside the folder mounted at `/data` (the repo, with the compose file here). Stop a native `notesos serve` before `docker compose up`: both use port 8765.

## Exit codes

| Code | When |
|---|---|
| 0 | The command finished. |
| 1 | A video, course, doctor check, setup, or update failed. Other videos in the same `make` still run. |
| 2 | Claude rejected the API key or sign-in, or `notesos setup` was not run in a terminal. |
| 3 | Nothing failed, but the notes need a yes: there was no terminal to ask in and no `--yes`. |
| 130 | Stopped with Ctrl-C. |
