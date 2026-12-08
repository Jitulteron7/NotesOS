"""Leave out screenshots that never belong in notes (Phase 5 of docs/design/screenshot-quality-plan.md).
Both rules are off by default (config: skip_intro_outro, skip_course_repeats) until a before/after
comparison of notes shows nothing is lost.

- **Intro and outro cards:** a candidate that appears in the first or last moments of the video
  (5% of it, between 10 and 30 s) and has almost no readable words: a title card, a logo, a
  "subscribe" end screen. A slide with real text there is kept. Needs tesseract; without it
  nothing is skipped.
- **Course repeats:** a slide that is the same as a candidate of another lesson of the same course
  that was made into notes before (the course banner, the same agenda slide every lesson): it looks
  the same (perceptual hash) *and* has the same words (tesseract). Sparse slides of one template
  look alike even when their titles differ; the words tell them apart. Needs tesseract.
  A lesson only sees other lessons' kept candidates, so the first lesson made keeps the slide.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import imagehash
from PIL import Image

from . import ocr
from .config import Config
from .ingest import Source
from .util import read_json

CARD_WORDS = 5  # a card has at most this many readable words
SAME_WORDS = 0.9  # share of words two slides must have in common to be the same slide


def edge_window(duration: float) -> float:
    return min(30.0, max(10.0, 0.05 * duration))


def intro_outro(candidates: list[dict], duration: float) -> dict[str, str]:
    """{candidate id: reason} for title and end cards."""
    window = edge_window(duration)
    out = {}
    for c in candidates:
        intro = c["start"] < window
        outro = duration > 2 * window and c["start"] >= duration - window
        if not (intro or outro):
            continue
        n = ocr.words(c["path"])
        if n is not None and n <= CARD_WORDS:
            out[c["id"]] = f"{'intro' if intro else 'outro'} card ({n} readable words)"
    return out


def course_repeats(candidates: list[dict], src: Source, cfg: Config, job_dir: Path) -> dict[str, str]:
    """{candidate id: reason} for slides already among another lesson's candidates in the course."""
    if not src.course:
        return {}
    if not shutil.which("tesseract"):
        return {}
    seen: list[tuple[imagehash.ImageHash, dict, str]] = []
    for s in Path(cfg.jobs_dir).glob("*/source.json"):
        other = s.parent
        if other.resolve() == job_dir.resolve() or not (other / "frames.json").exists():
            continue
        try:
            meta = read_json(s)
        except (OSError, ValueError):
            continue
        if meta.get("course") != src.course:
            continue
        for c in read_json(other / "frames.json"):
            h = _hash(c)
            if h is not None:
                seen.append((h, c, meta.get("title") or other.name))
    out = {}
    for c in candidates:
        h = _hash(c)
        if h is None:
            continue
        for sh, oc, title in seen:
            if h - sh <= cfg.dedupe_threshold and _same_words(c, oc):
                out[c["id"]] = f"also in “{title}”"
                break
    return out


def _same_words(a: dict, b: dict) -> bool:
    wa, wb = ocr.read(a["path"]), ocr.read(b["path"]) if Path(b["path"]).exists() else None
    if not wa or not wb:
        return False  # can't tell: keep it
    sa, sb = set(wa), set(wb)
    return len(sa & sb) / len(sa | sb) >= SAME_WORDS


def _hash(c: dict) -> imagehash.ImageHash | None:
    if c.get("hash"):
        return imagehash.hex_to_hash(c["hash"])
    path = c.get("source") or c.get("path")
    if not path or not Path(path).exists():
        return None
    with Image.open(path) as img:
        return imagehash.phash(img)
