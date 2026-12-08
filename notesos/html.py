"""HTML outputs: a single scrolling page, or a book-style reader with one chapter per screen.

Both are standalone files; images load from the images/ folder next to them.
Layout, CSS and the reader's script live in templates/.
"""

from __future__ import annotations

from pathlib import Path

import markdown
from jinja2 import Environment, PackageLoader, select_autoescape
from markupsafe import Markup

from .util import fmt_ts


def _md(text: str, toc: bool = False) -> Markup:
    exts = ["tables", "fenced_code", "sane_lists"] + (["toc"] if toc else [])
    return Markup(markdown.markdown(text, extensions=exts, output_format="html"))


_env = Environment(loader=PackageLoader("notesos"), autoescape=select_autoescape(["html"]),
                   trim_blocks=True, lstrip_blocks=True)
_env.filters.update(md=_md, ts=fmt_ts)


def write_page(path: Path, title: str, full_md: str) -> None:
    path.write_text(_env.get_template("page.html").render(title=title, full_md=full_md))


def write_book(path: Path, title: str, parts: dict, chapters: list[dict], heads: list[str],
               unit: str = "Chapter") -> None:
    """`unit` names a page: "Chapter" in a video's notes, "Lesson" in a course book (where each
    entry's time is the lesson's length rather than where the chapter starts)."""
    extras = [("glossary", "Glossary", parts["glossary"]), ("review", "Review questions", parts["review"])]
    path.write_text(_env.get_template("book.html").render(
        title=title, unit=unit, parts=parts, chapters=chapters,
        pages=list(zip(chapters, parts["chapters"])), extras=[e for e in extras if e[2]]))
