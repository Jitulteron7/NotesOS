"""Settings, loaded from config.yaml and overridden by CLI flags.

Which config.yaml (see Config.locate):
  - `-c <file>`: that file.
  - a project folder: $NOTESOS_DIR, or the current folder if it has a config.yaml. Its jobs/ and
    notes/ are inside it (how a clone of this repo and the Docker image work).
  - otherwise the home folder, ~/.notesos/config.yaml (it needn't exist): the cache goes in
    ~/.notesos/jobs/, and notes go next to a video file, in the current folder for a link, or in
    ~/Documents/NotesOS/ for lessons captured in the browser.

Lessons captured in the browser also take note-making overrides from
~/.notesos/note-settings.json (the extension's options page). Those never change
config.yaml, and the CLI does not read them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from types import UnionType
from typing import Literal, Union, get_args, get_origin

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
    output_dir: Path | None = Path("notes")  # None: next to the video (see notes_root)

    # Ingest
    max_height: int = 720  # download resolution; 720p is enough to read slides
    caption_langs: list[str] = ["en", "en-orig", "en-US", "en-GB"]
    # Reuse this browser's YouTube sign-in (age-restricted or members-only videos, "not a bot" checks):
    # chrome, safari, firefox, edge, brave, chromium, opera or vivaldi. Read on this machine, never stored.
    youtube_login: Literal["chrome", "safari", "firefox", "edge", "brave", "chromium", "opera", "vivaldi"] | None = None

    # Transcription (used when no captions exist)
    whisper_model: str = "small"  # tiny | base | small | medium | large-v3
    language: str | None = None  # None = auto-detect

    # Frames
    frame_interval: float = 4.0  # seconds between sampled frames (where capture on change can't work)
    capture_on_change: bool = True  # screenshot when the picture changes and settles (see scenes.py)
    change_threshold: float = 0.10  # share of the picture that must move at once to count as a change
    backup_interval: float = 12.0  # with capture on change: a screenshot at least this often, in video seconds
    skip_intro_outro: bool = False  # leave out title/logo/end cards at the very start and end (notesos/skip.py)
    skip_course_repeats: bool = False  # leave out slides already in another lesson of the course (notesos/skip.py)
    smart_ranking: bool = True  # also rank screenshots by readable text and "as you can see" cues (notesos/rank.py)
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

    # Capture server (notesos serve) for lessons watched in the browser
    capture_port: int = 8765
    capture_host: str = "127.0.0.1"  # 0.0.0.0 inside a container or on a server (the token is still required)
    allowed_hosts: list[str] = []  # extra Host names to answer to, e.g. notes.example.com

    # The model that writes the notes (see models.py). `provider` says how Claude is reached; another company's
    # model is written company:model, e.g. openai:..., and doesn't use it.
    provider: Literal["anthropic", "vertex"] = "anthropic"
    vertex_project: str | None = None
    vertex_region: str = "global"
    vertex_credentials: str | None = None  # path to a GCP service-account JSON; None = gcloud default login
    model: str = "claude-sonnet-5-5"
    api_base: str | None = None  # address of a service that copies OpenAI's API, used with openai:<model>
    effort: Effort = "medium"
    max_workers: int = 4  # sections processed in parallel
    style: Style = "study"
    notes_language: str | None = None  # None = same language as the video

    # Cost
    batch: bool = False  # half price via Anthropic's Batches API (needs ANTHROPIC_API_KEY); not for notesos serve
    batch_poll_seconds: float = 30.0
    cost_warn_usd: float = 5.0  # above this estimate the yes has to be typed (or clicked twice); 0 = no limit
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

    @property
    def company(self) -> str:
        """Who serves the model: "anthropic" or "vertex" for Claude, else what's before the colon."""
        return self.model.partition(":")[0] if ":" in self.model else self.provider

    @property
    def is_claude(self) -> bool:
        """Claude from Anthropic or Vertex AI (Claude on Amazon counts as Amazon)."""
        return ":" not in self.model

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        cfg = cls()
        if path and path.exists():
            cfg.update(_read_yaml(path))
        return cfg

    @classmethod
    def locate(cls, path: Path | None = None, cwd: Path | None = None) -> "Config":
        """The settings to use when no file is named, or `path` if one is (see the module docstring)."""
        cwd = cwd or Path.cwd()
        if path is not None:
            path = path.expanduser()
            if not path.exists():
                raise ValueError(f"settings file not found: {path}")
            cfg = cls.load(path)
            cfg._anchor(cwd)
            return cfg
        project = project_dir(cwd)
        if project:
            cfg = cls.load(project / "config.yaml")
            cfg._anchor(project)
            return cfg
        home = home_dir()
        data = _read_yaml(home / "config.yaml")
        cfg = cls()
        cfg.update(data)
        if "jobs_dir" not in data:
            cfg.jobs_dir = home / "jobs"
        if "output_dir" not in data:
            cfg.output_dir = None
        cfg._anchor(home)
        return cfg

    def _anchor(self, base: Path) -> None:
        """Relative folders in a settings file are relative to its folder (or the current one)."""
        for key in ("jobs_dir", "output_dir"):
            value = getattr(self, key)
            if value is not None:
                value = value.expanduser()
                setattr(self, key, value if value.is_absolute() else base / value)

    def notes_root(self, source: str | None = None) -> Path:
        """The folder notes go in: output_dir if set; otherwise next to a local video file, the
        current folder for a link, and the library folder for captured lessons (source None)."""
        if self.output_dir is not None:
            return self.output_dir
        if source is None:
            return library_dir()
        path = Path(source).expanduser()
        return path.resolve().parent if path.is_file() else Path.cwd()

    def update(self, data: dict) -> None:
        """Apply the settings in `data` that aren't None, all or none of them."""
        data = _split_model({k: v for k, v in data.items() if v is not None})
        try:
            merged = self.model_validate({**self.model_dump(), **data})
        except ValidationError as e:
            raise ValueError("; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())) from None
        for key in data:
            setattr(self, key, getattr(merged, key))


def _split_model(data: dict) -> dict:
    """anthropic:claude-x and vertex:claude-x are `provider` + `model`; gemini: is google:, and Gemini on
    Vertex AI is google-cloud:."""
    company, colon, name = str(data.get("model", "")).strip().partition(":")
    if not colon:
        return data
    if company in ("anthropic", "vertex", "google-cloud") and name.startswith("claude"):
        return {**data, "model": name, "provider": "anthropic" if company == "anthropic" else "vertex"}
    company = {"gemini": "google", "vertex": "google-cloud"}.get(company, company)
    return {**data, "model": f"{company}:{name}"}


def project_dir(cwd: Path | None = None) -> Path | None:
    """$NOTESOS_DIR, or the current folder if it has a config.yaml; None means home mode."""
    cwd = cwd or Path.cwd()
    project = os.environ.get("NOTESOS_DIR")
    return Path(project).expanduser() if project else (cwd if (cwd / "config.yaml").exists() else None)


def settings_file(path: Path | None = None, cwd: Path | None = None) -> Path:
    """The config.yaml Config.locate reads (it needn't exist)."""
    if path is not None:
        return path.expanduser()
    project = project_dir(cwd)
    return (project or home_dir()) / "config.yaml"


def home_dir() -> Path:
    return Path.home() / ".notesos"


def library_dir() -> Path:
    """Notes for lessons captured in the browser, and course books, when output_dir isn't set."""
    return Path.home() / "Documents" / "NotesOS"


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} should hold settings like `model: claude-opus-5-5`")
    return data


