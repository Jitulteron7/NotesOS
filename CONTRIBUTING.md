# Contributing to Notes OS

Thanks for helping. Bug reports, docs fixes, new site support in the extension and pipeline improvements are all welcome.

## Before you start

- For anything bigger than a small fix, open an issue first so we can agree on the approach.
- Look for issues labelled `good first issue` if you're new to the code.
- Read [docs/architecture.md](docs/architecture.md) for which module does what.

## Set up

You need Python 3.11+, `ffmpeg`, and optionally `tesseract` (screenshot ranking uses it when present).

```bash
git clone <your fork>
cd notesos
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pre-commit install
cp config.example.yaml config.yaml
```

Or use Docker; see [Docker](docs/setup.md#docker). Making notes needs a Claude API key (`ANTHROPIC_API_KEY`). The unit tests don't.

The command is `.venv/bin/notesos`. Commands and flags are in [docs/cli.md](docs/cli.md); `notesos --help` prints the same list.

## Checks

```bash
.venv/bin/python -m pytest          # unit tests, no Claude calls, no network
.venv/bin/ruff check .              # lint
docker build -t notesos:local .      # if you changed dependencies or the Dockerfile
```

CI runs the same on every pull request.

The browser tests for the extension (`tests/extension/`) need Chrome for Testing and Playwright and some make real Claude calls, so they aren't in CI. If you change `extension/`, run the relevant one from [tests/extension/README.md](tests/extension/README.md) and say so in your pull request.

## Pull requests

- One change per pull request. Keep unrelated formatting changes out.
- Add or update a test when behavior changes.
- Update the guide it belongs to in `docs/` ([docs/cli.md](docs/cli.md) for commands and flags) and `config.example.yaml` when you add a command, flag, or setting.
- Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
- Describe how you tested it.

## Never commit

- `config.yaml`, `.env`, API keys, service-account files or the `~/.notesos/token` token
- videos, `jobs/` and `notes/`
- screenshots, transcripts or notes from real paid courses, in tests, issues or pull requests

Test fixtures must be material you made yourself or that is openly licensed. See `tests/extension/make_scenes_clip.py` for how test clips are drawn.

## Releasing (maintainers)

1. Bump the version in `notesos/__init__.py` and `extension/manifest.json` (keep them equal).
2. Move the **Unreleased** changelog entries under the new version.
3. Tag `vX.Y.Z` and publish a GitHub release with those notes.

## Code of conduct

By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
