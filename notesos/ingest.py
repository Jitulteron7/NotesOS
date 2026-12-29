"""Get the video file, its metadata, and any captions/chapters."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import Config
from .progress import task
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


def ingest(source: str, cfg: Config, job_dir: Path, on_details=None) -> Source:
    """on_details(duration in seconds) is called once the length is known, before a download."""
    cache = job_dir / "source.json"
    if cache.exists():
        return Source(**read_json(cache))

    job_dir.mkdir(parents=True, exist_ok=True)
    if is_url(source):
        src = _download(source, cfg, job_dir, on_details)
    else:
        src = _local(source, job_dir)
        if on_details:
            on_details(src.duration)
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


def _download(url: str, cfg: Config, job_dir: Path, on_details=None) -> Source:
    import yt_dlp

    h = cfg.max_height
    opts = {
        "format": f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/b[height<={h}][ext=mp4]/bv*[height<={h}]+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(job_dir / "video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }
    with task("Getting the video details", unit="B") as t:
        def hook(d: dict) -> None:
            if d.get("status") != "downloading" or (d.get("info_dict") or {}).get("ext") == "json3":
                return
            kind = "audio" if (d.get("info_dict") or {}).get("vcodec") == "none" else "video"
            t.update(d.get("downloaded_bytes") or 0, total=d.get("total_bytes") or d.get("total_bytes_estimate"),
                     label=f"Downloading {kind}")

        opts["progress_hooks"] = [hook]
        if cfg.youtube_login:
            opts["cookiesfrombrowser"] = (cfg.youtube_login,)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if on_details and info.get("duration"):
                    on_details(float(info["duration"]))
                captions = _fetch_captions(ydl, info, cfg.caption_langs, job_dir)
                info = ydl.process_ie_result(info, download=True)
        except yt_dlp.utils.DownloadError as e:
            raise RuntimeError(_download_problem(str(e), cfg)) from None
        t.finish(f"Downloaded “{info.get('title') or 'video'}”")

    video = next((p for p in job_dir.glob("video.*") if p.suffix in (".mp4", ".mkv", ".webm")), None)
    if video is None:
        raise RuntimeError("Download finished but no video file was found")

    if captions:
        log(f"Found captions: {captions.name}")
    else:
        log("No usable captions for this video; will transcribe the audio")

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


SIGN_IN = re.compile(r"sign in|\bage\b|age.restricted|members|private video|cookies|not a bot", re.I)


def _download_problem(error: str, cfg: Config) -> str:
    """yt-dlp's error, plus what to do when YouTube wants a signed-in viewer."""
    error = re.sub(r"^ERROR:\s*", "", error.strip())
    if not SIGN_IN.search(error):
        return f"Couldn't download the video: {error}"
    if cfg.youtube_login:
        return (f"YouTube still wants a signed-in viewer ({error}). Check you're signed in to YouTube in "
                f"{cfg.youtube_login.title()}; for members-only or private videos, that account needs access.")
    return (f"YouTube wants a signed-in viewer for this video ({error}). Reuse your browser's YouTube "
            "sign-in: /youtube-login chrome in the notesos prompt, or --youtube-login chrome "
            "(or safari, firefox, edge, brave). No password is typed or stored.")


def _caption_choices(info: dict, langs: list[str]) -> list[tuple[str, dict]]:
    """json3 caption tracks to try, best first: human-made ones, then auto-generated ones, each in
    the configured language order. Among auto-generated tracks "<lang>-orig" goes first: it is the
    speech as spoken, while plain "<lang>" can be a translation of a dub, which YouTube may refuse (429)."""
    choices: dict[str, dict] = {}
    for kind in ("subtitles", "automatic_captions"):
        tracks = info.get(kind) or {}
        for lang in langs:
            names = [n for n in tracks if re.fullmatch(lang, n)]
            if kind == "automatic_captions":
                names = [n for n in tracks if n in {f"{m}-orig" for m in [lang, *names]}] + names
            for name in names:
                json3 = [f for f in tracks[name] if f.get("ext") == "json3"]
                if json3 and name not in choices:
                    choices[name] = json3[-1]
    return list(choices.items())


def _fetch_captions(ydl, info: dict, langs: list[str], job_dir: Path) -> Path | None:
    """Download the best caption track YouTube will give us. A refused one is skipped, not fatal."""
    from yt_dlp.networking.exceptions import network_exceptions
    from yt_dlp.utils import YoutubeDLError

    for name, track in _caption_choices(info, langs):
        path = job_dir / f"video.{name}.json3"
        if path.exists():
            return path
        try:
            ydl.dl(str(path), {"http_headers": info.get("http_headers"), **track}, subtitle=True)
        except (YoutubeDLError, OSError, ValueError, *network_exceptions) as e:
            log(f"Couldn't get the “{name}” captions ({e}); trying the next option")
            continue
        if path.exists():
            return path
    return None
