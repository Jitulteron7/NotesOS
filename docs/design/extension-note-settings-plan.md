# Plan: note settings in the Chrome extension

**Status:** implemented. The options page reads and writes `~/.notesos/note-settings.json` through `GET /settings` and `PUT /settings`, and finishing a lesson copies those defaults into `jobs/<id>/settings.json`.

**Goal:** the extension's options page gets a settings section where the user chooses how notes are made. Whatever they set there is the default for every lesson captured in the browser.

**Decisions already made:**

- The settings apply only to lessons captured with the extension. The CLI keeps reading `config.yaml`; the extension never changes it.
- The page shows the note options the CLI has as flags, with the screenshot and crop options from `config.yaml` under a collapsed **Advanced** section.
- No database. The defaults are one small JSON file on the server, `~/.notesos/note-settings.json`. Chrome storage stays for the server address, the token and the per-site choices.

## How it works

`config.yaml` stays the baseline. The options page reads and writes the overrides through the server (`GET /settings`, `PUT /settings`). When a lesson is finished, the server copies the current overrides into `jobs/<id>/settings.json` and makes the notes with those. Remaking the lesson later uses that copy, so a later change to the defaults doesn't rewrite an old lesson differently.

Chrome storage is the wrong place for this. `chrome.storage.sync` would upload the choices to Google, it is a second copy that can drift from what the server last used, and a reinstall or a second browser would lose them. A database (SQLite or anything else) adds a dependency and a schema for a single object that the rest of Notes OS already stores as a file, the same way as `config.yaml` and `jobs/<id>/status.json`.

Precedence, lowest to highest:

1. The built-in defaults in `config.py`.
2. `config.yaml`, loaded by the server at startup.
3. `~/.notesos/note-settings.json`, the overrides saved from the options page.

## What the settings page shows

**Main section** (the CLI flags):

| Setting | Control | Values |
|---|---|---|
| Note style | Select | study, summary, cheatsheet |
| Screenshots | Select | off, slides, important |
| Output format | Checkboxes | book, page, markdown, chapters-md |
| Chapters | Select | time, topic |
| Section length | Number | minutes |
| Notes language | Text | empty = the video's own language |
| Claude model | Text with suggestions | e.g. `claude-sonnet-5-5` |
| Effort | Select | low, medium, high, xhigh, max |
| Whisper model | Select | tiny, base, small, medium, large-v3 |

**Advanced section**, collapsed by default: max screenshots per section, crop, skip intro and outro, skip slides repeated across a course, smart ranking, minimum screenshot score, minimum time on screen, use YouTube chapters, and the cost warning limit.

Every field shows the server's current value ("Server default: study"), and there is a **Reset to server defaults** button.

Three CLI options are left out on purpose:

- `--batch`: the server already turns batch mode off, because batch results can take hours.
- `--fresh`: browser captures can't be downloaded again, so there's nothing to start fresh from.
- `--output-dir`: the server serves notes under `/notes` from a path fixed at startup, so changing it per lesson would break the **Open notes** links.

`--redo-notes` becomes a **Remake notes** button in the popup rather than a setting.

## Server (`notesos/server.py`, `notesos/config.py`)

1. **One list of the settings in `config.py`.** Add a `NOTE_SETTINGS` list (the main fields) and an `ADVANCED_SETTINGS` list. The server and the tests both use them, so the form can't drift from `Config`.
2. **`GET /settings` and `PUT /settings`** (both need the token). `GET` returns each setting's effective value, whether the user overrode it, its type, and the allowed choices, read from the `Literal` types in `config.py` (`Style`, `Screenshots`, `Format` and the rest). The options page builds its form from this, so a new style added to `config.py` appears in the extension on its own. `PUT` writes only the keys the user changed to `~/.notesos/note-settings.json`.
   - Any key outside the two lists is rejected with 422, so the extension can never change `provider`, credentials, `output_dir` or the port.
   - Values are validated with `Config.update` on a copy of the server config, and the validation message is returned to the extension.
   - Sending the server's own value for a key removes that override, which is how **Reset to server defaults** works.
