"""One HTML file with the screenshots inside it, for sending to someone (WhatsApp, email).

notes.html loads its pictures from the images/ folder next to it, so sent on its own it arrives
without them. The share file carries them as data, and works offline.
"""

from __future__ import annotations

import base64
import html
import mimetypes
import re
from pathlib import Path
from urllib.parse import unquote

SHARE_NAMES = {"notes.html": "notes-share.html", "index.html": "course-share.html"}

IMG_SRC_RE = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")')
HIDDEN_PAGE_RE = re.compile(r'(<article class="page[^>]*?) hidden>')
# Phone previews (iPhone's, for one) often don't run scripts. The reader hides all but one chapter and
# relies on its script to turn pages, so here every chapter starts visible and the script hides them.
NO_SCRIPT = ("<noscript><style>.pager,.topbar,.side{display:none!important}"
             ".app{display:block!important}</style></noscript>\n</head>")


def write_share(page: Path) -> tuple[Path, int]:
    """Write the share file next to `page`. Returns its path and how many pictures weren't found."""
    missing = 0

    def embed(m: re.Match) -> str:
        nonlocal missing
        src = html.unescape(m.group(2))
        if re.match(r"[a-z][a-z0-9+.-]*:|//", src, re.I):
            return m.group(0)  # on the web, or embedded already
        img = page.parent / unquote(src)
        if not img.is_file():
            missing += 1
            return m.group(0)
        kind = mimetypes.guess_type(img.name)[0] or "image/jpeg"
        return f"{m.group(1)}data:{kind};base64,{base64.standard_b64encode(img.read_bytes()).decode()}{m.group(3)}"

    text = HIDDEN_PAGE_RE.sub(r"\1>", page.read_text(encoding="utf-8")).replace("</head>", NO_SCRIPT, 1)
    out = page.with_name(SHARE_NAMES.get(page.name, f"{page.stem}-share.html"))
    out.write_text(IMG_SRC_RE.sub(embed, text), encoding="utf-8")
    return out, missing


def find_page(target: Path) -> Path | None:
    """The page to share: `target` itself, or the notes (or course book) in that folder."""
    if target.is_file():
        return target if target.suffix == ".html" else None
    return next((target / n for n in SHARE_NAMES if (target / n).is_file()), None)
