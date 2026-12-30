"""`notesos serve`: receives screenshots and captions from the browser extension while you watch,
and turns each finished lesson into notes with the normal pipeline.

Listens on 127.0.0.1 unless `capture_host` says otherwise (a container or a server). Every request
except /health and /notes needs the token from ~/.notesos/token in the X-Notesos-Token header (the
extension's options page asks for it once).
"""

from __future__ import annotations

import io
import json
import re
import secrets
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from . import usage
from .config import (
    NOTE_SETTINGS_PATH,
    Config,
    config_from_snapshot,
    describe_settings,
    lesson_snapshot,
    note_summary,
    save_note_overrides,
)
from .ingest import Source, capture_job_id
from .util import log, read_json, write_json

TOKEN_FILE = Path.home() / ".notesos" / "token"
JOB_RE = re.compile(r"^cap-[0-9a-f]{12}$")
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_AUDIO_BYTES = 64 * 1024 * 1024  # a few minutes of Opus is well under 5 MB
MAX_FRAME_WIDTH = 1920  # frames read from the video itself can be full HD
MAX_SECONDS = 24 * 3600
MAX_SPANS = 5000  # stretches of continuous playing kept per lesson
REPLACE_WITHIN = 1.0  # seconds: a new screenshot this close to an old one replaces it


def load_token(path: Path = TOKEN_FILE) -> str:
    """The shared secret between this server and the extension; made on first use."""
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    path.write_text(token + "\n")
    path.chmod(0o600)
    return token


# ---------- Request bodies ----------

class SessionIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    title: str = Field(min_length=1, max_length=300)
    course: str | None = Field(default=None, max_length=300)
    site: str | None = Field(default=None, max_length=100)
    duration: float | None = Field(default=None, ge=0, le=MAX_SECONDS)


class ApproveIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)


class Span(BaseModel):
    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    start: float = Field(ge=0, le=MAX_SECONDS)
    end: float = Field(ge=0, le=MAX_SECONDS)
    changes: list[float] = Field(default_factory=list, max_length=20000)


class ScenesIn(BaseModel):
    spans: list[Span] = Field(max_length=100)


class Caption(BaseModel):
    start: float = Field(ge=0, le=MAX_SECONDS)
    end: float | None = Field(default=None, ge=0, le=MAX_SECONDS)
    text: str = Field(max_length=2000)


class CaptionsIn(BaseModel):
    segments: list[Caption] = Field(max_length=20000)


# ---------- App ----------

