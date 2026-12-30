"""Split the transcript into sections Claude can handle one at a time."""

from __future__ import annotations

from .config import Config
from .ingest import Source

# A section is {"index", "start", "end", "chapter", "segments"}

MIN_TAIL = 120  # seconds; a shorter section joins the one before it (see make_sections)
MAX_HOURS = 24


def make_sections(src: Source, segments: list[dict], cfg: Config) -> list[dict]:
    length = cfg.section_minutes * 60
    duration = src.duration or segments[-1]["end"]
    if cfg.use_chapters and len(src.chapters) >= 2:
        bounds = _chapter_bounds(src, cfg)
    elif duration <= length * 1.5:
        bounds = [(0.0, float("inf"), None)]  # one call for short lessons (notes and overview together)
    elif src.kind == "capture":
        # Fixed slots, so capturing more of a lesson only changes the last section (whose notes are
        # rewritten) instead of moving every boundary and rewriting them all.
        bounds = _grid_bounds(length)
    else:
        bounds = _even_bounds(duration, length)

    sections = []
    for start, end, chapter in bounds:
        segs = [s for s in segments if start <= s["start"] < end]
        if not segs:
            continue
        sections.append({"start": start, "end": end, "chapter": chapter, "segments": segs})

    # Join a short section (under 2 minutes of transcript) to the one before it, until that one is a full
    # section long: a video with only short chapters gets several sections, not one. A short last section
    # always joins.
    merged: list[dict] = []
    for i, sec in enumerate(sections):
        short = min(sec["end"], sec["segments"][-1]["end"]) - sec["start"] < MIN_TAIL
        if merged and short and (i == len(sections) - 1 or sec["start"] - merged[-1]["start"] < length):
            merged[-1]["end"] = sec["end"]
            merged[-1]["segments"] += sec["segments"]
            if sec["chapter"]:
                merged[-1]["chapter"] = " / ".join(filter(None, (merged[-1]["chapter"], sec["chapter"])))
        else:
            merged.append(sec)
    for i, sec in enumerate(merged):
        sec["index"] = i
    return merged


def _chapter_bounds(src: Source, cfg: Config) -> list[tuple[float, float, str | None]]:
    """Use the creator's chapters, splitting any chapter longer than ~1.5x the section length."""
    limit = cfg.section_minutes * 60
    out = []
    for c in src.chapters:
        start, end = float(c["start_time"]), float(c["end_time"])
        parts = max(1, round((end - start) / limit)) if end - start > limit * 1.5 else 1
        step = (end - start) / parts
        for p in range(parts):
            title = c["title"] if parts == 1 else f"{c['title']} (part {p + 1})"
            out.append((start + p * step, start + (p + 1) * step, title))
    out[-1] = (out[-1][0], float("inf"), out[-1][2])
    return out


def _grid_bounds(length: float) -> list[tuple[float, float, None]]:
    bounds = [(i * length, (i + 1) * length, None) for i in range(int(MAX_HOURS * 3600 // length))]
    bounds[-1] = (bounds[-1][0], float("inf"), None)
    return bounds


def _even_bounds(duration: float, length: float) -> list[tuple[float, float, None]]:
    n = max(1, round(duration / length))
    step = duration / n
    bounds = [(i * step, (i + 1) * step, None) for i in range(n)]
    bounds[-1] = (bounds[-1][0], float("inf"), None)
    return bounds