# ---------- Note settings the extension's options page can change ----------

NOTE_SETTINGS_PATH = Path.home() / ".notesos" / "note-settings.json"

# Settings that change the cached screenshots or transcript. A change rebuilds those files;
# Claude's notes stay cached per section (see pipeline.run_captured).
CAPTURE_INPUT_SETTINGS = (
    "screenshots", "crop", "skip_intro_outro", "skip_course_repeats",
    "max_frames_per_section", "min_on_screen", "whisper_model",
)


@dataclass(frozen=True)
class Setting:
    """One row of the extension's note settings. `choices` overrides what the type already lists
    (whisper_model is a plain string). `suggest` offers known model ids but still allows any text.
    `empty` is how a blank value is described ("same as the video")."""

    key: str
    label: str
    group: Literal["main", "advanced"]
    hint: str = ""
    step: float | None = None
    choices: tuple[str, ...] | None = None
    suggest: bool = False
    empty: str = ""


NOTE_SETTINGS = (
    Setting("style", "Note style", "main"),
    Setting("screenshots", "Screenshots", "main"),
    Setting("format", "Output format", "main", "notes.md and flashcards.tsv are always written"),
    Setting("chapters", "Chapters", "main"),
    Setting("section_minutes", "Section length (minutes)", "main", "Smaller sections mean more detail", step=1),
    Setting("notes_language", "Notes language", "main", empty="same as the video"),
    Setting("whisper_model", "Whisper model", "main", "Only used when a lesson has no captions",
            choices=("tiny", "base", "small", "medium", "large-v3")),
    Setting("model", "Claude model", "main", suggest=True),
    Setting("effort", "Effort", "main", "Higher costs more"),
)

