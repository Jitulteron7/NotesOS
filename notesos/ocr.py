"""Readable words in a screenshot, with tesseract (local, free). None when tesseract isn't installed.

Sparse-text mode (--psm 11) finds words scattered over a slide; only confident words with at least
two letters or digits count, so noise in a face or a photo doesn't. A slide scores dozens, a talking
head 0–3, a title card a handful.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

MIN_CONFIDENCE = 80


def words(path: Path | str) -> int | None:
    found = read(path)
    return None if found is None else len(found)


def read(path: Path | str) -> list[str] | None:
    """The confident words, in reading order (lower-cased)."""
    if not shutil.which("tesseract"):
        return None
    try:
        tsv = subprocess.run(["tesseract", str(path), "-", "--psm", "11", "tsv"],
                             capture_output=True, text=True, timeout=60).stdout
    except (subprocess.TimeoutExpired, OSError):
        return None
    out = []
    for line in tsv.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) != 12:
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        word = cols[11].strip()
        if sum(c.isalnum() for c in word) >= 2 and conf >= MIN_CONFIDENCE:
            out.append(word.lower())
    return out
