"""Run the stages in order. Every stage caches to jobs/<id>/, so reruns resume where they stopped."""

from __future__ import annotations

import hashlib
import time
from contextlib import contextmanager
from pathlib import Path

from . import rank, usage
from .approval import Approval, NotApproved, SetAside, remove
from .chunk import make_sections
from .config import CAPTURE_INPUT_SETTINGS, Config
from .frames import find_frames
from .ingest import Source, ingest, job_id_for, load_capture
from .llm import make_chapters, write_overview, write_sections
from .render import render
from .util import fmt_ts, log, read_json, write_json

FRAMES = ["frames", "frames.json"]
# Rebuilt for free from what was captured; the AI's notes stay cached per section (see llm.write_sections).
LOCAL = [*FRAMES, "transcript.json"]
# Written by the AI. A remake moves the old ones to BEFORE after the yes, and deletes them once it is done.
PAID = ["sections", "overview.json", "chapters-topic.json"]
BEFORE = ".before-remake"
PREPARED = ".prepared"  # a remake waiting for its yes: its new screenshots and transcript


def run(source: str, cfg: Config, fresh: bool = False, redo_notes: bool = False, confirm=None) -> Path:
    """confirm(plan) is asked before anything is paid for (see approval.py). Without it, nothing is."""
    job_dir = cfg.jobs_dir / job_id_for(source)
    log(f"Job folder: {job_dir}")
    aside = SetAside(job_dir)
    redo = redo_notes and not fresh and not (job_dir / BEFORE).exists()  # else: carry on with that remake
    if fresh:
        aside.start(None)
    elif redo:
        aside.start(FRAMES)
    with _until_yes(job_dir, aside, confirm, redo) as approval:
        from .transcribe import transcribe  # imported lazily: faster-whisper is slow to import

        src = ingest(source, cfg, job_dir, on_details=lambda duration: _rough_cost(duration, cfg))
        log(f"“{src.title}” ({fmt_ts(src.duration)})")
        segments = transcribe(src, cfg, job_dir)
        return _make_notes(src, segments, cfg, job_dir, approval, cfg.notes_root(source), redo)


def run_captured(job: str | Path, cfg: Config, redo_notes: bool = False, confirm=None,
                 course_usd: float | None = None) -> Path:
    """Make notes for a lesson captured while watching (see ingest.load_capture for the layout).

    `job` is a job folder or a job id in cfg.jobs_dir. Capturing more of the lesson and running
    this again updates the notes: only sections whose transcript or screenshots changed are sent to
    the AI again. Running it again with nothing new resumes from the cache.
    confirm: as in `run`. course_usd: the cost of a course summary due after this lesson, asked along with it.
    """
    job_dir = Path(job)
    if not job_dir.is_dir():
        job_dir = cfg.jobs_dir / str(job)
    log(f"Job folder: {job_dir}")
    src = load_capture(job_dir)

    aside = SetAside(job_dir)
    stamp = _capture_stamp(job_dir, cfg)
    stamp_file = job_dir / "inputs.json"
    prepared = job_dir / PREPARED
    redo = redo_notes and not (job_dir / BEFORE).exists()
    if redo:
        aside.start([*LOCAL, "inputs.json"])
        if prepared.is_dir() and read_json(prepared / "inputs.json") == stamp:
            for p in list(prepared.iterdir()):
                p.rename(job_dir / p.name)
    if not stamp_file.exists() or read_json(stamp_file) != stamp:
        if stamp_file.exists():
            log("New captures since the last notes; updating the sections that changed")
        for name in LOCAL:
            remove(job_dir / name)
        write_json(stamp_file, stamp)
    remove(prepared)

    with _until_yes(job_dir, aside, confirm, redo) as approval:
        approval.course_usd = course_usd
        from .transcribe import transcribe

        segments = transcribe(src, cfg, job_dir)
        if not src.duration:
            # The page may not have reported a length; use the furthest point captured.
            last_frame = stamp["last_frame_ms"] / 1000 + cfg.frame_interval
            src.duration = max(segments[-1]["end"], last_frame)
        log(f"“{src.title}”{f' · {src.course}' if src.course else ''} ({fmt_ts(src.duration)}, "
            f"{stamp['frames']} screenshots)")
        try:
            return _make_notes(src, segments, cfg, job_dir, approval, cfg.notes_root(), redo)
        except NotApproved as e:
            if redo and not e.asked:  # it waits for a yes: keep what was prepared, so that isn't done twice
                prepared.mkdir()
                for name in [*LOCAL, "inputs.json"]:
                    if (job_dir / name).exists():
                        (job_dir / name).rename(prepared / name)
            raise


@contextmanager
def _until_yes(job_dir: Path, aside: SetAside, confirm, redo: bool):
    """Until the user says yes, nothing old is lost: a no, an error or Ctrl-C puts it all back."""
    approval = Approval(confirm)

    def yes() -> None:
        aside.drop()
        old = [job_dir / name for name in PAID if (job_dir / name).exists()] if redo else []
        if old:
            (job_dir / BEFORE).mkdir()
            for p in old:
                p.rename(job_dir / BEFORE / p.name)

    approval.on_yes.append(yes)
    try:
        yield approval
    except BaseException:
        aside.put_back()
        raise
    aside.drop()
    remove(job_dir / BEFORE)


def _make_notes(src: Source, segments: list[dict], cfg: Config, job_dir: Path, approval: Approval,
                out_root: Path | None = None, rewrite: bool = False) -> Path:
    started = time.time()
    frames = find_frames(src, cfg, job_dir)
    if cfg.smart_ranking and frames:
        frames = rank.rescore(frames, segments, cfg, job_dir)
    sections = make_sections(src, segments, cfg)
    log(f"Split into {len(sections)} section(s)")
    notes = write_sections(src, sections, frames, cfg, job_dir, approval, rewrite)
    overview = write_overview(src, notes, cfg, job_dir, approval)
    chapters = make_chapters(notes, cfg, job_dir, approval)
    path = render(src, chapters, overview, out_root or cfg.notes_root(), cfg.format)
    write_json(job_dir / "notes.json", {"notes_path": str(path), "time": time.time()})  # for /history
    n_img = sum(len(n["frames"]) for n in notes)
    log(f"Done: {path} ({len(chapters)} chapters, {n_img} screenshots; formats: {', '.join(cfg.format)})")
    log(usage.summary(usage.read(job_dir, since=started)))
    return path


def _rough_cost(duration: float, cfg: Config) -> None:
    from .ask import cost_text, time_text
    from .llm import rough_plan

    p = rough_plan(duration, cfg)
    log(f"{fmt_ts(duration)} of video with {cfg.model}: roughly {cost_text(p)}, {time_text(p)} once it's downloaded "
        "and transcribed. You're asked before anything is paid for.")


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
