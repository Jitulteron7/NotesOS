"""Which settings and folders are used, depending on where notesos runs (config.Config.locate)."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesos import config
from notesos.config import Config


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: h))
    monkeypatch.delenv("NOTESOS_DIR", raising=False)
    return h


def test_home_mode_without_settings(home, tmp_path):
    anywhere = tmp_path / "anywhere"
    anywhere.mkdir()
    cfg = Config.locate(cwd=anywhere)
    assert cfg.jobs_dir == home / ".notesos" / "jobs"
    assert cfg.output_dir is None
    assert cfg.model == Config().model


def test_home_settings_file_is_read_and_its_folders_anchored(home, tmp_path):
    (home / ".notesos").mkdir()
    (home / ".notesos" / "config.yaml").write_text("model: claude-opus-5-5\njobs_dir: cache\n")
    cfg = Config.locate(cwd=tmp_path)
    assert cfg.model == "claude-opus-5-5"
    assert cfg.jobs_dir == home / ".notesos" / "cache"
    assert cfg.output_dir is None


def test_project_folder_keeps_jobs_and_notes_inside_it(home, tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "config.yaml").write_text("style: summary\n")
    cfg = Config.locate(cwd=proj)
    assert cfg.style == "summary"
    assert (cfg.jobs_dir, cfg.output_dir) == (proj / "jobs", proj / "notes")


def test_notesos_dir_names_the_project_folder(home, tmp_path, monkeypatch):
    proj = tmp_path / "data"
    proj.mkdir()
    monkeypatch.setenv("NOTESOS_DIR", str(proj))
    cfg = Config.locate(cwd=tmp_path)  # no config.yaml anywhere: still the project's folders
    assert (cfg.jobs_dir, cfg.output_dir) == (proj / "jobs", proj / "notes")


def test_named_settings_file(home, tmp_path):
    f = tmp_path / "mine.yaml"
    f.write_text("effort: high\n")
    assert Config.locate(f, cwd=tmp_path).effort == "high"
    with pytest.raises(ValueError, match="not found"):
        Config.locate(tmp_path / "missing.yaml", cwd=tmp_path)


def test_settings_file_must_hold_settings(home, tmp_path):
    (tmp_path / "config.yaml").write_text("- just a list\n")
    with pytest.raises(ValueError, match="should hold settings"):
        Config.locate(cwd=tmp_path)


def test_where_notes_go(home, tmp_path, monkeypatch):
    cfg = Config.locate(cwd=tmp_path)
    video = tmp_path / "Downloads" / "lecture.mp4"
    video.parent.mkdir()
    video.write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    assert cfg.notes_root(str(video)) == video.parent  # next to the video
    assert cfg.notes_root("https://www.youtube.com/watch?v=abc") == tmp_path  # a link: here
    assert cfg.notes_root() == config.library_dir() == home / "Documents" / "NotesOS"  # captured lessons
    cfg.output_dir = tmp_path / "all-notes"  # set in settings or with -o: always there
    assert cfg.notes_root(str(video)) == cfg.notes_root() == tmp_path / "all-notes"
