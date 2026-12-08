"""Crop a screenshot to its content before it goes to Claude and into the notes.

- **Black bars** (`crop: bars`, and always with `crop: slide`): letterbox or pillarbox borders, i.e. border rows and
  columns that are black and even. Text is never even, so it can't be cut.
- **Slide rectangle** (`crop: slide`, the default): a slide shown as a card inside a bigger frame (a slide on a
  background, next to the presenter's webcam box). The slide is found as a large rectangle with
  straight edges on all four sides, and is cropped to only when that is clear:
    - each of the four edges runs along most of its side,
    - it is slide-shaped (from square to about 2.4:1) and covers 25–92% of the frame,
    - everything outside it is plain background, apart from other boxes (a webcam box): not one
      patch of text, a logo or a picture outside them, so a framed panel on a full-screen slide
      (with its title outside the panel) is never mistaken for the slide.
  A full-screen slide, a diagram running to the edge or a screen share with side panels fails one
  of these, so it is left whole.

All measuring happens on a 640 px wide grey copy; the crop is applied to the full-size image.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

WORK_W = 640
BAR_MEAN = 20  # a border line darker than this...
BAR_STD = 6  # ...and this even is a black bar
EDGE = 8  # brightness step that counts as an edge
FLAT = 10  # the most a background pixel may differ from its neighbours
MIN_SIDE = 0.75  # each edge of the rectangle must run along this share of its side
MAX_BUSY = 0.02  # share of the background (outside the slide and other boxes) allowed to be busy
BLOCK = 16  # ...and no 16×16 patch of it may hold text, a logo or a picture:
BLOCK_BUSY = 0.10  # at most this share of a patch's background pixels busy
SLIDE_AREA = (0.25, 0.92)
SLIDE_ASPECT = (1.0, 2.4)
SPLIT = 0.9  # a line across this much of a rectangle's inside splits it in two
BOX_MIN_AREA = 0.02  # other boxes (a webcam box) counted as not-background from this size
MARGIN = 3  # work pixels kept around a slide's edge (its border and rounded corners)


def find(img: Image.Image, mode: str) -> tuple[tuple[int, int, int, int], str] | None:
    """The box to crop to, in the image's own pixels, and why ("slide" or "bars"); None to keep it whole."""
    if mode == "off":
        return None
    scale = img.width / WORK_W
    g = np.asarray(img.convert("L").resize((WORK_W, max(1, round(img.height / scale))), Image.BOX), dtype=np.float32)
    box, kind = None, None
    if mode == "slide":
        box, kind = _slide(g), "slide"
    if box is None:
        box, kind = _bars(g), "bars"
    if box is None:
        return None
    left, top, right, bottom = box
    full = (round(left * scale), round(top * scale), min(img.width, round(right * scale)), min(img.height, round(bottom * scale)))
    return full, kind


def save(src: Path, dest: Path, mode: str) -> str | None:
    """Write src to dest, cropped if there's something to crop. Returns what was cropped, if anything."""
    with Image.open(src) as img:
        found = find(img, mode)
        if found:
            box, kind = found
            img.convert("RGB").crop(box).save(dest, "JPEG", quality=92)
            return kind
    dest.write_bytes(src.read_bytes())
    return None


# ---------- Black bars ----------

def _bars(g: np.ndarray) -> tuple[int, int, int, int] | None:
    h, w = g.shape

    def bar(line: np.ndarray) -> bool:
        return line.size > 0 and line.mean() < BAR_MEAN and line.std() < BAR_STD

    top = 0
    while top < h and bar(g[top]):
        top += 1
    bottom = h
    while bottom > top and bar(g[bottom - 1]):
        bottom -= 1
    left = 0
    while left < w and bar(g[top:bottom, left]):
        left += 1
    right = w
    while right > left and bar(g[top:bottom, right - 1]):
        right -= 1
    if bottom - top < 0.4 * h or right - left < 0.4 * w:
        return None  # (nearly) all black: nothing to keep
    if (right - left) * (bottom - top) > 0.97 * w * h:
        return None  # nothing worth trimming
    pad = 1  # keep a pixel so the edge of the picture isn't shaved
    return max(0, left - pad), max(0, top - pad), min(w, right + pad), min(h, bottom + pad)


# ---------- Slide rectangle ----------

def _close(m: np.ndarray, axis: int) -> np.ndarray:
    """Bridge one-pixel gaps along an axis."""
    return m | (np.roll(m, 1, axis) & np.roll(m, -1, axis))


