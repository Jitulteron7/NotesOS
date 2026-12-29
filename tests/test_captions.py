"""Choosing and downloading YouTube captions, without the network."""

from __future__ import annotations

from pathlib import Path

from yt_dlp.utils import DownloadError

from notesos.config import Config
from notesos.ingest import _caption_choices, _fetch_captions

LANGS = Config().caption_langs


def _track(name: str) -> list[dict]:
    return [{"ext": "vtt", "url": f"{name}.vtt"}, {"ext": "json3", "url": f"{name}.json3"}]


def _info(manual=(), auto=()) -> dict:
    return {"subtitles": {n: _track(n) for n in manual}, "automatic_captions": {n: _track(n) for n in auto}}


class _FakeYDL:
    def __init__(self, refuse=()):
        self.refuse, self.asked = refuse, []

    def dl(self, filename, track, subtitle=False):
        name = track["url"].removesuffix(".json3")
        self.asked.append(name)
        if name in self.refuse:
            raise DownloadError("HTTP Error 429: Too Many Requests")
        Path(filename).write_text("{}")


def _names(info, langs=LANGS):
    return [n for n, _ in _caption_choices(info, langs)]


def test_original_auto_captions_come_before_translated_ones():
    assert _names(_info(auto=["en", "hi", "en-orig", "hi-orig"])) == ["en-orig", "en"]
    assert _names(_info(auto=["en", "en-orig"]), ["en"]) == ["en-orig", "en"]


def test_human_made_captions_come_first():
    assert _names(_info(manual=["en-GB"], auto=["en", "en-orig"])) == ["en-GB", "en-orig", "en"]


def test_other_languages_and_formats_are_ignored():
    info = _info(auto=["fr"])
    info["subtitles"] = {"en": [{"ext": "vtt", "url": "en.vtt"}]}
    assert _names(info) == []


def test_only_one_file_is_downloaded(tmp_path):
    ydl = _FakeYDL()
    got = _fetch_captions(ydl, _info(auto=["en", "en-orig"]), LANGS, tmp_path)
    assert got == tmp_path / "video.en-orig.json3" and ydl.asked == ["en-orig"]


def test_refused_captions_fall_back_to_the_next(tmp_path):
    ydl = _FakeYDL(refuse=["en"])
    got = _fetch_captions(ydl, _info(manual=["en"], auto=["en-orig"]), LANGS, tmp_path)
    assert got == tmp_path / "video.en-orig.json3" and ydl.asked == ["en", "en-orig"]


def test_all_refused_means_no_captions_not_an_error(tmp_path):
    ydl = _FakeYDL(refuse=["en", "en-orig"])
    assert _fetch_captions(ydl, _info(auto=["en", "en-orig"]), LANGS, tmp_path) is None
