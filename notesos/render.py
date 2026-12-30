"""Write the notes folder in the chosen formats.

Always:       notes.md (everything in one file), flashcards.tsv (Anki import), images/
book:         notes.html as a reader, one chapter at a time
page:         one scrolling HTML page (notes.html, or notes-onepage.html when book is also chosen)
chapters-md:  chapters/index.md plus one Markdown file per chapter
markdown:     nothing extra (notes.md only)

With book or page there is also notes-share.html: notes.html with the pictures inside it, for sending.
"""

from __future__ import annotations

import re
import shutil
from datetime import date
from pathlib import Path

from markdown.extensions.toc import slugify as _toc_slug

from .html import write_book, write_page
from .ingest import Source
from .share import write_share
from .util import fmt_ts, slugify

FRAME_RE = re.compile(r"\{\{\s*frame:\s*([\w-]+)\s*\}\}")


# Times Claude writes in the notes: [2:46], [1:02:46], [49:29, 51:54], and (2:46) at the end of a heading.
_TIME = r"\d{1,3}:[0-5]\d(?::[0-5]\d)?"
TIMES_RE = re.compile(rf"\[({_TIME}(?:\s*[,–-]\s*{_TIME})*)\](?![(\[:])")
HEADING_TIME_RE = re.compile(rf"^(#{{1,6}} .*)\(({_TIME})\)[ \t]*$", re.M)
CODE_RE = re.compile(r"(^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\2[^\n]*$|`[^`\n]+`)", re.M | re.S)


def anchor(text: str) -> str:
    """Same id the Markdown renderer gives a heading, so contents links work."""
    return _toc_slug(text, "-")


def _link(src: Source, seconds: float) -> str:
    label = fmt_ts(seconds)
    if src.url and "youtube.com" in src.url:
        return f"[{label}]({src.url}&t={int(seconds)}s)"
    return f"`{label}`"


def _link_times(src: Source, text: str) -> str:
    """Make the times in the notes clickable, and write them all the same way ([108:17] → 1:48:17).
    Code is left alone, and so is anything past the end of the video (not a time in it)."""
    def one(m: re.Match) -> str:
        seconds = 0
        for part in m.group(0).split(":"):
            seconds = seconds * 60 + int(part)
        if seconds > src.duration:
            return m.group(0)
        link = _link(src, seconds)
        return link if link.startswith("[") else f"[{fmt_ts(seconds)}]"

    def times(m: re.Match) -> str:
        linked = re.sub(_TIME, one, m.group(1))
        return linked if "[" in linked else m.group(0)

    out, pos = [], 0
    for code in [*CODE_RE.finditer(text), None]:
        prose = text[pos:code.start() if code else len(text)]
        out.append(TIMES_RE.sub(times, HEADING_TIME_RE.sub(r"\1[\2]", prose)))
        if code:
            out.append(code.group(0))
            pos = code.end()
    return "".join(out)


def render(src: Source, chapters: list[dict], overview: dict, out_root: Path, formats: list[str]) -> Path:
    out_dir = out_root / slugify(src.title)
    if src.course:  # captured lessons are grouped by course: notes/<course>/<lesson>/
        out_dir = out_root / slugify(src.course) / slugify(src.title)
    img_dir = out_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    title = overview.get("title") or src.title
    grouped = any(len(c["sections"]) > 1 for c in chapters)

    parts = {
        "front": _front(src, overview, title),
        "chapters": [_chapter_md(src, c, img_dir, grouped) for c in chapters],
        "glossary": _glossary(overview),
        "review": _review(overview),
    }
    heads = [f"{c['number']}. {c['title']}" for c in chapters]

    full = _full_markdown(src, title, parts, chapters, heads)
    notes_path = out_dir / "notes.md"
    notes_path.write_text(full)
    _write_flashcards(overview, out_dir / "flashcards.tsv")

    # Remove HTML/chapter outputs from earlier runs that this run doesn't produce.
    for stale in ("notes.html", "notes-onepage.html", "notes-share.html"):
        (out_dir / stale).unlink(missing_ok=True)
    if "chapters-md" not in formats:
        shutil.rmtree(out_dir / "chapters", ignore_errors=True)

    if "book" in formats:
        write_book(out_dir / "notes.html", title, parts, chapters, heads)
    if "page" in formats:
        write_page(out_dir / ("notes-onepage.html" if "book" in formats else "notes.html"), title, full)
    if "chapters-md" in formats:
        _write_chapter_files(out_dir, title, parts, chapters, heads)

    main = out_dir / "notes.html"
    if not main.exists():
        return notes_path
    write_share(main)
    return main


# ---------- Pieces ----------

def _front(src: Source, overview: dict, title: str) -> str:
    if src.kind == "capture":
        meta = [f"**Lesson:** [{src.title}]({src.url})" if src.url else f"**Lesson:** {src.title}"]
        if src.course:
            meta.append(f"**Course:** {src.course}")
        if src.site:
            meta.append(f"**Site:** {src.site}")
    else:
        meta = [f"**Source:** {src.url or Path(src.video_path).name}"]
    if src.channel:
        meta.append(f"**Channel:** {src.channel}")
    meta += [f"**Length:** {fmt_ts(src.duration)}", f"**Notes made:** {date.today().isoformat()}"]
    lines = [f"# {title}\n", "  \n".join(meta) + "\n", "## TL;DR\n", overview["tldr"].strip() + "\n",
             "## Key takeaways\n"]
    lines += [f"- {t}" for t in overview["key_takeaways"]]
    return "\n".join(lines) + "\n"


