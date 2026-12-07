"""Settings, loaded from config.yaml and overridden by CLI flags."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

Format = Literal["book", "page", "markdown", "chapters-md"]
Style = Literal["study", "summary", "cheatsheet"]
Screenshots = Literal["off", "slides", "important"]
Chapters = Literal["time", "topic"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # Where things go
    jobs_dir: Path = Path("jobs")
    output_dir: Path = Path("notes")

    # Ingest
    max_height: int = 720  # download resolution; 720p is enough to read slides
    caption_langs: list[str] = ["en", "en-orig", "en-US", "en-GB"]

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
    screenshots: Screenshots = "important"
    crop: Literal["off", "bars", "slide"] = "slide"  # bars: black borders | slide: also a slide on a background

    # Sections
    section_minutes: float = 8.0
    use_chapters: bool = True

    # Output layout. notes.md and flashcards.tsv are always written.
    #   book        - notes.html reader: one chapter at a time, contents sidebar, prev/next
    #   page        - everything on one scrolling HTML page
    #   markdown    - no HTML (just notes.md)
    #   chapters-md - one Markdown file per chapter in chapters/
    format: list[Format] = ["book"]
    chapters: Chapters = "time"  # topic: Claude groups sections by subject

    # Capture server (vnotes serve) for lessons watched in the browser
    capture_port: int = 8765
    capture_host: str = "127.0.0.1"  # 0.0.0.0 inside a container or on a server (the token is still required)
    allowed_hosts: list[str] = []  # extra Host names to answer to, e.g. notes.example.com

    # Claude
    provider: Literal["anthropic", "vertex"] = "anthropic"
    vertex_project: str | None = None
    vertex_region: str = "global"
    vertex_credentials: str | None = None  # path to a GCP service-account JSON; None = gcloud default login
    model: str = "claude-sonnet-5-5"
    effort: Effort = "medium"
    max_workers: int = 4  # sections processed in parallel
    style: Style = "study"
    notes_language: str | None = None  # None = same language as the video

    # Cost
    batch: bool = False  # half price via Anthropic's Batches API (needs ANTHROPIC_API_KEY); not for vnotes serve
    batch_poll_seconds: float = 30.0
    cost_warn_usd: float = 5.0  # ask (CLI) or warn (server) before a job estimated above this; 0 = never
    prices: dict = {}  # extra/override $ per million tokens: {model: [input, output]}

    @field_validator("format", mode="before")
    @classmethod
    def _split_formats(cls, value):
        if isinstance(value, str):
            value = value.split(",")
        return [v.strip() for v in value if v.strip()]

    @field_validator("crop", mode="before")
    @classmethod
    def _crop_off(cls, value):
        return "off" if value is False else value  # YAML reads a bare `off` as false

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        cfg = cls()
        if path and path.exists():
            cfg.update(yaml.safe_load(path.read_text()) or {})
        return cfg

    def update(self, data: dict) -> None:
        """Apply the settings in `data` that aren't None, all or none of them."""
        data = {k: v for k, v in data.items() if v is not None}
        try:
            merged = self.model_validate({**self.model_dump(), **data})
        except ValidationError as e:
            raise ValueError("; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())) from None
        for key in data:
            setattr(self, key, getattr(merged, key))
