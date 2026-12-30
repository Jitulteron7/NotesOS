"""One book per course: the finished lessons of a course, in the order you watched them.

    notesos course                 list courses with captured lessons
    notesos course "<course>"      write notes/<course>/index.html (+ course.md, flashcards.tsv)

Each lesson keeps its own folder (notes/<course>/<lesson>/); the course book reuses those notes
and their images. The only Claude call is the course overview (summary, merged glossary, review
questions across lessons). The server rebuilds the book after every lesson without that call, keeping
the last overview, and only writes a new one when the course has grown a lot since (AUTO_REFRESH);
`notesos course` and the popup's "Refresh course summary" write a new one on request.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from .approval import Approval
from .config import Config
from .html import write_book
from .progress import task
from .share import write_share
from .util import fmt_ts, log, read_json, slugify, write_json

if TYPE_CHECKING:
    from .llm import CostPlan


@dataclass
class Lesson:
    job_dir: Path
    title: str
    url: str | None
    site: str | None
    course: str
    duration: float
    watched: float  # when it was first captured (epoch seconds): the book's order
    notes_dir: Path
    overview: dict


def find_lessons(cfg: Config) -> dict[str, list[Lesson]]:
    """Finished captured lessons, grouped by course name, each group in watched order."""
    courses: dict[str, list[Lesson]] = {}
    for job in sorted(cfg.jobs_dir.glob("cap-*")):
        try:
            src = read_json(job / "source.json")
            st = read_json(job / "status.json")
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        if st.get("before") and st.get("state") != "done":
            st = st["before"]  # being remade, or waiting for a yes: its notes are still there
        if not src.get("course") or st.get("state") != "done" or not st.get("notes_path"):
            continue
        notes_dir = Path(st["notes_path"]).parent
        if not (notes_dir / "notes.md").exists() or not (job / "overview.json").exists():
            continue
        shots = [p.stat().st_mtime for p in (job / "frames_raw").glob("t*.jpg")]
        lesson = Lesson(
            job_dir=job, title=src["title"], url=src.get("url"), site=src.get("site"), course=src["course"],
            duration=float(src.get("duration") or 0),
            watched=min(shots) if shots else (job / "source.json").stat().st_mtime,
            notes_dir=notes_dir, overview=read_json(job / "overview.json"),
        )
        # Same course under slightly different names (e.g. from the URL before the page loaded).
        key = next((k for k in courses if slugify(k) == slugify(lesson.course)), lesson.course)
        courses.setdefault(key, []).append(lesson)
    for lessons in courses.values():
        lessons.sort(key=lambda l: l.watched)
    return courses


def match_course(courses: dict[str, list[Lesson]], name: str) -> str | None:
    want = slugify(name)
    exact = [c for c in courses if slugify(c) == want]
    if exact:
        return exact[0]
    partial = [c for c in courses if want in slugify(c)]
    return partial[0] if len(partial) == 1 else None


def build_course(course: str, lessons: list[Lesson], cfg: Config, refresh: bool | None = True,
                 approval: Approval | None = None) -> Path:
    """A new course overview is paid for, so it needs `approval`: asked here when refresh is True. With
    refresh=None and no yes for it, the book keeps its old overview.
    refresh: True = a new course overview if the lessons changed; None = only when the course
    has grown a lot since the last one (after each lesson, from the server); False = never."""
    out_dir = cfg.notes_root() / slugify(course)
    out_dir.mkdir(parents=True, exist_ok=True)
    log(f"Course book: “{course}” ({len(lessons)} lesson{'s' if len(lessons) != 1 else ''})")
    overview, covered = _course_overview(course, lessons, cfg, out_dir, refresh, approval or Approval())

    chapters, heads, bodies = [], [], []
    for i, lesson in enumerate(lessons, 1):
        chapters.append({"number": i, "title": lesson.title, "start": lesson.duration})
        heads.append(f"{i}. {lesson.title}")
        bodies.append(_lesson_body(lesson, out_dir))
    parts = {
        "front": _front(course, lessons, overview, covered),
        "chapters": bodies,
        "glossary": "\n".join(f"- **{g['term']}** — {g['definition']}" for g in overview["glossary"]) + "\n"
        if overview["glossary"] else "",
        "review": "\n".join(
            f"{i}. {qa['question']}\n   <details><summary>Answer</summary>{qa['answer']}</details>\n"
            for i, qa in enumerate(overview["review_questions"], 1)),
    }
    title = overview.get("title") or course
    write_book(out_dir / "index.html", title, parts, chapters, heads, unit="Lesson")
    write_share(out_dir / "index.html")
    (out_dir / "course.md").write_text(_markdown(title, parts, heads))
    rows = [f"{_tsv(q['question'])}\t{_tsv(q['answer'])}" for q in overview["review_questions"]]
    rows += [f"{_tsv(g['term'])}\t{_tsv(g['definition'])}" for g in overview["glossary"]]
    (out_dir / "flashcards.tsv").write_text("\n".join(rows) + ("\n" if rows else ""))
    log(f"Course book ready: {out_dir / 'index.html'}")
    return out_dir / "index.html"


# ---------- Pieces ----------

def _front(course: str, lessons: list[Lesson], overview: dict, covered: int | None = None) -> str:
    total = sum(l.duration for l in lessons)
    sites = sorted({l.site for l in lessons if l.site})
    meta = [f"**Course:** {course}"]
    if sites:
        meta.append(f"**Site:** {', '.join(sites)}")
    meta += [f"**Lessons:** {len(lessons)} ({fmt_ts(total)} of video)", f"**Book made:** {date.today().isoformat()}"]
    lines = [f"# {overview.get('title') or course}\n", "  \n".join(meta) + "\n", "## TL;DR\n"]
    if covered is not None and covered < len(lessons):
        lines.append(f"*This summary covers {covered} of {len(lessons)} lessons. Refresh it with "
                     "“Refresh course summary” in the extension, or `notesos course`.*\n")
    lines += [overview["tldr"].strip() + "\n", "## Key takeaways\n"]
    lines += [f"- {t}" for t in overview["key_takeaways"]]
    return "\n".join(lines) + "\n"


SECTION_RE = re.compile(r"^## (.+)$", re.M)
SKIP = {"tl;dr", "key takeaways", "contents", "glossary", "review questions"}


def _lesson_body(lesson: Lesson, out_dir: Path) -> str:
    """The lesson's notes without its own title page, contents, glossary and review questions
    (the course has its own), with image links pointing into the lesson's folder."""
    md = (lesson.notes_dir / "notes.md").read_text()
    pieces = SECTION_RE.split(md)  # [before, head1, body1, head2, body2, ...]
    kept = []
    for head, body in zip(pieces[1::2], pieces[2::2]):
        if head.strip().lower() in SKIP:
            continue
        head = re.sub(r"^\d+\.\s+", "", head.strip())  # "3. Title" -> "Title": the lesson is the chapter now
        kept.append(f"## {head}\n{body.rstrip()}\n")
    rel = lesson.notes_dir.resolve().relative_to(out_dir.resolve()).as_posix() \
        if lesson.notes_dir.resolve().is_relative_to(out_dir.resolve()) else lesson.notes_dir.resolve().as_uri()
    body = "\n".join(kept).replace("](images/", f"]({rel}/images/")
    link = f"[Open this lesson's own notes]({rel}/notes.html)"
    if lesson.url:
        link += f" · [Lesson page]({lesson.url})"
    intro = f"{link}  \n**Length:** {fmt_ts(lesson.duration)}\n\n> {lesson.overview['tldr'].strip()}\n"
    return intro + "\n" + body


