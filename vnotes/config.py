"""Settings, loaded from config.yaml and overridden by CLI flags."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path

import yaml


@dataclass
class Config:
    # Where things go
    jobs_dir: Path = Path("jobs")
    output_dir: Path = Path("notes")

    # Ingest
    max_height: int = 720  # download resolution; 720p is enough to read slides
    caption_langs: list[str] = field(default_factory=lambda: ["en", "en-orig", "en-US", "en-GB"])

    # Transcription (used when no captions exist)
    whisper_model: str = "small"  # tiny | base | small | medium | large-v3
    language: str | None = None  # None = auto-detect

    # Frames
    frame_interval: float = 4.0  # seconds between sampled frames (where capture on change can't work)
    capture_on_change: bool = True  # screenshot when the picture changes and settles (see scenes.py)
    change_threshold: float = 0.10  # share of the picture that must move at once to count as a change
    backup_interval: float = 12.0  # with capture on change: a screenshot at least this often, in video seconds
    skip_intro_outro: bool = False  # leave out title/logo/end cards at the very start and end (vnotes/skip.py)
    skip_course_repeats: bool = False  # leave out slides already in another lesson of the course (vnotes/skip.py)
    smart_ranking: bool = True  # also rank screenshots by readable text and "as you can see" cues (vnotes/rank.py)
    min_frame_score: float | None = None  # send only candidates scoring this much (always the best 2 per section)
    min_on_screen: float = 6.0  # a visual must stay this long to be a candidate
    dedupe_threshold: int = 6  # perceptual-hash distance; lower = stricter "same image"
    max_frames_per_section: int = 8  # candidates sent to Claude per section
    image_width: int = 1024  # width screenshots are sent to Claude at...
    dense_image_width: int = 1920  # ...and for ones with small text, up to this (their own size if smaller)
    dense_threshold: float = 0.6  # "small text": % of pixels that lose a clear step when shrunk to image_width
    screenshots: str = "important"  # off | slides | important
    crop: str = "slide"  # off | bars (black borders) | slide (also a slide shown on a background; see crop.py)

    # Sections
    section_minutes: float = 8.0
    use_chapters: bool = True

    # Output layout. notes.md and flashcards.tsv are always written.
    #   book        - notes.html reader: one chapter at a time, contents sidebar, prev/next
    #   page        - everything on one scrolling HTML page
    #   markdown    - no HTML (just notes.md)
    #   chapters-md - one Markdown file per chapter in chapters/
    format: list[str] = field(default_factory=lambda: ["book"])
    chapters: str = "time"  # time (one chapter per section) | topic (Claude groups sections by subject)

    # Capture server (vnotes serve) for lessons watched in the browser
    capture_port: int = 8765
    capture_host: str = "127.0.0.1"  # 0.0.0.0 inside a container or on a server (the token is still required)
    allowed_hosts: list[str] = field(default_factory=list)  # extra Host names to answer to, e.g. notes.example.com

    # Claude
    provider: str = "anthropic"  # anthropic | vertex
    vertex_project: str | None = None
    vertex_region: str = "global"
    vertex_credentials: str | None = None  # path to a GCP service-account JSON; None = gcloud default login
    model: str = "claude-sonnet-5-5"
    effort: str = "medium"  # low | medium | high | xhigh | max
    max_workers: int = 4  # sections processed in parallel
    style: str = "study"  # study | summary | cheatsheet
    notes_language: str | None = None  # None = same language as the video

    # Cost
    batch: bool = False  # half price via Anthropic's Batches API (needs ANTHROPIC_API_KEY); not for vnotes serve
    batch_poll_seconds: float = 30.0
    cost_warn_usd: float = 5.0  # ask (CLI) or warn (server) before a job estimated above this; 0 = never
    prices: dict = field(default_factory=dict)  # extra/override $ per million tokens: {model: [input, output]}

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        cfg = cls()
        if path and path.exists():
            data = yaml.safe_load(path.read_text()) or {}
            cfg.update(data)
        return cfg

    def update(self, data: dict) -> None:
        names = {f.name for f in fields(self)}
        for key, value in data.items():
            if value is None:
                continue
            if key not in names:
                raise ValueError(f"Unknown setting: {key}")
            if key in ("jobs_dir", "output_dir"):
                value = Path(value)
            if key == "format":
                value = [v.strip() for v in (value.split(",") if isinstance(value, str) else value) if v.strip()]
                bad = set(value) - FORMATS
                if bad:
                    raise ValueError(f"Unknown format(s): {', '.join(sorted(bad))}. Use: {', '.join(sorted(FORMATS))}")
            if key == "crop" and value is False:
                value = "off"  # YAML reads a bare `off` as false
            if key == "crop" and value not in ("off", "bars", "slide"):
                raise ValueError("crop must be 'off', 'bars' or 'slide'")
            if key == "chapters" and value not in ("time", "topic"):
                raise ValueError("chapters must be 'time' or 'topic'")
            setattr(self, key, value)


FORMATS = {"book", "page", "markdown", "chapters-md"}
