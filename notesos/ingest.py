"""Get the video file, its metadata, and any captions/chapters."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import Config
from .util import log, probe_duration, read_json, write_json

YOUTUBE_RE = re.compile(r"(youtube\.com|youtu\.be)/", re.I)


CAPTURE_PREFIX = "cap-"


@dataclass
class Source:
    job_id: str
    title: str
    video_path: str | None  # None for captured lessons (no video file)
    duration: float
    url: str | None = None  # YouTube URL (timestamp links) or the captured lesson's page
    channel: str | None = None
    captions_path: str | None = None
    chapters: list[dict] = field(default_factory=list)  # [{title, start_time, end_time}]
    kind: str = "video"  # video (downloaded or local file) | capture (screenshots + captions sent while watching)
    site: str | None = None  # capture only, e.g. "Coursera"
    course: str | None = None  # capture only; notes go to notes/<course>/<lesson>/


def is_url(source: str) -> bool:
    return source.startswith(("http://", "https://"))


def job_id_for(source: str) -> str:
    if is_url(source):
        m = re.search(r"(?:v=|youtu\.be/|shorts/|live/)([\w-]{11})", source)
        if m:
            return f"yt-{m.group(1)}"
        return "url-" + hashlib.sha1(source.encode()).hexdigest()[:12]
    p = Path(source).expanduser().resolve()
    st = p.stat()
    key = f"{p}|{st.st_size}|{int(st.st_mtime)}"
    return "file-" + hashlib.sha1(key.encode()).hexdigest()[:12]


def capture_job_id(page_url: str) -> str:
    """One job per lesson page, so reopening a lesson resumes the same capture."""
    return CAPTURE_PREFIX + hashlib.sha1(page_url.encode()).hexdigest()[:12]


def load_capture(job_dir: Path) -> Source:
    """A captured lesson. Layout of jobs/cap-<id>/ (written while you watch):

    source.json     Source fields with kind "capture" and video_path null
    captions.json   [{"start", "end", "text"}] in video seconds
    frames_raw/     t<milliseconds>.jpg screenshots of the video, named by video time
    """
    cache = job_dir / "source.json"
    if not cache.exists():
        raise FileNotFoundError(f"No captured lesson at {job_dir} (source.json is missing)")
    src = Source(**read_json(cache))
    if src.kind != "capture":
        raise RuntimeError(f"{job_dir.name} is not a captured lesson")
    return src


def ingest(source: str, cfg: Config, job_dir: Path) -> Source:
    cache = job_dir / "source.json"
    if cache.exists():
        return Source(**read_json(cache))

    job_dir.mkdir(parents=True, exist_ok=True)
    if is_url(source):
        src = _download(source, cfg, job_dir)
    else:
        src = _local(source, job_dir)
    write_json(cache, asdict(src))
    return src


def _local(path_str: str, job_dir: Path) -> Source:
    path = Path(path_str).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    log(f"Using local file {path.name}")
    return Source(
        job_id=job_dir.name,
        title=path.stem.replace("_", " "),
        video_path=str(path),
        duration=probe_duration(path),
    )


def _download(url: str, cfg: Config, job_dir: Path) -> Source:
    import yt_dlp

    log("Downloading video and captions")
    h = cfg.max_height
    opts = {
        "format": f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(job_dir / "video.%(ext)s"),
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": cfg.caption_langs,
        "subtitlesformat": "json3",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": False,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)

    video = next((p for p in job_dir.glob("video.*") if p.suffix in (".mp4", ".mkv", ".webm")), None)
    if video is None:
        raise RuntimeError("Download finished but no video file was found")

    captions = _pick_captions(job_dir, info, cfg.caption_langs)
    if captions:
        log(f"Found captions: {captions.name}")
    else:
        log("No captions on this video; will transcribe the audio")

    vid = info.get("id")
    return Source(
        job_id=job_dir.name,
        title=info.get("title") or "Untitled video",
        video_path=str(video),
        duration=float(info.get("duration") or probe_duration(video)),
        url=f"https://www.youtube.com/watch?v={vid}" if vid and YOUTUBE_RE.search(url) else url,
        channel=info.get("channel") or info.get("uploader"),
        captions_path=str(captions) if captions else None,
        chapters=[
            {"title": c.get("title", ""), "start_time": c["start_time"], "end_time": c["end_time"]}
            for c in (info.get("chapters") or [])
        ],
    )


def _pick_captions(job_dir: Path, info: dict, langs: list[str]) -> Path | None:
    """Prefer human-made subtitles over auto-generated ones, in the configured language order."""
    files = {p.name.split(".")[-2]: p for p in job_dir.glob("video.*.json3")}
    if not files:
        return None
    manual = set((info.get("subtitles") or {}).keys())
    for pool in (manual, set(files)):
        for lang in langs:
            if lang in files and lang in pool:
                return files[lang]
    return next(iter(files.values()))
