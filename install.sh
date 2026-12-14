#!/bin/sh
# Install NotesOS on macOS or Linux:
#
#   curl -LsSf https://raw.githubusercontent.com/Jitulteron7/NotesOS/main/install.sh | sh
#
# What it does, in order:
#   1. installs uv (https://docs.astral.sh/uv/) if it's missing: it fetches Python and NotesOS's
#      packages into their own folder, so nothing else on your machine changes
#   2. installs the `notesos` command with `uv tool install` (~/.local/bin/notesos)
#   3. installs ffmpeg with Homebrew on a Mac if it's missing (on Linux it says what to run)
#   4. starts `notesos setup`
#
# Update later with `notesos update`; remove with `uv tool uninstall notesos`.
# NOTESOS_SOURCE installs from somewhere else (a branch, a fork, a local folder).

set -eu

SOURCE="${NOTESOS_SOURCE:-git+https://github.com/Jitulteron7/NotesOS}"
PYTHON="${NOTESOS_PYTHON:-3.12}"

say() { printf '%s\n' "$*"; }
fail() { printf '✗ %s\n' "$*" >&2; exit 1; }

case "$(uname -s)" in
  Darwin|Linux) ;;
  *) fail "This installer is for macOS and Linux. On Windows, use WSL, or: uv tool install $SOURCE" ;;
esac

# 1. uv
if ! command -v uv >/dev/null 2>&1; then
  for dir in "$HOME/.local/bin" "$HOME/.cargo/bin"; do
    [ -x "$dir/uv" ] && PATH="$dir:$PATH"
  done
fi
if ! command -v uv >/dev/null 2>&1; then
  say "Installing uv (Python package manager) from astral.sh…"
  command -v curl >/dev/null 2>&1 || fail "curl is needed to install uv."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  PATH="$HOME/.local/bin:$PATH"
  command -v uv >/dev/null 2>&1 || fail "uv didn't install; see https://docs.astral.sh/uv/getting-started/installation/"
fi

# 2. NotesOS
say "Installing NotesOS (Python $PYTHON, Whisper, yt-dlp…). The first time takes a minute or two."
uv tool install --force --python "$PYTHON" "$SOURCE"
BIN="$(uv tool dir --bin 2>/dev/null || printf '%s' "$HOME/.local/bin")"
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) uv tool update-shell >/dev/null 2>&1 || true
     PATH="$BIN:$PATH"
     NEW_SHELL=1 ;;
esac

# 3. ffmpeg
if ! command -v ffmpeg >/dev/null 2>&1; then
  if [ "$(uname -s)" = Darwin ] && command -v brew >/dev/null 2>&1; then
    say "Installing ffmpeg (needed to read videos) with Homebrew…"
    brew install ffmpeg || say "! ffmpeg didn't install; run: brew install ffmpeg"
  elif [ "$(uname -s)" = Darwin ]; then
    say "! ffmpeg is needed to read videos. Install Homebrew (https://brew.sh), then: brew install ffmpeg"
  else
    say "! ffmpeg is needed to read videos: sudo apt install ffmpeg (or your system's installer)"
  fi
fi

say ""
say "✓ NotesOS $("$BIN/notesos" --version 2>/dev/null | sed "s/^notesos //") installed: $BIN/notesos"
[ "${NEW_SHELL:-}" = 1 ] && say "  Open a new terminal window so \`notesos\` is found there."

# 4. Setup, when there's someone to answer (curl | sh has the script on stdin, so ask the terminal)
if [ -f "$HOME/.notesos/config.yaml" ]; then
  say "Your settings are kept (~/.notesos/config.yaml); \`notesos setup\` changes them."
elif [ -z "${NOTESOS_NO_SETUP:-}" ] && (: </dev/tty) 2>/dev/null; then
  say ""
  "$BIN/notesos" setup </dev/tty >/dev/tty 2>&1 || true
else
  say "Next: notesos setup"
fi
