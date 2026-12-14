"""The interactive prompt (notesos/shell.py), without Claude or a terminal."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from notesos import ingest
from notesos.config import Config
from notesos.shell import Shell, history, parse_sources


@pytest.fixture
def video(tmp_path: Path) -> Path:
    v = tmp_path / "My Lectures" / "week 1 intro.mp4"
    v.parent.mkdir()
    v.write_bytes(b"x")
    return v


def test_dropped_and_pasted_sources(video, tmp_path):
    url = "https://www.youtube.com/watch?v=abc123def45"
    escaped = str(video).replace(" ", "\\ ")  # Terminal's drag and drop
    assert parse_sources(escaped) == ([str(video)], [])
    assert parse_sources(f"'{video}'") == ([str(video)], [])  # iTerm quotes it
    assert parse_sources(str(video)) == ([str(video)], [])  # pasted with plain spaces
    assert parse_sources("file://" + str(video).replace(" ", "%20")) == ([str(video)], [])
    assert parse_sources(f"{url} {escaped}") == ([url, str(video)], [])  # several at once
    sources, problems = parse_sources(f"{tmp_path / 'nope.mp4'} '{video.parent}'")
    assert sources == [] and "Not a link or a file" in problems[0] and "is a folder" in problems[1]
    assert parse_sources(f"'{video}") == ([str(video)], [])  # unmatched quote


class Recorder:
    def __init__(self, tmp_path: Path, fail: Exception | None = None):
        self.calls, self.fail, self.tmp = [], fail, tmp_path

    def __call__(self, source, cfg, redo_notes=False):
        self.calls.append((source, cfg.model, redo_notes))
        if self.fail:
            raise self.fail
        out = self.tmp / "notes.html"
        out.write_text("notes")
        return out


def _shell(tmp_path, replies=(), fail=None):
    out, opened = [], []
    it = iter(replies)
    cfg = Config(jobs_dir=tmp_path / "jobs", model="claude-sonnet-5-5")
    sh = Shell(cfg, Recorder(tmp_path, fail), say=out.append, ask=lambda q: next(it), open_path=opened.append)
    return sh, out, opened


def test_a_video_then_open(video, tmp_path):
    sh, out, opened = _shell(tmp_path)
    assert sh.handle(str(video).replace(" ", "\\ "))
    assert sh.make_notes.calls == [(str(video), "claude-sonnet-5-5", False)]
    sh.handle("/open")
    assert opened == [tmp_path / "notes.html"]


def test_failures_and_ctrl_c_return_to_the_prompt(video, tmp_path):
    sh, out, _ = _shell(tmp_path, fail=RuntimeError("YouTube wants a signed-in viewer"))
    assert sh.handle(str(video)) and out[-1] == "✗ YouTube wants a signed-in viewer"
    sh, out, _ = _shell(tmp_path, fail=KeyboardInterrupt())
    assert sh.handle(str(video)) and "Stopped" in out[-1]


def test_settings_commands(tmp_path):
    sh, out, _ = _shell(tmp_path, replies=["1"])
    sh.handle("/model")
    assert sh.cfg.model == "claude-opus-5-5"
    assert any("1. claude-opus-5-5" in line for line in out)
    sh.handle("/model claude-haiku-5-5")
    sh.handle("/style cheatsheet")
    sh.handle("/style poem")  # not a style: nothing changes
    sh.handle("/language Spanish")
    assert (sh.cfg.model, sh.cfg.style, sh.cfg.notes_language) == ("claude-haiku-5-5", "cheatsheet", "Spanish")
    sh.handle("/language auto")
    assert sh.cfg.notes_language is None
    sh.handle("/youtube-login chrome")
    assert sh.cfg.youtube_login == "chrome"
    sh.handle("/youtube-login netscape")  # not a browser: explains instead
    assert sh.cfg.youtube_login == "chrome" and any("/youtube-login chrome" in line for line in out)
    sh.handle("/youtube-login off")
    assert sh.cfg.youtube_login is None
    sh.handle("/modle")
    assert "Did you mean /model?" in out[-1]
    assert sh.handle("/exit") is False


def test_history_open_and_redo(tmp_path):
    sh, out, opened = _shell(tmp_path)
    for i, (title, when) in enumerate([("Older talk", 100), ("Newer talk", 200)]):
        job = sh.cfg.jobs_dir / f"yt-{i}"
        job.mkdir(parents=True)
        notes = tmp_path / f"n{i}.html"
        notes.write_text("x")
        (job / "source.json").write_text(json.dumps({"title": title, "duration": 600, "url": f"https://youtu.be/{i}"}))
        (job / "notes.json").write_text(json.dumps({"notes_path": str(notes), "time": when}))
    assert [h["title"] for h in history(sh.cfg)] == ["Newer talk", "Older talk"]
    sh.handle("/history")
    assert any("1. Newer talk" in line for line in out)
    sh.handle("/open 2")
    assert opened == [tmp_path / "n0.html"]
    sh.handle("/redo 1")
    assert sh.make_notes.calls == [("https://youtu.be/1", "claude-sonnet-5-5", True)]


def test_youtube_sign_in_errors_say_what_to_do():
    cfg = Config()
    msg = ingest._download_problem("ERROR: [youtube] x: Sign in to confirm you're not a bot.", cfg)
    assert "/youtube-login chrome" in msg and "No password" in msg
    cfg.youtube_login = "chrome"
    assert "signed in to YouTube in Chrome" in ingest._download_problem("ERROR: Sign in to confirm your age", cfg)
    assert ingest._download_problem("ERROR: Video unavailable. This page no longer exists", Config()).startswith(
        "Couldn't download the video")


def test_plain_words_at_the_prompt(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out, cleared = [], []
    sh = Shell(Config(), lambda s, c, **kw: tmp_path / "notes.html", say=out.append, clear=lambda: cleared.append(1))
    sh.handle("help")
    assert any("/history" in line for line in out)
    sh.handle("clear")
    sh.handle("cls")
    assert cleared == [1, 1]
    out.clear()
    sh.handle("ls")
    assert "terminal command" in out[-1] and "/help" in out[-1]
    out.clear()
    sh.handle("dfhdfg")
    assert out == ["✗ Not a link or a file: dfhdfg", "  Paste a YouTube link or drop a video file here, or type /help."]
    assert sh.handle("quit") is False and sh.handle("exit") is False
    (tmp_path / "help").write_text("a file named help")  # a real file wins over the command
    out.clear()
    sh.handle("help")
    assert not any("/history" in line for line in out)