ADVANCED_SETTINGS = (
    Setting("max_frames_per_section", "Max screenshots per section", "advanced", step=1),
    Setting("crop", "Crop", "advanced"),
    Setting("min_on_screen", "Minimum time on screen (seconds)", "advanced", step=1),
    Setting("min_frame_score", "Minimum screenshot score", "advanced", step=0.1, empty="none"),
    Setting("cost_warn_usd", "Cost warning ($)", "advanced", "Above this it asks twice. 0 = no limit", step=1),
    Setting("smart_ranking", "Smart ranking", "advanced"),
    Setting("use_chapters", "Use YouTube chapters", "advanced"),
    Setting("skip_intro_outro", "Skip intro and outro cards", "advanced"),
    Setting("skip_course_repeats", "Skip slides repeated across the course", "advanced"),
)

ALL_NOTE_SETTINGS = NOTE_SETTINGS + ADVANCED_SETTINGS


def allowed_setting_keys() -> set[str]:
    return {s.key for s in ALL_NOTE_SETTINGS}


def with_overrides(cfg: "Config", overrides: dict) -> "Config":
    """A copy of `cfg` with `overrides` applied. Raises ValueError when a value is not allowed.
    None is kept (it clears an optional setting); `Config.update` drops None, so this sets fields directly
    after validating the merged result."""
    data = {k: v for k, v in overrides.items() if k in allowed_setting_keys()}
    copied = cfg.model_copy(deep=True)
    if not data:
        return copied
    try:
        merged = copied.model_validate({**copied.model_dump(), **data})
    except ValidationError as e:
        raise ValueError("; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())) from None
    for key in data:
        setattr(copied, key, getattr(merged, key))
    return copied


def read_note_overrides(path: Path | None = None) -> dict:
    """The saved overrides, or {} when the file is absent. Raises ValueError when it isn't an object."""
    path = path or NOTE_SETTINGS_PATH
    if not path.exists():
        return {}
    from .util import read_json

    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("Note settings file is not an object")
    return data


def save_note_overrides(cfg: "Config", incoming: dict, path: Path | None = None) -> dict:
    """Merge `incoming` into the saved overrides and write them.

    A value equal to `cfg` (config.yaml, or the built-in default) is dropped, so the file holds
    only what the user changed. Unknown keys and bad values raise ValueError. Returns the saved overrides.
    """
    unknown = sorted(set(incoming) - allowed_setting_keys())
    if unknown:
        raise ValueError("Unknown setting: " + ", ".join(unknown))
    path = path or NOTE_SETTINGS_PATH
    trial = {k: v for k, v in read_note_overrides(path).items() if k in allowed_setting_keys()}
    for key, value in incoming.items():
        if value == "" and _is_optional(Config.model_fields[key].annotation):
            value = None
        trial[key] = value
    merged = with_overrides(cfg, trial)
    saved = {}
    for key in allowed_setting_keys():
        if key not in trial:
            continue
        value = getattr(merged, key)
        if value != getattr(cfg, key):
            saved[key] = value
    from .util import write_json

    if saved:
        write_json(path, saved)
    elif path.exists():
        path.unlink()
    return saved


def lesson_snapshot(cfg: "Config", path: Path | None = None) -> dict:
    """Every note setting as it will be used for the next lesson, overrides included."""
    merged = with_overrides(cfg, {k: v for k, v in read_note_overrides(path).items() if k in allowed_setting_keys()})
    return {s.key: getattr(merged, s.key) for s in ALL_NOTE_SETTINGS}


def config_from_snapshot(cfg: "Config", snapshot: dict | None) -> "Config":
    """The config a lesson was finished with. Without a snapshot, a copy of `cfg`."""
    if not snapshot:
        return cfg.model_copy(deep=True)
    return with_overrides(cfg, snapshot)


def note_summary(values: dict) -> str:
    """One line for the popup: "Cheatsheet · book + page · English · high effort"."""
    style = {"study": "Study", "summary": "Summary", "cheatsheet": "Cheatsheet"}.get(values.get("style"), "")
    formats = values.get("format") or []
    parts = [style, " + ".join(formats) if isinstance(formats, list) else ""]
    if values.get("notes_language"):
        parts.append(str(values["notes_language"]))
    if values.get("effort"):
        parts.append(f"{values['effort']} effort")
    return " · ".join(p for p in parts if p)


def describe_settings(cfg: "Config", path: Path | None = None) -> dict:
    """What GET /settings returns: each setting, its choices, the server default and the effective value."""
    raw = {k: v for k, v in read_note_overrides(path).items() if k in allowed_setting_keys()}
    merged = with_overrides(cfg, raw)
    from . import usage

    settings = [_describe(s, cfg, merged, raw, list(usage.PRICES)) for s in ALL_NOTE_SETTINGS]
    return {"summary": note_summary(lesson_snapshot(cfg, path)), "settings": settings}


def _describe(spec: Setting, base: "Config", merged: "Config", raw: dict, models: list[str]) -> dict:
    control, choices, optional = _control(Config.model_fields[spec.key].annotation, spec)
    default, value = getattr(base, spec.key), getattr(merged, spec.key)
    return {
        "key": spec.key,
        "label": spec.label,
        "group": spec.group,
        "hint": spec.hint,
        "empty": spec.empty,
        "control": control,
        "choices": choices,
        "suggestions": models if spec.suggest else None,
        "step": spec.step,
        "nullable": optional,
        "default": default,
        "value": value,
        "overridden": spec.key in raw and value != default,
    }


def _is_optional(annotation) -> bool:
    origin = get_origin(annotation)
    if origin is Union or origin is UnionType:
        return type(None) in get_args(annotation)
    return False


def _control(annotation, spec: Setting) -> tuple[str, list[str] | None, bool]:
    """(control, choices, nullable) for one field. `spec.choices` wins over the type."""
    optional = _is_optional(annotation)
    bare = annotation
    if optional:
        bare = next(a for a in get_args(annotation) if a is not type(None))
    if spec.choices:
        return "select", list(spec.choices), optional
    origin = get_origin(bare)
    if origin is Literal:
        return "select", list(get_args(bare)), optional
    if origin is list:
        inner = get_args(bare)[0]
        if get_origin(inner) is Literal:
            return "checks", list(get_args(inner)), optional
    if bare is bool:
        return "checkbox", None, False
    if bare in (int, float):
        return "number", None, optional
    return "text", None, optional
