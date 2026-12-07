"""Claude calls: one per section (run in parallel), then one merge call."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import anthropic
from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from .config import Config
from .frames import frames_for
from .ingest import Source
from . import usage
from .util import fmt_ts, log, read_json, write_json


# ---------- Output shapes ----------

class FramePick(BaseModel):
    frame_id: str = Field(description="ID of a provided frame, e.g. f00412")
    caption: str = Field(description="One line saying what the image shows and why it matters")


class SectionNotes(BaseModel):
    title: str = Field(description="Short descriptive heading for this section")
    notes_markdown: str = Field(
        description="The notes in Markdown. Put {{frame:ID}} on its own line where a chosen image belongs."
    )
    key_points: list[str] = Field(description="3-6 one-line takeaways from this section")
    frames: list[FramePick] = Field(description="Frames worth keeping, in the order they appear in the notes")


class Term(BaseModel):
    term: str
    definition: str


class QA(BaseModel):
    question: str
    answer: str


class Overview(BaseModel):
    title: str = Field(description="Title for the notes")
    tldr: str = Field(description="3-5 sentence summary of the whole video")
    key_takeaways: list[str] = Field(description="5-10 most important takeaways across the video")
    glossary: list[Term] = Field(description="Important terms and short definitions; empty if none")
    review_questions: list[QA] = Field(description="5-15 questions that test understanding, with short answers")


class LessonNotes(SectionNotes):
    """A lesson short enough for one section: its notes and its overview in one call."""
    lesson_title: str = Field(description="Title for the whole notes")
    tldr: str = Field(description="3-5 sentence summary of the whole video")
    key_takeaways: list[str] = Field(description="5-10 most important takeaways across the video")
    glossary: list[Term] = Field(description="Important terms and short definitions; empty if none")
    review_questions: list[QA] = Field(description="5-15 questions that test understanding, with short answers")


def _strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic schema -> structured-outputs schema (closed objects, all fields required)."""
    schema = model.model_json_schema()

    def fix(node):
        if isinstance(node, dict):
            if isinstance(node.get("title"), str):  # pydantic's label, not a field named "title"
                del node["title"]
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)

    fix(schema)
    return schema


# ---------- Prompts ----------

STYLE_GUIDE = {
    "study": "Write thorough study notes: explain each idea clearly enough to learn from later without rewatching. "
             "Use headings, bullet lists, short paragraphs, and code blocks or tables where they help.",
    "summary": "Write concise notes: the main ideas and conclusions only, mostly as bullets.",
    "cheatsheet": "Write a dense cheat sheet: commands, formulas, definitions, steps and rules, with minimal prose.",
}

SCREENSHOT_GUIDE = {
    "slides": "Only keep frames that show slides, diagrams, code, or written content.",
    "important": "Keep frames that show slides, diagrams, code, charts, demos, or any visual the notes refer to. "
                 "Skip talking heads, title cards, and decorative shots.",
}

SYSTEM = """You turn sections of a video into study notes for someone who wants to remember the material.

Rules:
- Base everything on the transcript and the frames. Do not add facts that are not in them.
- Write from the content, not about the speaker ("Caching reduces latency", not "The speaker says caching...").
- When a frame shows a slide, code, or diagram, capture its actual content in the notes (lists, code, numbers), \
not just a mention that it was shown.
- Transcripts may contain speech-recognition errors; correct obvious ones using the frames and context.
- Add the timestamp in [m:ss] form after a heading or key point when it helps find the moment in the video.
- Do not include a top-level title in notes_markdown; start with the content. Use ### and below for headings.
"""


LESSON_EXTRA = (
    "This section is the whole video. Besides the section notes, also write the overview that goes at "
    "the top of the notes: lesson_title, tldr, key_takeaways, plus a glossary and review questions that "
    "help the reader remember the material later. Base them on the same transcript and frames. {lang}"
)