def _chapter_md(src: Source, ch: dict, img_dir: Path, grouped: bool) -> str:
    """Body of one chapter, without its top heading (each format adds that)."""
    multi = grouped and len(ch["sections"]) > 1
    out = [] if multi else [f"{_link(src, ch['start'])}\n"]  # with sub-sections, each carries its own time
    for sec in ch["sections"]:
        body = _place_images(sec, img_dir, src).strip()
        if multi:
            # Chapter is the ## level, so the section becomes ### and its own headings move down one level.
            out.append(f"### {sec['title']}\n\n{_link(src, sec['start'])}\n")
            body = re.sub(r"^(#{1,5}) ", r"#\1 ", body, flags=re.M)
        out.append(body + "\n")
        if sec["key_points"]:
            out.append("> **Key points**")
            out += [f"> - {k}" for k in sec["key_points"]]
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def _glossary(overview: dict) -> str:
    if not overview["glossary"]:
        return ""
    return "\n".join(f"- **{g['term']}** — {g['definition']}" for g in overview["glossary"]) + "\n"


def _review(overview: dict) -> str:
    lines = []
    for i, qa in enumerate(overview["review_questions"], 1):
        lines.append(f"{i}. {qa['question']}")
        lines.append(f"   <details><summary>Answer</summary>{qa['answer']}</details>\n")
    return "\n".join(lines)


def _full_markdown(src: Source, title: str, parts: dict, chapters: list[dict], heads: list[str]) -> str:
    out = [parts["front"], "## Contents\n"]
    for c, head in zip(chapters, heads):
        out.append(f"{c['number']}. [{c['title']}](#{anchor(head)}) — {_link(src, c['start'])}")
    out.append("")
    for head, body in zip(heads, parts["chapters"]):
        out.append(f"## {head}\n\n{body}")
    if parts["glossary"]:
        out.append(f"## Glossary\n\n{parts['glossary']}")
    if parts["review"]:
        out.append(f"## Review questions\n\n{parts['review']}")
    return "\n".join(out).rstrip() + "\n"


def _write_chapter_files(out_dir: Path, title: str, parts: dict, chapters: list[dict], heads: list[str]) -> None:
    ch_dir = out_dir / "chapters"
    shutil.rmtree(ch_dir, ignore_errors=True)
    ch_dir.mkdir()

    def fix(md: str) -> str:
        return md.replace("](images/", "](../images/")

    names = [f"{c['number']:02d}-{slugify(c['title'], 40)}.md" for c in chapters]
    extra = [("glossary.md", "Glossary", parts["glossary"]), ("review-questions.md", "Review questions", parts["review"])]
    extra = [e for e in extra if e[2]]
    order = [("index.md", title)] + list(zip(names, heads)) + [(e[0], e[1]) for e in extra]

    def nav(i: int) -> str:
        prev = f"[← {order[i - 1][1]}]({order[i - 1][0]})" if i > 0 else ""
        nxt = f"[{order[i + 1][1]} →]({order[i + 1][0]})" if i + 1 < len(order) else ""
        return f"\n---\n\n{prev}{' · ' if prev and nxt else ''}{nxt}\n"

    index = [fix(parts["front"]), "## Chapters\n"]
    index += [f"{c['number']}. [{c['title']}]({n})" for c, n in zip(chapters, names)]
    index += [f"- [{e[1]}]({e[0]})" for e in extra]
    (ch_dir / "index.md").write_text("\n".join(index) + "\n" + nav(0))

    for i, (name, head, body) in enumerate(zip(names, heads, parts["chapters"]), 1):
        (ch_dir / name).write_text(f"# {head}\n\n{fix(body)}{nav(i)}")
    for j, (name, label, body) in enumerate(extra, len(names) + 1):
        (ch_dir / name).write_text(f"# {label}\n\n{body}{nav(j)}")


# ---------- Images ----------

def _place_images(sec: dict, img_dir: Path, src: Source) -> str:
    frames = {f["frame_id"]: f for f in sec["frames"]}
    used: set[str] = set()

    def sub(m: re.Match) -> str:
        f = frames.get(m.group(1))
        if not f or f["frame_id"] in used:
            return ""  # unknown or repeated placeholder: drop it
        used.add(f["frame_id"])
        return _image_md(f, img_dir, src)

    body = FRAME_RE.sub(sub, _link_times(src, sec["notes_markdown"]))
    # Chosen frames that Claude forgot to place go at the end of the section.
    leftovers = [f for fid, f in frames.items() if fid not in used]
    if leftovers:
        body += "\n\n" + "\n\n".join(_image_md(f, img_dir, src) for f in leftovers)
    return body


def _image_md(f: dict, img_dir: Path, src: Source) -> str:
    name = f"{f['frame_id']}.jpg"
    dest = img_dir / name
    if not dest.exists():
        shutil.copy2(f["path"], dest)
    return f"![{f['caption']}](images/{name})\n*{f['caption']}* — {_link(src, f['time'])}"


# ---------- Flashcards ----------

def _write_flashcards(overview: dict, path: Path) -> None:
    """Tab-separated front/back; import into Anki via File → Import."""
    rows = [f"{_tsv(q['question'])}\t{_tsv(q['answer'])}" for q in overview["review_questions"]]
    rows += [f"{_tsv(g['term'])}\t{_tsv(g['definition'])}" for g in overview["glossary"]]
    path.write_text("\n".join(rows) + ("\n" if rows else ""))


def _tsv(s: str) -> str:
    return s.replace("\t", " ").replace("\n", "<br>")