def _markdown(title: str, parts: dict, heads: list[str]) -> str:
    out = [parts["front"]]
    for head, body in zip(heads, parts["chapters"]):
        # Lesson is ##, so its chapters move down a level.
        out.append(f"## {head}\n\n" + re.sub(r"^(#{2,5}) ", r"#\1 ", body, flags=re.M))
    if parts["glossary"]:
        out.append(f"## Glossary\n\n{parts['glossary']}")
    if parts["review"]:
        out.append(f"## Review questions\n\n{parts['review']}")
    return "\n".join(out).rstrip() + "\n"


def _tsv(s: str) -> str:
    return s.replace("\t", " ").replace("\n", "<br>")


# ---------- Course overview (one Claude call) ----------

AUTO_REFRESH = (5, 1.5)  # automatic new overview once 5 more lessons, or 50% more, than it covers


def overview_plan(course: str, lessons: list[Lesson], cfg: Config) -> CostPlan | None:
    """What a new course overview would cost now; None if the saved one is up to date (nothing to pay)."""
    from .llm import cost_plan

    system, content, key = _overview_request(course, lessons, cfg)
    if (_saved_overview(course, cfg) or {}).get("key") == key:
        return None
    return cost_plan(0, 0, cfg, course_usd=overview_cost(len(system) + len(content[0]["text"]), cfg), keys=[key])


