"""Find on-screen visuals worth keeping (slides, diagrams, code, demos).

Approach: take a frame when the picture changes and settles (scenes.py; or every few
seconds where that can't be done), group consecutive frames that look
the same (perceptual hash), and keep groups that stay on screen long enough.
Slides and diagrams sit still for a while; talking heads and B-roll change
constantly or look alike from group to group. Each kept group is scored by how
long it stayed and how much fine detail (text, lines) it has, and Claude makes
the final call on which ones go in the notes.
"""

from __future__ import annotations

from bisect import bisect_right
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image, ImageFilter, ImageStat

from . import crop, scenes, skip
from .config import Config
from .ingest import Source
from .progress import task
from .util import log, read_json, run, write_json

# A frame candidate is {"id", "path", "time", "start", "end", "on_screen", "detail", "score"}


def find_frames(src: Source, cfg: Config, job_dir: Path) -> list[dict]:
    cache = job_dir / "frames.json"
    if cache.exists():
        return read_json(cache)
    if cfg.screenshots == "off":
        write_json(cache, [])
        return []

    raw_dir = job_dir / "frames_raw"
    scenes_path = job_dir / "scenes.json"
    if src.kind != "capture":
        if cfg.capture_on_change and not (raw_dir / ".done").exists():
            if not (raw_dir / ".done-scenes").exists():
                scenes.extract(Path(src.video_path), raw_dir, scenes_path, cfg.change_threshold, cfg.backup_interval,
                               src.duration)
        elif not (raw_dir / ".done").exists():
            scenes_path.unlink(missing_ok=True)
            _extract(Path(src.video_path), cfg.frame_interval, raw_dir)
    if (raw_dir / ".done").exists() and src.kind != "capture":
        timed = [(t, t, t + cfg.frame_interval, p) for t, p in
                 ((_time_of(p, cfg.frame_interval), p) for p in sorted(raw_dir.glob("f*.jpg")))]
    else:
        # Named t<milliseconds>.jpg by video time: sent while watching, or taken on change offline.
        shots = sorted((int(p.stem[1:]) / 1000, p) for p in raw_dir.glob("t*.jpg") if p.stem[1:].isdigit())
        timed = _on_screen(shots, read_json(scenes_path) if scenes_path.exists() else [], cfg.frame_interval)

    with task(f"Choosing screenshots from {len(timed)} frames") as t:
        groups = _group(timed, cfg)
        candidates = _collapse_builds(_select(groups, cfg, job_dir / "frames"), cfg)
        candidates = _skip(candidates, src, cfg, job_dir)
        write_json(cache, candidates)
        t.finish(f"Screenshots: {len(timed)} frames → {len(candidates)} candidates")
    return candidates