3. **Finishing a lesson copies the current overrides** into `jobs/<id>/settings.json`. `POST /sessions/{id}/finish` takes `redo: bool` and does not take a settings body, so the extension can't send a different copy from the one it just saved.
4. **The background runner uses each lesson's own config.** `_Runner.start` loads `jobs/<id>/settings.json` (or the server config when that file is missing) and passes it into `run_captured` instead of the shared `self.cfg`. Course-book updates and **Refresh course summary** use it too.
5. **Lessons with no saved settings keep working.** Older lessons use the server config.

## Pipeline (`notesos/pipeline.py`)

Section notes and the overview are already cached by a key built from the model, the effort and the prompt, and the prompt includes style, language and the screenshot rules, so changing those already produces new notes. Three cached files don't check settings:

- `frames.json` ignores changes to screenshots, crop, the skip options and the image widths.
- `transcript.json` ignores a change of Whisper model.
- `run_captured` only clears those files when new captures arrive.

**Fix:** add a fingerprint of the screenshot and transcription settings to the `inputs.json` stamp in `run_captured`. When those settings change, the screenshots and transcript are rebuilt locally, which costs nothing. Sections whose request didn't change are still reused from the cache, so there's no extra Claude spend. `notesos finish` gets the same fix.

## Extension

1. **`options.html` / `options.js`.** A **Note settings** section below Server and Token, built from `GET /settings`, plus the collapsed Advanced section. Saving calls `PUT /settings` with only the values the user changed, so later changes to `config.yaml` still apply to everything else. When the server is offline or the token is wrong, the section says so and can't be edited, because the server holds the defaults.
2. **`api.js`.** Add `getSettings()` and `saveSettings()`.
3. **`background.js`.** No change to what it sends. Finishing a lesson already hits the server, and the server applies the saved defaults itself.
4. **`popup.js`.** A one-line summary under the tab card ("Study notes · book · important screenshots") with a **Change** link to the options page, and a **Remake notes** button on finished lessons that calls finish with `redo: true`. Finishing copies the current defaults into the lesson again, so Remake applies whatever the settings say now. The card also shows "Made with: …" from the lesson's own `settings.json`. Mock: `docs/design/extension-note-settings-mock.png`.
5. **`ui.css`.** Styles for selects, checkboxes, number fields and the collapsible section, matching the existing inputs.

## Edge cases

- Choosing only `markdown` or `chapters-md` produces no HTML book, so **Open notes** would show raw `notes.md`. The options page warns about this. The course book is still built.
- A model name the server doesn't recognise still works, but the cost estimate falls back to Opus pricing. Show a note when the name isn't in `usage.PRICES`.
- Two lessons can be made at once. Each uses its own config, so they never share settings.

## Tests (`tests/`)

- `GET /settings` returns the choices from `config.py` and refuses requests without the token. `PUT /settings` rejects unknown or protected keys with 422, returns the validation message for a bad value, and round-trips an override.
- Finish copies `~/.notesos/note-settings.json` into the job and passes that config to `run_captured` (mocked). A finish with no saved overrides behaves as it does today.
- Pipeline fingerprint: changing `screenshots` or `crop` rebuilds `frames.json`; changing only `style` keeps it and writes new section notes.

## Order of work

1. The `config.py` lists and `GET` / `PUT /settings`, with tests.
2. Copying the overrides into the job on finish, the per-lesson config in the runner, and `settings.json`, with tests.
3. The pipeline fingerprint fix, with tests.
4. The options page form, saving through `PUT /settings`.
5. The popup summary and the **Remake notes** button.
6. Re-render the extension UI preview (light and dark) to check the new page, and update `README.md` and `PRIVACY.md`. `PRIVACY.md` should say the note defaults stay in `~/.notesos/note-settings.json` on the machine that runs the server.