def overview_cost(characters: int, cfg: Config) -> float:
    from .usage import cost

    tokens = {"input_tokens": characters // 4, "output_tokens": 3000}  # replies so far: 2.4k–2.8k tokens
    usd = cost(cfg.model, prices=cfg.prices, **tokens)
    return cost("claude-opus-5-5", **tokens) if usd is None else usd


def due_after(job_dir: Path, course: str | None, cfg: Config) -> float | None:
    """The cost of the course overview that comes due once this lesson is finished; None if none does."""
    if not course:
        return None
    courses = find_lessons(cfg)
    name = next((c for c in courses if slugify(c) == slugify(course)), None)
    others = [l for l in courses.get(name, []) if l.job_dir.name != job_dir.name]
    if not others or not _grown(_saved_overview(name, cfg), len(others) + 1):
        return None
    characters = len(_overview_request(name, others, cfg)[1][0]["text"])
    return overview_cost(round(characters * (len(others) + 1) / len(others)), cfg)


def _grown(saved: dict | None, lessons: int) -> bool:
    if not saved:
        return True
    covered = saved.get("lessons", lessons)
    return lessons - covered >= AUTO_REFRESH[0] or lessons >= covered * AUTO_REFRESH[1]


def _saved_overview(course: str, cfg: Config) -> dict | None:
    path = cfg.notes_root() / slugify(course) / "course-overview.json"
    return read_json(path) if path.exists() else None


def _course_overview(course: str, lessons: list[Lesson], cfg: Config, out_dir: Path,
                     refresh: bool | None, approval: Approval) -> tuple[dict, int]:
    """The course overview and how many lessons it covers."""
    system, content, key = _overview_request(course, lessons, cfg)
    saved = _saved_overview(course, cfg)
    if saved:
        covered = saved.get("lessons", len(lessons))
        if saved.get("key") == key:
            return saved["overview"], len(lessons)
        if refresh is False or (refresh is None and not (_grown(saved, len(lessons)) and approval.covers("course"))):
            return saved["overview"], min(covered, len(lessons))

    if not approval.covers("course"):
        change = approval.ask(overview_plan(course, lessons, cfg))
        if change:
            cfg.update(change)
        return _course_overview(course, lessons, cfg, out_dir, refresh, approval)

    from .llm import Overview, _call, make_client

    with task("Writing the course overview, glossary and review questions"):
        data = _call(make_client(cfg), cfg, system, content, Overview, approval=approval,
                     log_dir=cfg.jobs_dir / "_courses" / slugify(course), kind="course").model_dump()
    write_json(out_dir / "course-overview.json", {"key": key, "overview": data, "lessons": len(lessons)})
    return data, len(lessons)


def _overview_request(course: str, lessons: list[Lesson], cfg: Config) -> tuple[str, list[dict], str]:
    body = "\n\n".join(
        f"## Lesson {i}: {l.title} ({fmt_ts(l.duration)})\nSummary: {l.overview['tldr']}\nTakeaways:\n"
        + "\n".join(f"- {t}" for t in l.overview["key_takeaways"])
        + ("\nTerms:\n" + "\n".join(f"- {g['term']}: {g['definition']}" for g in l.overview["glossary"])
           if l.overview["glossary"] else "")
        for i, l in enumerate(lessons, 1))
    key = hashlib.sha1((cfg.model + "\n" + course + "\n" + body).encode()).hexdigest()[:16]
    lang = f"Write in {cfg.notes_language}." if cfg.notes_language else "Write in the same language as the lessons."
    content = [{"type": "text", "text":
        f"Course: {course}\n{len(lessons)} lessons, in the order they were studied.\n\n"
        "These are the summaries of each lesson's notes. Write the overview at the front of a book that "
        "collects all these lessons: a title for the book, a summary of the course so far, the most "
        "important takeaways across lessons, one glossary that merges the lessons' terms (one entry per "
        "term), and review questions that cover all the lessons, including ones that connect ideas "
        f"from different lessons. {lang}\n\n<lessons>\n{body}\n</lessons>"}]
    system = ("You write the overview for a book of study notes made from a course's video lessons. "
              "Base everything on the lesson summaries provided; do not add outside facts.")
    return system, content, key