def _extract(video: Path, interval: float, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("f*.jpg"):
        old.unlink()
    with task(f"Sampling a frame every {interval:g}s"):
        _ffmpeg_frames(video, interval, out_dir)
    (out_dir / ".done").touch()


def _ffmpeg_frames(video: Path, interval: float, out_dir: Path) -> None:
    run([
        "ffmpeg", "-y", "-v", "error", "-i", str(video),
        "-vf", f"fps=1/{interval},scale='min(1280,iw)':-2",
        "-q:v", "3", str(out_dir / "f%06d.jpg"),
    ])


def _time_of(path: Path, interval: float) -> float:
    # ffmpeg's fps filter numbers frames from 1; frame n covers ~((n-1)*interval)
    return (int(path.stem[1:]) - 1) * interval


def _fine(path: Path, width: int) -> float:
    """How much small detail (small text, thin lines) is lost when the frame is shrunk to `width`:
    the % of pixels that change by a clear step (over 40 of 255) after shrinking and enlarging back.
    0 for frames no wider than `width`. On a 1080p lecture: about 1–2.6 for screen-recorded slides
    with small print, 0.5–1.2 for slides filmed on a projector, 0.2–0.5 for a talking head."""
    with Image.open(path) as img:
        if img.width <= width:
            return 0.0
        grey = img.convert("L")
    small = grey.resize((width, round(grey.height * width / grey.width)), Image.LANCZOS).resize(grey.size, Image.LANCZOS)
    a = np.asarray(grey, dtype=np.int16)
    b = np.asarray(small, dtype=np.int16)
    return round(float((np.abs(a - b) > 40).mean() * 100), 3)


def _detail(img: Image.Image) -> float:
    """Edge density: high for slides/code/diagrams, low for faces and blur."""
    edges = img.convert("L").resize((320, 180)).filter(ImageFilter.FIND_EDGES)
    return ImageStat.Stat(edges).mean[0]


SPAN_SLACK = 0.6  # a screenshot this close to a span's edges still belongs to it


def _on_screen(shots: list[tuple[float, Path]], spans: list[dict], interval: float) -> list[tuple]:
    """When each screenshot's picture appeared and was replaced: (time, start, end, path).

    With the timeline of changes (screenshots taken on change), a screenshot's picture starts at
    the last change before it (or when it was taken, if nothing changed since the screenshot
    before) and lasts until the next screenshot's picture starts, within the stretch that was
    actually played. Screenshots outside any known stretch (taken every `interval` seconds)
    cover the `interval` after them, as before.
    """
    out = {p: (t, t, t + interval, p) for t, p in shots}
    done: set[Path] = set()
    for span in sorted(spans, key=lambda s: s["start"]):
        lo, hi = span["start"], span["end"]
        inside = [(t, p) for t, p in shots if p not in done and lo - SPAN_SLACK <= t <= hi + SPAN_SLACK]
        if not inside:
            continue
        cuts = sorted(c for c in span.get("changes", []) if lo <= c <= hi)
        starts = []
        prev = None
        for t, _ in inside:
            i = bisect_right(cuts, t) - 1  # last change at or before t
            if prev is None:
                starts.append(cuts[i] if i >= 0 else min(lo, t))
            else:
                starts.append(cuts[i] if i >= 0 and cuts[i] > prev else t)
            prev = t
        for i, (t, p) in enumerate(inside):
            end = starts[i + 1] if i + 1 < len(inside) else max(hi, t)
            out[p] = (t, min(starts[i], t), max(end, t), p)
            done.add(p)
    return sorted(out.values(), key=lambda x: x[0])


def _group(timed: list[tuple], cfg: Config) -> list[dict]:
    """Join consecutive frames that look the same. A gap in time (a part that was skipped
    or not captured) always starts a new group, so it never counts as time on screen.
    `timed` holds (time, start, end, path): when the picture appeared and was replaced."""
    groups: list[dict] = []
    max_gap = cfg.frame_interval * 0.5
    prev_end: float | None = None
    for t, start, end, p in timed:
        with Image.open(p) as img:
            h = imagehash.phash(img)
            detail = _detail(img)
        contiguous = prev_end is not None and start - prev_end <= max_gap
        prev_end = end
        if groups and contiguous and h - groups[-1]["hash"] <= cfg.dedupe_threshold:
            g = groups[-1]
            g["end"] = max(g["end"], end)
            # Keep the most detailed frame of the run: slides often build up step by step.
            if detail >= g["detail"]:
                g.update(path=p, time=t, detail=detail, hash=h)
        else:
            groups.append({"hash": h, "path": p, "time": t, "start": start, "end": end, "detail": detail})
    return groups


def _select(groups: list[dict], cfg: Config, out_dir: Path) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    kept: list[dict] = []
    seen_hashes: list[imagehash.ImageHash] = []
    min_detail = 6.0 if cfg.screenshots == "slides" else 3.0

    for g in groups:
        on_screen = g["end"] - g["start"]
        if on_screen < cfg.min_on_screen or g["detail"] < min_detail:
            continue
        # Skip visuals that already appeared earlier (e.g. returning to the same slide).
        if any(g["hash"] - h <= cfg.dedupe_threshold for h in seen_hashes):
            continue
        seen_hashes.append(g["hash"])

        fid = f"f{int(g['time']):05d}"
        dest = out_dir / f"{fid}.jpg"
        cropped = crop.save(Path(g["path"]), dest, cfg.crop)  # black bars, or a slide on a background
        fine = _fine(dest, cfg.image_width)
        kept.append({
            "id": fid,
            "path": str(dest),
            "source": str(g["path"]),  # the uncropped frame
            "hash": str(g["hash"]),  # perceptual hash of it, to spot the same slide in other lessons
            "crop": cropped,
            "fine": fine,  # small text that shrinking to image_width would blur (see _fine)
            "time": g["time"],
            "start": g["start"],
            "end": g["end"],
            "on_screen": on_screen,
            "detail": round(g["detail"], 2),
            # Long-lived, detailed frames are the most likely slides.
            "score": round(min(on_screen, 120) / 120 + min(g["detail"], 30) / 30, 3),
        })
    return kept


BUILD_MISSING = 0.08  # share of the earlier frame's edges allowed to be missing from the later one
BUILD_GROWTH = 1.03  # the later frame must have at least this much more edge content


def _edges(path: str):
    with Image.open(path) as img:
        e = img.convert("L").resize((320, 180)).filter(ImageFilter.FIND_EDGES)
        # A little blur so text that shifts by a pixel or two between builds still lines up.
        return e.point(lambda v: 255 if v > 40 else 0).filter(ImageFilter.MaxFilter(3))


def _builds_on(earlier: dict, later: dict, cfg: Config) -> bool:
    """True when `later` is `earlier` with more added (a slide revealing its next bullet):
    nearly every edge of the earlier frame is still there, and there is more."""
    if later["start"] - earlier["end"] > cfg.frame_interval * 1.5:  # not shown back to back
        return False
    try:
        # Uncropped frames, so two steps of a slide line up even if only one was cropped.
        a, b = _edges(earlier.get("source", earlier["path"])), _edges(later.get("source", later["path"]))
    except OSError:
        return False
    pa, pb = a.tobytes(), b.tobytes()
    n_a = sum(1 for v in pa if v)
    n_b = sum(1 for v in pb if v)
    if not n_a or n_b < n_a * BUILD_GROWTH:
        return False
    missing = sum(1 for va, vb in zip(pa, pb) if va and not vb)
    return missing / n_a <= BUILD_MISSING


def _collapse_builds(candidates: list[dict], cfg: Config) -> list[dict]:
    """Keep only the finished state of a slide that builds up step by step. The kept frame takes
    over the first step's start, so it lands in the section (and timestamp) where the slide began."""
    out: list[dict] = []
    for c in candidates:
        if out and _builds_on(out[-1], c, cfg):
            first = out[-1]
            on_screen = c["end"] - first["start"]
            c = {**c, "start": first["start"], "on_screen": on_screen,
                 "score": round(min(on_screen, 120) / 120 + min(c["detail"], 30) / 30, 3)}
            out[-1] = c
        else:
            out.append(c)
    return out


def _skip(candidates: list[dict], src: Source, cfg: Config, job_dir: Path) -> list[dict]:
    """Phase 5 rules (off by default): intro/outro cards and slides repeated from other lessons.
    What was left out, and why, goes to frames_skipped.json."""
    reasons: dict[str, str] = {}
    if cfg.skip_intro_outro:
        reasons |= skip.intro_outro(candidates, src.duration)
    if cfg.skip_course_repeats:
        reasons |= skip.course_repeats(candidates, src, cfg, job_dir)
    path = job_dir / "frames_skipped.json"
    if not reasons:
        path.unlink(missing_ok=True)
        return candidates
    write_json(path, [{"id": c["id"], "time": c["time"], "path": c["path"], "reason": reasons[c["id"]]}
                      for c in candidates if c["id"] in reasons])
    log(f"Left out {len(reasons)} screenshots: " + "; ".join(f"{k} {v}" for k, v in sorted(reasons.items())))
    return [c for c in candidates if c["id"] not in reasons]


def frames_for(frames: list[dict], start: float, end: float, limit: int,
               min_score: float | None = None, keep: int = 2) -> list[dict]:
    """Best candidates first shown inside [start, end), returned in time order. With min_score, only
    those scoring at least that, but always the best `keep` (see rank.py)."""
    inside = [f for f in frames if start <= f["start"] < end]
    best = sorted(inside, key=lambda f: f["score"], reverse=True)[:limit]
    if min_score is not None:
        best = best[:keep] + [f for f in best[keep:] if f["score"] >= min_score]
    return sorted(best, key=lambda f: f["time"])
