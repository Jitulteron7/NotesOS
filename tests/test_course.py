"""The course book (M6), without Claude: run with `.venv/bin/python -m pytest tests`."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from conftest import allowed, yes
from notesos import llm
from notesos.config import Config
from notesos.course import build_course, find_lessons, match_course

COURSE = "Agentic AI for Offensive Cybersecurity"
LESSON_MD = """# {title}

**Lesson:** [{title}](https://www.coursera.org/learn/x/lecture/{n})

## TL;DR

Short summary of {title}.

## Key takeaways

- takeaway

## Contents

1. [Intro](#1-intro) — `0:00`

## 1. Intro

`0:00`

Body of {title}.

![A slide](images/f001.jpg)
*A slide* — `0:12`

## 2. Details

More about {title}.

## Glossary

- **lesson term** — only in the lesson

## Review questions

1. Lesson question?
"""


def _lesson(cfg: Config, n: int, title: str, watched: float, course: str = COURSE, state: str = "done") -> Path:
    job = cfg.jobs_dir / f"cap-{n:012d}"
    (job / "frames_raw").mkdir(parents=True)
    shot = job / "frames_raw" / "t000000000.jpg"
    shot.write_bytes(b"jpg")
    os.utime(shot, (watched, watched))
    notes = cfg.output_dir / "agentic-ai-for-offensive-cybersecurity" / title.lower().replace(" ", "-")
    (notes / "images").mkdir(parents=True)
    (notes / "notes.md").write_text(LESSON_MD.format(title=title, n=n))
    (notes / "notes.html").write_text("<html></html>")
    (job / "source.json").write_text(json.dumps({
        "job_id": job.name, "title": title, "video_path": None, "duration": 300 + n, "kind": "capture",
        "url": f"https://www.coursera.org/learn/x/lecture/{n}", "site": "Coursera", "course": course}))
    (job / "status.json").write_text(json.dumps({"state": state, "error": None, "notes_path": str(notes / "notes.html")}))
    (job / "overview.json").write_text(json.dumps({
        "title": title, "tldr": f"Short summary of {title}.", "key_takeaways": ["takeaway"],
        "glossary": [{"term": "agent", "definition": "acts"}], "review_questions": []}))
    return job


class RecordingConfig(Config):
    calls: list = []


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch):
    c = RecordingConfig()
    c.jobs_dir = tmp_path / "jobs"
    c.output_dir = tmp_path / "notes"
    def fake_call(client, cfg, system, content, model, **_):
        c.calls.append(content[0]["text"])
        return model.model_validate({
            "title": "Agentic AI: the book", "tldr": "The whole course.", "key_takeaways": ["one", "two"],
            "glossary": [{"term": "agent", "definition": "a program that acts"}],
            "review_questions": [{"question": "How do lessons 1 and 2 connect?", "answer": "Like this."}]})

    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setattr(llm, "make_client", lambda cfg: None)
    return c


def test_book_has_lessons_in_watched_order(cfg):
    _lesson(cfg, 1, "Second watched", watched=2000)
    _lesson(cfg, 2, "First watched", watched=1000)
    _lesson(cfg, 3, "Not finished", watched=500, state="working")
    _lesson(cfg, 4, "Other course", watched=100, course="Something else")
    courses = find_lessons(cfg)
    assert set(courses) == {COURSE, "Something else"}
    assert [l.title for l in courses[COURSE]] == ["First watched", "Second watched"]

    book = build_course(COURSE, courses[COURSE], cfg, approval=yes())
    html = book.read_text()
    assert html.index("First watched") < html.index("Second watched")
    assert "Lesson 1 of 2" in html and "Chapter 1 of" not in html
    # Lesson pages reuse the lesson's folder for images and drop its own front matter and extras.
    assert 'src="first-watched/images/f001.jpg"' in html
    assert "Lesson question?" not in html and "only in the lesson" not in html
    assert "How do lessons 1 and 2 connect?" in html  # course-wide review questions instead
    md = (book.parent / "course.md").read_text()
    assert "## 1. First watched" in md and "### Intro" in md and "### Details" in md
    assert (book.parent / "flashcards.tsv").read_text().count("\n") == 2


def test_overview_cached_until_lessons_change(cfg):
    _lesson(cfg, 1, "Lesson one", watched=1000)
    _lesson(cfg, 2, "Lesson two", watched=2000)
    build_course(COURSE, find_lessons(cfg)[COURSE], cfg, approval=yes())
    build_course(COURSE, find_lessons(cfg)[COURSE], cfg, approval=yes())
    assert len(cfg.calls) == 1
    _lesson(cfg, 3, "Lesson three", watched=3000)
    build_course(COURSE, find_lessons(cfg)[COURSE], cfg, approval=yes())
    assert len(cfg.calls) == 2 and "Lesson 3: Lesson three" in cfg.calls[-1]


def test_course_names_match_loosely(cfg):
    _lesson(cfg, 1, "A", watched=1)
    courses = find_lessons(cfg)
    assert match_course(courses, "agentic ai for offensive cybersecurity") == COURSE
    assert match_course(courses, "offensive") == COURSE
    assert match_course(courses, "nothing like it") is None


def test_after_each_lesson_summary_waits_until_course_grows(cfg):
    """The server's rebuild (refresh=None) adds lessons without a Claude call until the course has
    grown a lot; then it writes a new summary. A refresh on request always does."""
    for n in range(1, 5):
        _lesson(cfg, n, f"Lesson {n}", watched=1000 * n)
    build_course(COURSE, find_lessons(cfg)[COURSE], cfg, refresh=None, approval=allowed(course=1))  # first book: needs a summary
    assert len(cfg.calls) == 1
    _lesson(cfg, 5, "Lesson 5", watched=5000)
    book = build_course(COURSE, find_lessons(cfg)[COURSE], cfg, refresh=None, approval=allowed(course=1))
    assert len(cfg.calls) == 1
    html = book.read_text()
    assert "covers 4 of 5 lessons" in html and "Lesson 5" in html  # the new lesson is in the book anyway
    _lesson(cfg, 6, "Lesson 6", watched=6000)
    build_course(COURSE, find_lessons(cfg)[COURSE], cfg, approval=yes())  # "Refresh course summary"
    assert len(cfg.calls) == 2
    for n in range(7, 10):
        _lesson(cfg, n, f"Lesson {n}", watched=1000 * n)
    build_course(COURSE, find_lessons(cfg)[COURSE], cfg, refresh=None, approval=allowed(course=1))  # 9 >= 6 x 1.5: grown enough
    assert len(cfg.calls) == 3
