"""Leaving out intro/outro cards and slides repeated across a course (notesos/skip.py)."""

from __future__ import annotations

import shutil
from pathlib import Path

import imagehash
import pytest
from PIL import Image, ImageDraw, ImageFont

from notesos import skip
from notesos.config import Config
from notesos.ingest import Source
from notesos.util import write_json

FONT = ImageFont.load_default(size=44)
needs_tesseract = pytest.mark.skipif(not shutil.which("tesseract"), reason="needs tesseract")


def card(path: Path, text: str) -> str:
    img = Image.new("RGB", (1280, 720), "#123456")
    ImageDraw.Draw(img).text((380, 330), text, fill="white", font=FONT)
    img.save(path)
    return str(path)


def slide(path: Path, title: str, lines: int = 8) -> str:
    img = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(img)
    d.text((60, 40), title, fill="black", font=FONT)
    for i in range(lines):
        d.text((80, 140 + i * 66), f"Step {i + 1}: check the alert source and owner", fill="black", font=FONT)
    img.save(path)
    return str(path)


@needs_tesseract
def test_intro_and_outro_cards(tmp_path: Path):
    c = [
        {"id": "a", "start": 2, "path": card(tmp_path / "a.jpg", "Welcome")},
        {"id": "b", "start": 8, "path": slide(tmp_path / "b.jpg", "Agenda")},  # real text near the start: kept
        {"id": "c", "start": 300, "path": card(tmp_path / "c.jpg", "Thanks")},  # mid-video: kept
        {"id": "d", "start": 590, "path": card(tmp_path / "d.jpg", "Subscribe")},
    ]
    out = skip.intro_outro(c, 600)
    assert set(out) == {"a", "d"} and out["a"].startswith("intro") and out["d"].startswith("outro")


def test_window():
    assert skip.edge_window(60) == 10 and skip.edge_window(400) == 20 and skip.edge_window(3600) == 30


@needs_tesseract
def test_course_repeats(tmp_path: Path):
    cfg = Config()
    cfg.jobs_dir = tmp_path / "jobs"
    banner = slide(tmp_path / "banner.jpg", "Google SecOps: Intro to SOAR", lines=1)
    h = str(imagehash.phash(Image.open(banner)))

    def job(name: str, course: str, frames: list[dict] | None) -> Path:
        d = cfg.jobs_dir / name
        d.mkdir(parents=True)
        write_json(d / "source.json", {"title": name, "course": course})
        if frames is not None:
            write_json(d / "frames.json", frames)
        return d

    lookalike = slide(tmp_path / "look.jpg", "Google SecOps: Environments", lines=1)  # same layout, other words
    job("cap-1", "SOAR", [{"id": "f1", "path": banner, "hash": h}])
    job("cap-2", "Other course", [{"id": "f1", "path": slide(tmp_path / "x.jpg", "Unrelated", 3)}])
    me = job("cap-3", "SOAR", None)
    src = Source(job_id="cap-3", title="Playbooks", video_path=None, duration=300, kind="capture", course="SOAR")
    mine = [
        {"id": "f00002", "path": banner, "hash": h},  # the course banner again
        {"id": "f00060", "path": slide(tmp_path / "new.jpg", "Playbook menu", 6)},
        {"id": "f00090", "path": lookalike, "hash": str(imagehash.phash(Image.open(lookalike)))},
    ]
    out = skip.course_repeats(mine, src, cfg, me)
    assert list(out) == ["f00002"] and "cap-1" in out["f00002"]
    assert skip.course_repeats(mine, Source(job_id="x", title="t", video_path=None, duration=1), cfg, me) == {}