def create_app(cfg: Config, token: str, allowed_hosts: set[str] | None = None,
               settings_path: Path | None = None) -> FastAPI:
    """`allowed_hosts` guards against DNS rebinding: a web page can't reach us under another name."""
    port = cfg.capture_port
    hosts = allowed_hosts or {f"127.0.0.1:{port}", f"localhost:{port}", *cfg.allowed_hosts}
    settings_path = settings_path or NOTE_SETTINGS_PATH
    jobs_dir = cfg.jobs_dir
    output_dir = cfg.notes_root()
    output_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Notes OS capture server", docs_url=None, redoc_url=None, openapi_url=None)
    # The extension's service worker calls us; ordinary web pages may not read our responses.
    app.add_middleware(CORSMiddleware, allow_origin_regex=r"^chrome-extension://[a-p]{32}$",
                       allow_methods=["GET", "POST", "PUT"], allow_headers=["X-Notesos-Token", "Content-Type"])

    @app.middleware("http")
    async def check_host(request: Request, call_next):
        if request.headers.get("host") not in hosts:
            return JSONResponse({"detail": "Unknown host"}, status_code=400)
        return await call_next(request)

    def auth(x_notesos_token: str | None = Header(default=None)) -> None:
        if not x_notesos_token or not secrets.compare_digest(x_notesos_token, token):
            raise HTTPException(401, "Missing or wrong token. Copy it from ~/.notesos/token into the extension's options.")

    runner = _Runner(cfg, settings_path)

    def job_dir_for(job_id: str) -> Path:
        if not JOB_RE.match(job_id):
            raise HTTPException(404, "Unknown session")
        d = jobs_dir / job_id
        if not (d / "source.json").exists():
            raise HTTPException(404, "Unknown session")
        return d

    def status(job_dir: Path) -> dict:
        src = read_json(job_dir / "source.json")
        caps = job_dir / "captions.json"
        out = {
            "job_id": job_dir.name,
            "title": src["title"],
            "course": src.get("course"),
            "url": src.get("url"),
            "frames": sum(1 for _ in (job_dir / "frames_raw").glob("t*.jpg")),
            "caption_segments": len(read_json(caps)) if caps.exists() else 0,
            "audio_chunks": sum(1 for _ in (job_dir / "audio").glob("a*.webm")),
            # capturing → preparing (free) → waiting (for a yes to `estimate`) → working → done
            "state": "capturing", "error": None, "notes_path": None, "notes_url": None, "estimate": None,
            "frame_interval": cfg.frame_interval,  # the extension takes one screenshot per this many video seconds
            # ...or, where it can read the video's pixels, one whenever the picture changes (scenes.py)
            "scene": {"on": cfg.capture_on_change, "change": cfg.change_threshold, "backup": cfg.backup_interval},
        }
        st = job_dir / "status.json"
        if st.exists():
            out.update(read_json(st))
        out["can_decline"] = (out.pop("before", None) or {}).get("state") == "done"  # there are older notes to keep
        out.pop("redo", None)
        if out["state"] in ("preparing", "working") and not runner.is_running(job_dir.name):
            out.update(state="error", error="Stopped before the notes were finished (server restarted). Finish again.")
        rows = usage.read(job_dir)
        out["cost_usd"] = usage.total(rows)["usd"] if rows else None
        if src.get("course"):
            from .util import slugify

            book = output_dir / slugify(src["course"]) / "index.html"
            out["course_url"] = f"/notes/{slugify(src['course'])}/index.html" if book.exists() else None
            out["course_estimate"] = runner.course_estimates.get(slugify(src["course"]))
            out["course_refreshing"] = runner.is_running("course:" + slugify(src["course"]))
        saved = job_dir / "settings.json"
        if saved.exists():
            out["note_summary"] = note_summary(read_json(saved))  # how this lesson's notes were made
        if out["notes_path"]:
            try:
                rel = Path(out["notes_path"]).resolve().relative_to(output_dir.resolve())
                out["notes_url"] = f"/notes/{rel.as_posix()}"
            except ValueError:
                pass
        return out

    @app.get("/health")
    def health(x_notesos_token: str | None = Header(default=None)):
        ok = bool(x_notesos_token) and secrets.compare_digest(x_notesos_token, token)
        # asks_first: notes are never started without a yes; the extension refuses to use a server without it.
        return {"ok": True, "app": "notesos", "authorized": ok, "asks_first": True}

    def note_settings_or_422():
        try:
            return describe_settings(cfg, settings_path)
        except (ValueError, OSError, json.JSONDecodeError) as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/settings", dependencies=[Depends(auth)])
    def get_settings():
        """The note defaults the options page shows, built from Config so new choices appear on their own."""
        return note_settings_or_422()

    @app.put("/settings", dependencies=[Depends(auth)])
    def put_settings(body: dict = Body(...)):
        """Save the overrides. A value equal to the server's config.yaml is forgotten, not stored."""
        try:
            save_note_overrides(cfg, body, settings_path)
        except (ValueError, OSError, json.JSONDecodeError) as e:
            raise HTTPException(422, str(e)) from None
        log("Note settings updated")
        return note_settings_or_422()

    @app.get("/sessions", dependencies=[Depends(auth)])
    def list_sessions():
        dirs = sorted((d for d in jobs_dir.glob("cap-*") if (d / "source.json").exists()),
                      key=lambda d: d.stat().st_mtime, reverse=True)
        return [status(d) for d in dirs[:50]]

    @app.post("/sessions", dependencies=[Depends(auth)])
    def start_session(body: SessionIn):
        job_id = capture_job_id(body.url)
        job_dir = jobs_dir / job_id
        (job_dir / "frames_raw").mkdir(parents=True, exist_ok=True)
        path = job_dir / "source.json"
        old = read_json(path) if path.exists() else {}
        src = Source(
            job_id=job_id, title=body.title, video_path=None,
            duration=body.duration or old.get("duration") or 0,
            url=body.url, kind="capture",
            site=body.site or old.get("site"), course=body.course or old.get("course"),
        )
        write_json(path, asdict(src))
        if not old:
            log(f"New lesson: “{body.title}”" + (f" ({body.course})" if body.course else "") + f" → {job_id}")
        return status(job_dir)

    @app.get("/sessions/{job_id}", dependencies=[Depends(auth)])
    def get_session(job_id: str):
        job_dir = job_dir_for(job_id)
        return {**status(job_dir), "course_lessons": runner.course_lessons(job_dir)}

    @app.post("/sessions/{job_id}/frames", dependencies=[Depends(auth)])
    async def add_frame(job_id: str, t: float = Form(..., ge=0, le=MAX_SECONDS), image: UploadFile = File(...),
                        scene: bool = Form(False)):
        job_dir = job_dir_for(job_id)
        data = await image.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Screenshot too large")
        try:
            with Image.open(io.BytesIO(data)) as img:
                img = img.convert("RGB")
                if img.width > MAX_FRAME_WIDTH:
                    img = img.resize((MAX_FRAME_WIDTH, round(img.height * MAX_FRAME_WIDTH / img.width)))
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=90)  # sharp text on slides and code
        except (UnidentifiedImageError, OSError):
            raise HTTPException(400, "Not an image")

        raw = job_dir / "frames_raw"
        raw.mkdir(exist_ok=True)
        # Rewatching a part replaces its screenshots instead of adding more: anything within a second
        # of this one, and for screenshots taken on a timer (not on change), anything in the same slot.
        slot = int(t // cfg.frame_interval)
        for old in raw.glob("t*.jpg"):
            if not old.stem[1:].isdigit():
                continue
            ot = int(old.stem[1:]) / 1000
            if abs(ot - t) <= REPLACE_WITHIN or (not scene and int(ot // cfg.frame_interval) == slot):
                old.unlink(missing_ok=True)
        dest = raw / f"t{round(t * 1000):09d}.jpg"
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(buf.getvalue())
        tmp.replace(dest)
        return {"ok": True, "t": t}

    captions_lock = threading.Lock()

    @app.post("/sessions/{job_id}/captions", dependencies=[Depends(auth)])
    def add_captions(job_id: str, body: CaptionsIn):
        job_dir = job_dir_for(job_id)
        path = job_dir / "captions.json"
        with captions_lock:
            merged = {(round(c["start"] * 10), c["text"]): c for c in (read_json(path) if path.exists() else [])}
            for c in body.segments:
                text = " ".join(c.text.split())
                if text:
                    end = c.end if c.end is not None and c.end >= c.start else c.start
                    merged[(round(c.start * 10), text)] = {"start": c.start, "end": end, "text": text}
            write_json(path, sorted(merged.values(), key=lambda c: c["start"]))
        return {"ok": True, "caption_segments": len(merged)}

    scenes_lock = threading.Lock()

    @app.post("/sessions/{job_id}/scenes", dependencies=[Depends(auth)])
    def add_scenes(job_id: str, body: ScenesIn):
        """The timeline of picture changes while watching (see scenes.py): one span per stretch of
        continuous playing. A span is sent again as it grows; the same id replaces the old copy."""
        job_dir = job_dir_for(job_id)
        path = job_dir / "scenes.json"
        with scenes_lock:
            spans = {s["id"]: s for s in (read_json(path) if path.exists() else [])}
            for sp in body.spans:
                if sp.end < sp.start:
                    raise HTTPException(422, "A span can't end before it starts")
                if sp.id in spans and spans[sp.id]["end"] > sp.end:
                    continue  # an older copy of a span that has grown since (sends can overlap)
                spans[sp.id] = {"id": sp.id, "start": sp.start, "end": sp.end,
                                "changes": sorted(c for c in sp.changes if sp.start <= c <= sp.end)}
            if len(spans) > MAX_SPANS:
                raise HTTPException(413, "Too many spans")
            write_json(path, sorted(spans.values(), key=lambda s: s["start"]))
        return {"ok": True, "spans": len(spans)}

    @app.post("/sessions/{job_id}/audio", dependencies=[Depends(auth)])
    async def add_audio(job_id: str, t: float = Form(..., ge=0, le=MAX_SECONDS),
                        rate: float = Form(1.0, ge=0.25, le=4.0), audio: UploadFile = File(...)):
        """Tab audio for lessons with no captions: one piece per stretch of continuous playing.
        `t` is the video time the piece starts at; `rate` the playback speed it was recorded at."""
        job_dir = job_dir_for(job_id)
        data = await audio.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "Audio piece too large")
        if len(data) < 64 or data[:4] != b"\x1a\x45\xdf\xa3":  # WebM/Matroska header
            raise HTTPException(400, "Not WebM audio")
        d = job_dir / "audio"
        d.mkdir(exist_ok=True)
        name = f"a{round(t * 1000):09d}"
        tmp = d / f"{name}.tmp"
        tmp.write_bytes(data)
        tmp.replace(d / f"{name}.webm")  # rewatching from the same point replaces the piece
        write_json(d / f"{name}.json", {"t": t, "rate": rate})
        (d / f"{name}.wav").unlink(missing_ok=True)  # decoded copy is out of date
        return {"ok": True, "t": t}

    @app.post("/sessions/{job_id}/finish", dependencies=[Depends(auth)], status_code=202)
    def finish(job_id: str, redo: bool = False):
        """Get the lesson ready (free) and work out what its notes would cost. They're made after `approve`.
        Copies the current note defaults onto the lesson. `redo` rewrites all of its notes."""
        job_dir = job_dir_for(job_id)
        runner.prepare(job_dir, redo=redo)
        return status(job_dir)

    @app.post("/sessions/{job_id}/approve", dependencies=[Depends(auth)], status_code=202)
    def approve(job_id: str, body: ApproveIn):
        """The user's yes to the estimate with this id. If anything changed since, there's a new one to say yes to."""
        job_dir = job_dir_for(job_id)
        runner.approve(job_dir, body.id)
        return status(job_dir)

    @app.post("/sessions/{job_id}/decline", dependencies=[Depends(auth)])
    def decline(job_id: str):
        """Not now. A lesson that already has notes goes back to them; a new one keeps waiting."""
        job_dir = job_dir_for(job_id)
        runner.decline(job_dir)
        return status(job_dir)

    @app.post("/sessions/{job_id}/course", dependencies=[Depends(auth)], status_code=202)
    def refresh_course(job_id: str, body: ApproveIn | None = None):
        """A new course summary for this lesson's course (one AI call), in the background. Without the id of
        its estimate this only works the estimate out (course_estimate); with it, that's the user's yes."""
        job_dir = job_dir_for(job_id)
        if not read_json(job_dir / "source.json").get("course"):
            raise HTTPException(400, "This lesson has no course")
        runner.refresh_course(job_dir, body.id if body else None)
        return status(job_dir)

    app.mount("/notes", StaticFiles(directory=output_dir, html=True), name="notes")
    return app


class _Runner:
    """Makes notes in the background, one lesson at a time per job, at most two lessons at once."""

    def __init__(self, cfg: Config, settings_path: Path):
        self.cfg = cfg
        self.settings_path = settings_path
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.lock = threading.Lock()
        self.running: set[str] = set()
        self.course_estimates: dict[str, dict] = {}  # course slug -> estimate waiting for a yes

    def is_running(self, job_id: str) -> bool:
        with self.lock:
            return job_id in self.running

    def _lesson_cfg(self, job_dir: Path) -> Config:
        """The settings this lesson was finished with, or the server config if it never was."""
        path = job_dir / "settings.json"
        return config_from_snapshot(self.cfg, read_json(path) if path.exists() else None)

    def prepare(self, job_dir: Path, redo: bool = False) -> None:
        with self.lock:
            if job_dir.name in self.running:
                return
            self._begin(job_dir, redo, approved=None)

    def approve(self, job_dir: Path, estimate_id: str) -> None:
        with self.lock:
            st = _status(job_dir)
            if job_dir.name in self.running or st.get("state") != "waiting":
                return  # a second click, or a yes that was already used
            if (st.get("estimate") or {}).get("id") != estimate_id:
                return  # said to an older estimate; the reply shows the current one
            changed = lesson_snapshot(self.cfg, self.settings_path) != read_json(job_dir / "settings.json")
            # Changed note settings: work out a new estimate instead.
            self._begin(job_dir, st.get("redo", False), approved=None if changed else st["estimate"])

    def decline(self, job_dir: Path) -> None:
        with self.lock:
            st = _status(job_dir)
            before = st.get("before") or {}
            if job_dir.name in self.running or st.get("state") != "waiting" or before.get("state") != "done":
                return
            write_json(job_dir / "status.json", before)

    def _begin(self, job_dir: Path, redo: bool, approved: dict | None) -> None:
        """Called with the lock held. approved: the estimate the user said yes to."""
        # Snapshot now, so a change to the defaults while this lesson runs can't alter it,
        # and remaking it later still starts from what the defaults say at that moment.
        snap = lesson_snapshot(self.cfg, self.settings_path)
        st = _status(job_dir)
        before = st.get("before") if st.get("state") in ("preparing", "waiting", "working") else st
        before = {k: (before or {}).get(k) for k in ("state", "error", "notes_path")}
        self.running.add(job_dir.name)
        write_json(job_dir / "settings.json", snap)
        write_json(job_dir / "status.json", {
            "state": "working" if approved else "preparing", "error": None, "notes_path": before["notes_path"],
            "before": before, "redo": redo, "estimate": approved})
        self.pool.submit(self._work, job_dir, config_from_snapshot(self.cfg, snap), redo, approved, before)

    def _work(self, job_dir: Path, cfg: Config, redo: bool, approved: dict | None, before: dict) -> None:
        from .approval import Approval, NotApproved
        from .ask import as_dict
        from .course import due_after
        from .models import NotesError
        from .pipeline import run_captured

        # The yes covers a course summary only if one was part of what was shown.
        course_ok = bool(approved and approved["course"])

        def confirm(plan) -> bool:
            if plan.id == approved["id"]:
                return True
            raise NotApproved(plan, asked=False)  # more was captured since: show the new estimate

        try:
            course = read_json(job_dir / "source.json").get("course")
            course_usd = due_after(job_dir, course, cfg) if approved is None or course_ok else None
            path = run_captured(job_dir, cfg, redo_notes=redo, confirm=confirm if approved else None,
                                course_usd=course_usd)
            result = {"state": "done", "error": None, "notes_path": str(path)}
            write_json(job_dir / "status.json", result)  # the course book reads it
            approval = Approval()
            if course_ok:
                approval.allow({"course": 1})
            self._update_course(job_dir, cfg, approval)
        except NotApproved as e:
            result = {"state": "waiting", "error": None, "notes_path": before["notes_path"], "before": before,
                      "redo": redo, "estimate": as_dict(e.plan)}
        except (NotesError, RuntimeError, FileNotFoundError) as e:
            result = {"state": "error", "error": str(e), "notes_path": None}
        except Exception as e:  # keep the server alive; show the problem in the extension
            traceback.print_exc()
            result = {"state": "error", "error": f"{type(e).__name__}: {e}", "notes_path": None}
        write_json(job_dir / "status.json", result)
        log(f"{job_dir.name}: {result['state']}" + (f" ({result['error']})" if result["error"] else ""))
        with self.lock:
            self.running.discard(job_dir.name)

    def _update_course(self, job_dir: Path, cfg: Config, approval) -> None:
        """With two or more finished lessons in this lesson's course, refresh the course book."""
        from .approval import NotApproved
        from .course import build_course, find_lessons, match_course

        course = read_json(job_dir / "source.json").get("course")
        if not course:
            return
        try:
            courses = find_lessons(cfg)
            name = match_course(courses, course)
            if name and len(courses[name]) >= 2:
                # No new course summary unless the course has grown a lot since the last one and it was
                # part of this lesson's yes; "Refresh course summary" in the popup asks for one.
                build_course(name, courses[name], cfg, refresh=None, approval=approval)
        except NotApproved:
            log("The course book needs a summary first: “Refresh course summary” in the extension, or `notesos course`")
        except Exception as e:  # the lesson's notes are done either way
            log(f"Course book not updated: {type(e).__name__}: {e}")

    def course_lessons(self, job_dir: Path) -> int:
        """Finished lessons in this lesson's course: two or more can make a course book."""
        from .course import find_lessons
        from .util import slugify

        course = read_json(job_dir / "source.json").get("course")
        found = find_lessons(self.cfg) if course else {}
        return next((len(ls) for name, ls in found.items() if slugify(name) == slugify(course)), 0)

    def refresh_course(self, job_dir: Path, estimate_id: str | None = None) -> None:
        """Without a yes (the id of the estimate shown), work out the estimate. A summary that is up to
        date costs nothing, so then the book is simply rebuilt."""
        from .approval import Approval
        from .ask import as_dict
        from .course import build_course, find_lessons, match_course, overview_plan
        from .util import slugify

        course = read_json(job_dir / "source.json")["course"]
        slug = slugify(course)
        key = "course:" + slug
        cfg = self._lesson_cfg(job_dir)
        courses = find_lessons(cfg)
        name = match_course(courses, course)
        if not name:
            return
        plan = overview_plan(name, courses[name], cfg)
        with self.lock:
            if key in self.running:
                return
            if plan is not None and plan.id != estimate_id:
                self.course_estimates[slug] = as_dict(plan)
                return
            self.course_estimates.pop(slug, None)
            self.running.add(key)
        approval = Approval()
        if plan is not None:
            approval.allow(plan.calls)

        def work():
            try:
                build_course(name, courses[name], cfg, refresh=True, approval=approval)
            except Exception as e:
                log(f"Course summary not refreshed: {type(e).__name__}: {e}")
            finally:
                with self.lock:
                    self.running.discard(key)

        self.pool.submit(work)


def _status(job_dir: Path) -> dict:
    path = job_dir / "status.json"
    return read_json(path) if path.exists() else {}


def serve(cfg: Config, port: int | None = None, host: str | None = None) -> None:
    import uvicorn

    if port:
        cfg.capture_port = port
    if host:
        cfg.capture_host = host
    if cfg.batch:
        print("Note: batch mode is off for lessons from the extension (you'd wait up to hours for notes).")
        cfg.batch = False
    token = load_token()
    app = create_app(cfg, token)
    print(f"Notes OS capture server on http://127.0.0.1:{cfg.capture_port}")
    if cfg.capture_host not in ("127.0.0.1", "localhost", "::1"):
        names = ", ".join(cfg.allowed_hosts) or "none: only 127.0.0.1 and localhost"
        print(f"Listening on {cfg.capture_host}; other names it answers to (allowed_hosts): {names}")
    print(f"Token for the extension's options page (also in {TOKEN_FILE}):\n  {token}\n", flush=True)
    uvicorn.run(app, host=cfg.capture_host, port=cfg.capture_port, log_level="warning")