def _image_block(path: str, max_width: int = 1024) -> dict:
    with Image.open(path) as img:
        img = img.convert("RGB")
        if img.width > max_width:
            img = img.resize((max_width, round(img.height * max_width / img.width)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
    data = base64.standard_b64encode(buf.getvalue()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def _section_content(src: Source, sec: dict, frames: list[dict], cfg: Config) -> list[dict]:
    end = min(sec["end"], src.duration)
    lang = f"Write the notes in {cfg.notes_language}." if cfg.notes_language else \
        "Write the notes in the same language as the transcript."
    header = (
        f"Video: {src.title}\n"
        f"Section {sec['index'] + 1}, from {fmt_ts(sec['start'])} to {fmt_ts(end)}"
        + (f" (chapter: {sec['chapter']})" if sec.get("chapter") else "")
        + f"\n\n{STYLE_GUIDE.get(cfg.style, STYLE_GUIDE['study'])}\n{lang}\n"
    )
    content: list[dict] = [{"type": "text", "text": header}]

    if frames:
        content.append({"type": "text", "text":
            f"Below are {len(frames)} frames that stayed on screen during this section. "
            f"{SCREENSHOT_GUIDE.get(cfg.screenshots, SCREENSHOT_GUIDE['important'])} "
            "Choose only the ones that add something the text cannot; it is fine to choose none. "
            "Place each chosen frame in notes_markdown with {{frame:ID}} on its own line, next to the text it supports."})
        for f in frames:
            content.append({"type": "text", "text":
                f"Frame {f['id']} — shown at {fmt_ts(f['start'])}, on screen for about {int(f['on_screen'])}s:"})
            # Small text goes at full size (up to dense_image_width), so it stays readable.
            dense = f.get("fine", 0) >= cfg.dense_threshold
            content.append(_image_block(f["path"], cfg.dense_image_width if dense else cfg.image_width))
    else:
        content.append({"type": "text", "text": "No frames are provided for this section; return an empty frames list."})

    lines = "\n".join(f"[{fmt_ts(s['start'])}] {s['text']}" for s in sec["segments"])
    content.append({"type": "text", "text": f"<transcript>\n{lines}\n</transcript>"})
    return content


# ---------- Calls ----------

class NotesError(RuntimeError):
    pass


def make_client(cfg: Config):
    if cfg.provider == "vertex":
        from anthropic import AnthropicVertex

        credentials = None
        if cfg.vertex_credentials:
            from google.oauth2 import service_account

            credentials = service_account.Credentials.from_service_account_file(
                str(Path(cfg.vertex_credentials).expanduser()),
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
            project = cfg.vertex_project or credentials.project_id
        else:
            project = cfg.vertex_project
        return AnthropicVertex(project_id=project, region=cfg.vertex_region, credentials=credentials, max_retries=4)
    if cfg.provider != "anthropic":
        raise ValueError(f"Unknown provider: {cfg.provider} (use anthropic or vertex)")
    return anthropic.Anthropic(max_retries=4)


def _params(cfg: Config, system: str, content: list[dict], model: type[BaseModel], max_tokens: int) -> dict:
    return dict(
        model=cfg.model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": cfg.effort, "format": {"type": "json_schema", "schema": _strict_schema(model)}},
    )


def _parse(resp, model: type[BaseModel]) -> tuple[BaseModel | None, str | None]:
    """The reply as `model`, or (None, why not). A refusal raises."""
    if resp.stop_reason == "refusal":
        raise NotesError("Claude declined this section (refusal). Try a different model in config.")
    if resp.stop_reason == "max_tokens":
        return None, "the reply was cut off at max_tokens"
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        return model.model_validate(json.loads(text)), None
    except (json.JSONDecodeError, ValidationError) as e:
        return None, str(e)


def _call(client, cfg: Config, system: str, content: list[dict], model: type[BaseModel],
          max_tokens: int = 16000, log_dir: Path | None = None, kind: str = "call") -> BaseModel:
    """One structured call, with a retry if the reply doesn't validate.
    Every response's token usage (retries included) goes to log_dir/usage.jsonl."""
    last_err = None
    for attempt in range(2):
        kwargs = _params(cfg, system, content, model, max_tokens)
        if cfg.provider == "anthropic":
            # If a safety classifier declines, the API retries on a fallback model in the same call.
            # (Not available on Vertex AI.)
            resp = client.beta.messages.create(**kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        else:
            resp = client.messages.create(**kwargs)
        if getattr(resp, "usage", None) is not None:
            usage.record(log_dir, kind, cfg.model, resp.usage, cfg.prices)
        result, last_err = _parse(resp, model)
        if result is not None:
            return result
        if resp.stop_reason == "max_tokens":
            max_tokens *= 2
    raise NotesError(f"Could not get valid notes after retrying: {last_err}")


def _key(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _request_key(cfg: Config, system: str, content: list[dict], schema: type[BaseModel]) -> str:
    """Fingerprint of everything a request sends: same key, same notes, so the cached reply is reused."""
    texts = [b["text"] for b in content if b["type"] == "text"]
    return _key(cfg.model, cfg.effort, schema.__name__, system, texts)


SECTION_COST = 0.25  # $ per section call on Opus 5.5 (~8 frames), before there is history to average


def estimate_cost(n_calls: int, cfg: Config) -> float:
    per_call = usage.average_section_cost(cfg.jobs_dir, cfg.model)
    if per_call is None:  # scale the Opus 5.5 figure by this model's output price
        price = cfg.prices.get(cfg.model) or usage.PRICES.get(cfg.model) or usage.PRICES["claude-opus-5-5"]
        per_call = SECTION_COST * float(price[1]) / usage.PRICES["claude-opus-5-5"][1]
    return n_calls * per_call * (0.5 if cfg.batch else 1)


def write_sections(src: Source, sections: list[dict], frames: list[dict], cfg: Config,
                   job_dir: Path, confirm=None) -> list[dict]:
    """One call per section, cached per section by what the call sends (sections/<key>.json):
    when more of a lesson is captured, only the sections whose transcript or frames changed are
    written again. A lesson with a single section gets its overview in the same call."""
    out_dir = job_dir / "sections"
    single = len(sections) == 1
    jobs = []
    for sec in sections:
        picks = [] if cfg.screenshots == "off" else frames_for(
            frames, sec["start"], sec["end"], cfg.max_frames_per_section, cfg.min_frame_score)
        content = _section_content(src, sec, picks, cfg)
        schema = SectionNotes
        if single:
            content.append({"type": "text", "text": LESSON_EXTRA.format(lang=_overview_lang(cfg))})
            schema = LessonNotes
        jobs.append((sec, picks, content, schema, _request_key(cfg, SYSTEM, content, schema)))

    results: dict[int, dict] = {}
    todo = []
    for job in jobs:
        sec, key = job[0], job[4]
        cache = out_dir / f"{key}.json"
        if cache.exists():
            data = read_json(cache)
            data.update(index=sec["index"], start=sec["start"], chapter=sec.get("chapter"))
            results[sec["index"]] = data
        else:
            todo.append(job)

    if todo:
        cached = len(sections) - len(todo)
        est = estimate_cost(len(todo), cfg)
        if cfg.cost_warn_usd and est > cfg.cost_warn_usd:
            msg = f"Writing {len(todo)} section(s) will cost about ${est:.2f} (limit cost_warn_usd: ${cfg.cost_warn_usd:g})"
            if confirm is None:
                log("Warning: " + msg)
            elif not confirm(msg):
                raise NotesError("Stopped before calling Claude (over the cost limit). "
                                 "Raise cost_warn_usd in config.yaml or set it to 0 to skip this check.")
        log(f"Writing notes for {len(todo)} section(s) with {cfg.model} "
            + ("as a batch" if cfg.batch else f"({cfg.max_workers} in parallel)")
            + (f"; {cached} unchanged section(s) reused" if cached else ""))
    elif sections:
        log(f"All {len(sections)} section(s) unchanged; reusing their notes")

    client = None
    batched: dict[str, BaseModel] = {}
    if todo and cfg.batch:
        from .batch import run_batch

        batched = run_batch(job_dir, [(j[4], SYSTEM, j[2], j[3]) for j in todo], cfg)
        if len(batched) < len(todo):
            log(f"{len(todo) - len(batched)} section(s) failed in the batch; writing them now at the normal price")
    if len(batched) < len(todo):
        client = make_client(cfg)

    def work(job) -> dict:
        sec, picks, content, schema, key = job
        notes = batched.get(key) or _call(client, cfg, SYSTEM, content, schema, log_dir=job_dir,
                                          kind="lesson" if schema is LessonNotes else "section")
        valid = {f["id"]: f for f in picks}
        raw = notes.model_dump()
        data = {k: raw[k] for k in ("title", "notes_markdown", "key_points", "frames")}
        data["frames"] = [
            {**p, "path": valid[p["frame_id"]]["path"], "time": valid[p["frame_id"]]["start"]}
            for p in data["frames"] if p["frame_id"] in valid
        ]
        if schema is LessonNotes:
            data["overview"] = {"title": raw["lesson_title"], **{k: raw[k] for k in
                                ("tldr", "key_takeaways", "glossary", "review_questions")}}
        data.update(index=sec["index"], start=sec["start"], chapter=sec.get("chapter"))
        write_json(out_dir / f"{key}.json", data)
        return data

    errors = []
    if todo:
        with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
            futures = {pool.submit(work, j): j[0] for j in todo}
            for fut in as_completed(futures):
                sec = futures[fut]
                try:
                    results[sec["index"]] = fut.result()
                    log(f"  section {sec['index'] + 1}/{len(sections)} done")
                except Exception as e:  # keep going; finished sections are cached
                    errors.append(f"section {sec['index'] + 1}: {e}")

    if errors and all("authentication" in e.lower() for e in errors):
        raise NotesError("No valid Claude API key. Set ANTHROPIC_API_KEY and rerun; "
                         "the download, transcript and frames are already saved.")
    if errors:
        raise NotesError("Some sections failed (finished ones are saved; rerun to retry):\n  " + "\n  ".join(errors))
    # Drop notes of sections that no longer exist (the lesson was split differently).
    keep = {j[4] for j in jobs}
    for old in out_dir.glob("*.json"):
        if old.stem not in keep:
            old.unlink()
    return [results[i] for i in sorted(results)]


def _overview_lang(cfg: Config) -> str:
    return f"Write in {cfg.notes_language}." if cfg.notes_language else "Write in the same language as the notes."


def write_overview(src: Source, notes: list[dict], cfg: Config, job_dir: Path) -> dict:
    """The summary, takeaways, glossary and questions at the top. Cached until the section notes
    change; a single-section lesson already got it from its section call."""
    cache = job_dir / "overview.json"
    if len(notes) == 1 and notes[0].get("overview"):
        data = {**notes[0]["overview"], "_key": "lesson"}
        write_json(cache, data)
        return data
    body = "\n\n".join(
        f"## {n['title']} [{fmt_ts(n['start'])}]\n{n['notes_markdown']}\nKey points:\n"
        + "\n".join(f"- {k}" for k in n["key_points"])
        for n in notes
    )
    content = [{"type": "text", "text":
        f"Video: {src.title}" + (f" by {src.channel}" if src.channel else "") +
        f"\nLength: {fmt_ts(src.duration)}\n\nThese are the section notes for the whole video. "
        f"Write the overview that goes at the top of the notes, plus a glossary and review questions "
        f"that help the reader remember the material later. {_overview_lang(cfg)}\n\n<notes>\n{body}\n</notes>"}]
    system = ("You write the overview for a set of study notes made from a video. "
              "Base everything on the notes provided; do not add outside facts.")
    key = _request_key(cfg, system, content, Overview)
    if cache.exists():
        cached = read_json(cache)
        if cached.get("_key") == key:
            return cached
    log("Writing summary, takeaways, glossary and review questions")
    data = _call(make_client(cfg), cfg, system, content, Overview, log_dir=job_dir, kind="overview").model_dump()
    data["_key"] = key
    write_json(cache, data)
    return data


# ---------- Chapters ----------

class ChapterPlan(BaseModel):
    title: str = Field(description="Short chapter title naming its topic")
    first_section: int = Field(description="Number of the first section in this chapter (1-based)")
    last_section: int = Field(description="Number of the last section in this chapter (1-based, inclusive)")


class ChapterPlans(BaseModel):
    chapters: list[ChapterPlan]


def make_chapters(notes: list[dict], cfg: Config, job_dir: Path) -> list[dict]:
    """Group section notes into chapters.

    time:  one chapter per section (sections already follow YouTube chapters or fixed time slices).
    topic: Claude groups consecutive sections that cover the same subject.
    Returns [{"number", "title", "start", "sections": [section notes...]}].
    """
    plan = None
    if cfg.chapters == "topic" and len(notes) > 2:
        cache = job_dir / "chapters-topic.json"
        key = _key(cfg.model, [(n["title"], n["key_points"]) for n in notes])
        cached = read_json(cache) if cache.exists() else None
        if isinstance(cached, dict) and cached.get("key") == key:
            plan = cached["plan"]
        else:
            plan = _plan_topics(notes, cfg, job_dir)
            if plan:
                write_json(cache, {"key": key, "plan": plan})
    if not plan:
        plan = [{"title": n["title"], "first_section": i + 1, "last_section": i + 1} for i, n in enumerate(notes)]

    chapters = []
    for num, c in enumerate(plan, 1):
        secs = notes[c["first_section"] - 1: c["last_section"]]
        chapters.append({"number": num, "title": c["title"], "start": secs[0]["start"], "sections": secs})
    return chapters


def _plan_topics(notes: list[dict], cfg: Config, job_dir: Path | None = None) -> list[dict] | None:
    log("Grouping sections into chapters by topic")
    listing = "\n\n".join(
        f"Section {i + 1} [{fmt_ts(n['start'])}]: {n['title']}\n" + "\n".join(f"- {k}" for k in n["key_points"])
        for i, n in enumerate(notes)
    )
    content = [{"type": "text", "text":
        f"These are the {len(notes)} consecutive sections of a video's notes. Group them into chapters by topic, "
        "like the chapters of a book. Chapters must keep the original order, cover every section exactly once, "
        "and each must be a run of consecutive sections. A chapter may hold a single section. "
        "Merge sections only when they continue the same topic.\n\n" + listing}]
    system = "You organise study notes into book chapters."
    try:
        result = _call(make_client(cfg), cfg.__class__(**{**cfg.__dict__, "effort": "low"}),
                       system, content, ChapterPlans, max_tokens=4000, log_dir=job_dir, kind="chapters")
    except NotesError as e:
        log(f"Topic grouping failed ({e}); using one chapter per section")
        return None
    plan = [c.model_dump() for c in result.chapters]
    # The plan must tile 1..N in order; otherwise fall back.
    expected = 1
    for c in plan:
        if c["first_section"] != expected or c["last_section"] < c["first_section"]:
            log("Topic grouping returned an invalid plan; using one chapter per section")
            return None
        expected = c["last_section"] + 1
    if expected != len(notes) + 1:
        log("Topic grouping skipped some sections; using one chapter per section")
        return None
    return plan
