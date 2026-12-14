"""Run the stages in order. Every stage caches to jobs/<id>/, so reruns resume where they stopped."""

from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path

from . import rank, usage
from .chunk import make_sections
from .config import CAPTURE_INPUT_SETTINGS, Config
from .frames import find_frames
from .ingest import Source, ingest, job_id_for, load_capture
from .llm import make_chapters, write_overview, write_sections
from .render import render
from .util import fmt_ts, log, read_json, write_json

# Everything worked out from a job's inputs. Removing these rewrites the notes but keeps the inputs.
DERIVED = ["sections", "frames", "overview.json", "chapters-topic.json", "frames.json"]
# Rebuilt for free from what was captured; Claude's notes stay cached per section (see llm.write_sections).
LOCAL = ["frames", "frames.json", "transcript.json"]


def run(source: str, cfg: Config, fresh: bool = False, redo_notes: bool = False, confirm=None) -> Path:
    job_dir = cfg.jobs_dir / job_id_for(source)
    if fresh and job_dir.exists():
        shutil.rmtree(job_dir)
    elif redo_notes:
        _clear(job_dir, DERIVED)
    log(f"Job folder: {job_dir}")

    from .transcribe import transcribe  # imported lazily: faster-whisper is slow to import

    src = ingest(source, cfg, job_dir, on_details=lambda duration: _rough_cost(duration, cfg))
    log(f"“{src.title}” ({fmt_ts(src.duration)})")
    segments = transcribe(src, cfg, job_dir)
    return _make_notes(src, segments, cfg, job_dir, confirm, cfg.notes_root(source))


def run_captured(job: str | Path, cfg: Config, redo_notes: bool = False, confirm=None) -> Path:
    """Make notes for a lesson captured while watching (see ingest.load_capture for the layout).

    `job` is a job folder or a job id in cfg.jobs_dir. Capturing more of the lesson and running
    this again updates the notes: only sections whose transcript or screenshots changed are sent to
    Claude again. Running it again with nothing new resumes from the cache.
    """
    job_dir = Path(job)
    if not job_dir.is_dir():
        job_dir = cfg.jobs_dir / str(job)
    log(f"Job folder: {job_dir}")
    src = load_capture(job_dir)

    stamp = _capture_stamp(job_dir, cfg)
    stamp_file = job_dir / "inputs.json"
    if redo_notes or not stamp_file.exists() or read_json(stamp_file) != stamp:
        if stamp_file.exists() and not redo_notes:
            log("New captures since the last notes; updating the sections that changed")
        _clear(job_dir, (DERIVED if redo_notes else []) + LOCAL)
        write_json(stamp_file, stamp)

    from .transcribe import transcribe

    segments = transcribe(src, cfg, job_dir)
    if not src.duration:
        # The page may not have reported a length; use the furthest point captured.
        last_frame = stamp["last_frame_ms"] / 1000 + cfg.frame_interval
        src.duration = max(segments[-1]["end"], last_frame)
    log(f"“{src.title}”{f' · {src.course}' if src.course else ''} ({fmt_ts(src.duration)}, "
        f"{stamp['frames']} screenshots)")
    return _make_notes(src, segments, cfg, job_dir, confirm, cfg.notes_root())


def _make_notes(src: Source, segments: list[dict], cfg: Config, job_dir: Path, confirm=None,
                out_root: Path | None = None) -> Path:
    started = time.time()
    frames = find_frames(src, cfg, job_dir)
    if cfg.smart_ranking and frames:
        frames = rank.rescore(frames, segments, cfg, job_dir)
    sections = make_sections(src, segments, cfg)
    log(f"Split into {len(sections)} section(s)")
    notes = write_sections(src, sections, frames, cfg, job_dir, confirm)
    overview = write_overview(src, notes, cfg, job_dir)
    chapters = make_chapters(notes, cfg, job_dir)
    path = render(src, chapters, overview, out_root or cfg.notes_root(), cfg.format)
    write_json(job_dir / "notes.json", {"notes_path": str(path), "time": time.time()})  # for /history
    n_img = sum(len(n["frames"]) for n in notes)
    log(f"Done: {path} ({len(chapters)} chapters, {n_img} screenshots; formats: {', '.join(cfg.format)})")
    log(usage.summary(usage.read(job_dir, since=started)))
    return path


def _rough_cost(duration: float, cfg: Config) -> None:
    from .llm import rough_plan

    p = rough_plan(duration, cfg)
    log(f"{fmt_ts(duration)} of video: notes will cost roughly ${p.low:.2f}–${p.high:.2f} with {cfg.model}"
        + (" as a batch" if cfg.batch else "") + " (exact figure once the transcript is ready)")


def _capture_stamp(job_dir: Path, cfg: Config) -> dict:
    """What has been captured so far, plus the settings that change the screenshots or the transcript.
    When it changes, those are rebuilt; Claude's notes stay cached per section."""
    shots = sorted(p.name for p in (job_dir / "frames_raw").glob("t*.jpg"))
    captions = job_dir / "captions.json"
    st = captions.stat() if captions.exists() else None
    audio = sorted(f"{p.name}:{p.stat().st_size}" for p in (job_dir / "audio").glob("a*.webm"))
    return {
        "audio": hashlib.sha1("\n".join(audio).encode()).hexdigest()[:16] if audio else None,
        "frames": len(shots),
        "last_frame_ms": int(shots[-1][1:-4]) if shots else 0,
        "frames_hash": hashlib.sha1("\n".join(shots).encode()).hexdigest()[:16],
        "captions": [st.st_size, st.st_mtime_ns] if st else None,
        "settings": {k: getattr(cfg, k) for k in CAPTURE_INPUT_SETTINGS},
    }


def _clear(job_dir: Path, names: list[str]) -> None:
    for name in names:
        p = job_dir / name
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)
