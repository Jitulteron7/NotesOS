"""Smarter ranking of screenshot candidates (Phase 6 of docs/design/screenshot-quality-plan.md). On by
default (config: smart_ranking); the min_frame_score cut-off stays off until a notes comparison.

The usual score is time on screen plus fine detail. With smart_ranking it also counts:
- **readable text** (tesseract, local and free): a slide full of words ranks above a face;
- **transcript cues**: the speaker pointing at the screen while it's shown ("this slide",
  "as you can see", "here's the code", "this diagram"...).

min_frame_score then sends Claude only the candidates scoring at least that much, but always the
best MIN_KEEP of each section, so a section never loses its strongest images.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import ocr
from .config import Config
from .progress import task
from .util import write_json

TEXT_WORDS = 40  # this many readable words count fully
CUE_BONUS = 0.3
MIN_KEEP = 2
CUES = re.compile(
    r"\b(this|the|that|next|following) (slide|diagram|chart|graph|figure|table|picture|image|screen|example|code|output)\b"
    r"|\bas (you can|we can) see\b|\byou can see\b|\b(here|this) is (the|our|a|an)\b|\bhere's (the|our|a|an)\b"
    r"|\b(on|in) the (left|right|top|bottom)\b|\blook(ing)? at\b|\bnotice\b|\bshown here\b",
    re.IGNORECASE,
)


def rescore(frames: list[dict], segments: list[dict], cfg: Config, job_dir: Path) -> list[dict]:
    """Candidates with `score` replaced by the smart score (and `words`, `cue` added)."""
    missing = [f for f in frames if "words" not in f]
    if missing:
        with task(f"Reading the text in {len(missing)} screenshots", total=len(missing)) as bar, \
                ThreadPoolExecutor(4) as pool:
            for f, n in zip(missing, pool.map(lambda f: ocr.words(f["path"]), missing)):
                f["words"] = n
                bar.advance()
        write_json(job_dir / "frames.json", frames)  # keep the counts for next time
    out = []
    for f in frames:
        cue = has_cue(segments, f["start"], f["end"])
        out.append({**f, "cue": cue, "score": score(f, cue)})
    return out


def score(f: dict, cue: bool) -> float:
    words = f.get("words") or 0
    return round(min(f["on_screen"], 120) / 120 + 0.5 * min(f["detail"], 30) / 30
                 + min(words, TEXT_WORDS) / TEXT_WORDS + (CUE_BONUS if cue else 0), 3)


def has_cue(segments: list[dict], start: float, end: float) -> bool:
    for s in segments:
        s_end = s.get("end", s["start"])
        if s_end >= start and s["start"] <= end and CUES.search(s["text"]):
            return True
    return False
