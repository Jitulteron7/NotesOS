"""How a transcript is split into sections (no Claude calls)."""

from __future__ import annotations

from notesos.chunk import make_sections
from notesos.config import Config
from notesos.ingest import Source


def _split(*minutes: float, **cfg) -> list[dict]:
    """The sections of a video with chapters of these lengths, named c1, c2, ..."""
    chapters, t = [], 0.0
    for n, m in enumerate(minutes, 1):
        chapters.append({"title": f"c{n}", "start_time": t, "end_time": t + m * 60})
        t += m * 60
    src = Source(job_id="x", title="L", video_path=None, duration=t, chapters=chapters)
    segments = [{"start": s, "end": s + 10, "text": f"w {s}"} for s in range(0, int(t), 10)]
    sections = make_sections(src, segments, Config(**cfg))
    assert [s for sec in sections for s in sec["segments"]] == segments  # nothing lost, doubled or reordered
    assert [sec["index"] for sec in sections] == list(range(len(sections)))
    return sections


def _minutes(sections: list[dict]) -> list[float]:
    return [len(s["segments"]) / 6 for s in sections]


def test_only_short_chapters_make_several_sections():
    sections = _split(*[1.5] * 14)  # 21 minutes
    assert _minutes(sections) == [9, 9, 3]
    assert sections[0]["chapter"] == "c1 / c2 / c3 / c4 / c5 / c6"


def test_section_length_setting_is_followed():
    assert _minutes(_split(*[1] * 12, section_minutes=4)) == [4, 4, 4]


def test_normal_chapters_keep_their_own_sections():
    sections = _split(5, 6, 7)
    assert _minutes(sections) == [5, 6, 7]
    assert [s["chapter"] for s in sections] == ["c1", "c2", "c3"]


def test_short_chapter_joins_the_one_before():
    assert _minutes(_split(5, 1, 6)) == [6, 6]


def test_short_last_chapter_always_joins():
    assert _minutes(_split(5, 10, 1)) == [5, 11]


def test_short_intro_stays_separate():
    assert _minutes(_split(1.5, 6, 6)) == [1.5, 6, 6]
