"""The single-file version of the notes, for sending to someone."""

from __future__ import annotations

import base64
import re

from typer.testing import CliRunner

from notesos.cli import app
from notesos.html import write_book
from notesos.share import write_share

PICTURE = b"\xff\xd8 not really a jpeg"


def make_notes(folder):
    (folder / "images").mkdir(parents=True)
    (folder / "images" / "f1.jpg").write_bytes(PICTURE)
    body = "Text\n\n![A > B](images/f1.jpg)\n\n![Web](https://example.com/x.jpg)\n\n`<img src=\"images/f1.jpg\">`\n"
    page = folder / "notes.html"
    write_book(page, "T", {"front": "# T\n", "chapters": [body], "glossary": "", "review": ""},
               [{"number": 1, "title": "One", "start": 0}], ["1. One"])
    return page


def test_pictures_are_inside_and_every_chapter_is_visible(tmp_path):
    page = make_notes(tmp_path / "n")
    before = page.read_text()
    out, missing = write_share(page)
    text = out.read_text()
    assert out.name == "notes-share.html" and missing == 0
    assert base64.b64encode(PICTURE).decode() in text
    assert not re.search(r'<img[^>]*src="images/', text) and 'src="https://example.com/x.jpg"' in text
    assert " hidden>" in before and not re.search(r"<article[^>]* hidden>", text)
    assert page.read_text() == before


def test_share_command(tmp_path):
    page = make_notes(tmp_path / "n")
    (page.parent / "images" / "f1.jpg").unlink()
    done = CliRunner().invoke(app, ["share", str(page.parent)])
    assert done.exit_code == 0 and "1 picture(s) not found" in done.output
    assert CliRunner().invoke(app, ["share", str(tmp_path)]).exit_code == 1