def _runs(m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Longest run of True down each column of m: (length, start) per column."""
    cur = np.zeros(m.shape[1], dtype=np.int32)
    best = np.zeros_like(cur)
    end = np.zeros_like(cur)
    for i in range(m.shape[0]):
        cur = np.where(m[i], cur + 1, 0)
        better = cur > best
        best = np.where(better, cur, best)
        end = np.where(better, i, end)
    return best, end - best + 1


def _lines(m: np.ndarray, min_len: int) -> list[tuple[int, int, int]]:
    """Straight lines down the columns of edge mask m: (column, start, end), neighbours merged."""
    length, start = _runs(_close(m, 0))
    out: list[tuple[int, int, int]] = []
    for x in np.flatnonzero(length >= min_len):
        line = (int(x), int(start[x]), int(start[x] + length[x]))
        if out and x - out[-1][0] <= 2:
            if length[x] > out[-1][2] - out[-1][1]:
                out[-1] = line
        else:
            out.append(line)
    return out


def _rects(g: np.ndarray, min_w: float, min_h: float) -> list[tuple[float, tuple[int, int, int, int]]]:
    """Rectangles with an edge on all four sides: (how fully the weakest side is edged, box)."""
    h, w = g.shape
    vert = np.zeros((h, w), dtype=bool)  # edge between x and x+1, marked on both
    d = np.abs(np.diff(g, axis=1)) > EDGE
    vert[:, 1:] |= d
    vert[:, :-1] |= d
    horiz = np.zeros((h, w), dtype=bool)
    d = np.abs(np.diff(g, axis=0)) > EDGE
    horiz[1:] |= d
    horiz[:-1] |= d
    vlines = _lines(vert, int(min_h * h * MIN_SIDE))
    hlines = _lines(horiz.T, int(min_w * w * MIN_SIDE))  # (row, start, end)
    hfull = _close(horiz, 1)
    vfull = _close(vert, 0)
    tol = max(3, round(0.05 * h))
    found = []
    for i, (lx, ly0, ly1) in enumerate(vlines):
        for rx, ry0, ry1 in vlines[i + 1:]:
            if rx - lx < min_w * w or min(ly1, ry1) <= max(ly0, ry0):
                continue  # too narrow, or the two sides don't sit side by side
            y0, y1 = min(ly0, ry0), max(ly1, ry1)  # one side may fade out early; coverage is checked below

            def side_row(y_guess: int) -> tuple[float, int]:
                ys = range(max(0, y_guess - tol), min(h, y_guess + tol + 1))
                return max((hfull[y, lx:rx + 1].mean(), y) for y in ys)

            top_cov, top = side_row(y0)
            bot_cov, bottom = side_row(y1 - 1)
            if bottom - top < min_h * h:
                continue
            left_cov = vfull[top:bottom + 1, lx].mean()
            right_cov = vfull[top:bottom + 1, rx].mean()
            # Two boxes side by side (webcam and slide) aren't one rectangle: a line right across the
            # inside, from edge to edge, means it's split.
            split = any(lx + 4 < x < rx - 4 and vfull[top:bottom + 1, x].mean() >= SPLIT for x, _, _ in vlines) or \
                any(top + 4 < y < bottom - 4 and hfull[y, lx:rx + 1].mean() >= SPLIT for y, _, _ in hlines)
            if split:
                continue
            found.append((float(min(top_cov, bot_cov, left_cov, right_cov)), (lx, top, rx + 1, bottom + 1)))
    return found


def _slide(g: np.ndarray) -> tuple[int, int, int, int] | None:
    h, w = g.shape
    rects = [(c, b) for c, b in _rects(g, 0.1, 0.1) if c >= MIN_SIDE]
    slides = []
    for _, (l, t, r, b) in rects:
        area = (r - l) * (b - t) / (w * h)
        aspect = (r - l) / max(1, b - t)
        if SLIDE_AREA[0] <= area <= SLIDE_AREA[1] and SLIDE_ASPECT[0] <= aspect <= SLIDE_ASPECT[1]:
            slides.append((area, (l, t, r, b)))
    if not slides:
        return None
    busy = np.zeros((h, w), dtype=bool)
    busy[:, 1:] |= np.abs(np.diff(g, axis=1)) > FLAT
    busy[1:] |= np.abs(np.diff(g, axis=0)) > FLAT
    e = 2  # the boxes' own borders aren't background
    for _, (l, t, r, b) in sorted(slides, reverse=True):  # the biggest that passes
        # Everything else must be plain background, apart from other boxes beside the slide.
        other = np.ones((h, w), dtype=bool)
        other[max(0, t - e):b + e, max(0, l - e):r + e] = False
        for _, (bl, bt, br, bb) in rects:
            overlap = max(0, min(r, br) - max(l, bl)) * max(0, min(b, bb) - max(t, bt))
            if (br - bl) * (bb - bt) >= BOX_MIN_AREA * w * h and overlap == 0:
                other[max(0, bt - e):bb + e, max(0, bl - e):br + e] = False
        if other.mean() < 0.02:
            continue  # nothing left to call background: not a slide on a background
        if busy[other].mean() <= MAX_BUSY and not _busy_patch(busy, other):
            return max(0, l - MARGIN), max(0, t - MARGIN), min(w, r + MARGIN), min(h, b + MARGIN)
    return None


def _busy_patch(busy: np.ndarray, other: np.ndarray) -> bool:
    """Is there a patch of background with something in it (text, a logo)?"""
    h, w = busy.shape
    for y in range(0, h, BLOCK):
        for x in range(0, w, BLOCK):
            o = other[y:y + BLOCK, x:x + BLOCK]
            n = o.sum()
            if n >= BLOCK * BLOCK // 4 and (busy[y:y + BLOCK, x:x + BLOCK] & o).sum() > BLOCK_BUSY * n:
                return True
    return False
