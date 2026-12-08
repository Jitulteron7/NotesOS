"""Screenshots on change (notesos/scenes.py) and how the frame filter uses the timeline."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from notesos import frames, scenes
from notesos.config import Config

W, H = scenes.THUMB_W, scenes.THUMB_H
rng = np.random.default_rng(1)


def slide(level: int, lines: int = 0) -> np.ndarray:
    """A plain picture with `lines` dark text lines (2 rows each) near the top."""
    img = np.full((H, W), level, dtype=np.uint8)
    for k in range(lines):
        img[4 + 4 * k: 6 + 4 * k, 8:40] = 20
    return img


def webcam(img: np.ndarray) -> np.ndarray:
    """The presenter's box in the corner (about 10% of the picture), never still."""
    out = img.copy()
    out[H - 12:, W - 20:] = rng.integers(0, 255, (12, 20))
    return out


def run(pictures: list[tuple[float, np.ndarray]], change=0.10, backup=12.0, step=scenes.SAMPLE):
    """Play (duration, picture) parts back to back; returns screenshot times and the timeline."""
    det = scenes.Detector(change, backup)
    shots = []
    t = 0.0
    for dur, pic in pictures:
        for _ in range(round(dur / step)):
            thumb = pic() if callable(pic) else pic
            if det.feed(t, thumb):
                det.taken(thumb)
                shots.append(t)
            t = round(t + step, 3)
    return shots, det.finish()


def test_each_slide_caught_once_short_ones_too():
    shots, spans = run([(10, slide(200, 3)), (2, slide(60, 5)), (10, slide(230, 2))])
    assert [s for s in shots if s < 10] == [1.0]  # first slide, after it has settled for a second
    assert [s for s in shots if 10 <= s < 12] == [11.0]  # the 2 s slide is caught
    assert [s for s in shots if s >= 12] == [13.0]
    assert spans[0]["changes"] == [9.75, 11.75]


def test_backup_when_nothing_changes():
    shots, _ = run([(30, slide(200, 3))])
    assert shots == [1.0, 13.0, 25.0]


def test_no_screenshot_mid_fade():
    a, b = slide(220, 3).astype(float), slide(40, 6).astype(float)
    fade = [(0.5, (a * (1 - k / 4) + b * k / 4).astype(np.uint8)) for k in range(1, 4)]
    shots, _ = run([(6, a.astype(np.uint8)), *fade, (6, b.astype(np.uint8))])
    assert shots == [1.0, 8.5]  # the first slide, then the second once the fade is over


def test_webcam_box_ignored_but_new_bullet_caught():
    base = slide(200, 2)
    more = slide(200, 3)  # one more line of text: about 1.4% of the thumbnail
    shots, _ = run([(8, lambda: webcam(base)), (8, lambda: webcam(more))])
    assert shots == [1.0, 9.0]


def test_head_moving_now_and_then_ignored():
    """A presenter beside the slide who shifts a little, stops for a second or two, shifts again."""
    base = slide(200, 3)
    yy, xx = np.mgrid[0:H, 0:W]
    k = {"n": 0}

    def frame():
        k["n"] += 1
        dx, dy = [(0, 0), (2, 1), (4, 0), (2, -1)][(k["n"] // 4) % 4]  # a new pose every 2 s
        img = base.copy()
        head = ((xx - 8 - dx) / 6) ** 2 + ((yy - 22 - dy) / 9) ** 2 <= 1
        img[head] = 90
        return img

    shots, _ = run([(40, frame)])
    # The first few poses are taken; once the head has moved a few times it is busy, and after
    # that screenshots are rare (one per pose would be 10 in the last 20 s).
    assert len([t for t in shots if t >= 20]) <= 3, shots


def test_talking_head_only_backups():
    def head():
        img = slide(120)
        img[5:30, 15:50] = rng.integers(0, 255, (25, 35))  # a big moving area
        return img

    shots, _ = run([(40, head)])
    assert shots == [10.5, 22.5, 34.5]  # never settles: a backup every 12 s


def test_seek_starts_a_new_span():
    det = scenes.Detector()
    for t in (0, 0.5, 1, 1.5, 2):
        det.feed(t, slide(200, 2))
    for t in (60, 60.5, 61):
        det.feed(t, slide(200, 2))
    spans = det.finish()
    assert [(s["start"], s["end"]) for s in spans] == [(0, 2), (60, 61)]


def test_on_screen_uses_changes(tmp_path: Path):
    p = [tmp_path / f"{i}.jpg" for i in range(5)]
    shots = [(1.0, p[0]), (13.0, p[1]), (21.0, p[2]), (33.0, p[3]), (100.0, p[4])]
    spans = [{"id": "a", "start": 0, "end": 40, "changes": [20.25, 20.75]}]
    out = {path: (start, end) for _, start, end, path in frames._on_screen(shots, spans, 4.0)}
    assert out[p[0]] == (0, 13.0)  # same picture, still there at the backup
    assert out[p[1]] == (13.0, 20.75)  # ...until the change (the end of the fade)
    assert out[p[2]] == (20.75, 33.0)
    assert out[p[3]] == (33.0, 40)  # last one: until the end of what was played
    assert out[p[4]] == (100.0, 104.0)  # outside the timeline: the old 4 s rule


def test_group_joins_backups_of_same_slide(tmp_path: Path):
    from PIL import Image

    img = Image.new("RGB", (640, 360), "white")
    for y in range(40, 300, 30):
        img.paste((0, 0, 0), (40, y, 600, y + 8))
    paths = []
    for i in range(3):
        paths.append(tmp_path / f"t{i}.jpg")
        img.save(paths[-1])
    spans = [{"id": "a", "start": 0, "end": 36, "changes": []}]
    timed = frames._on_screen([(1.0, paths[0]), (13.0, paths[1]), (25.0, paths[2])], spans, 4.0)
    groups = frames._group(timed, Config())
    assert len(groups) == 1 and (groups[0]["start"], groups[0]["end"]) == (0, 36)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_offline_extract(tmp_path: Path):
    video = tmp_path / "v.mp4"
    parts = ["color=c=white:s=640x360:d=6", "color=c=navy:s=640x360:d=2", "color=c=green:s=640x360:d=6"]
    inputs = sum((["-f", "lavfi", "-i", p] for p in parts), [])
    subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", "concat=n=3:v=1:a=0",
                    "-r", "25", "-pix_fmt", "yuv420p", str(video)], check=True)
    out = tmp_path / "raw"
    n = scenes.extract(video, out, tmp_path / "scenes.json", 0.10, 12.0)
    names = sorted(p.name for p in out.glob("t*.jpg"))
    assert n == 3 and names == ["t000001000.jpg", "t000007000.jpg", "t000009000.jpg"]
    assert (out / ".done-scenes").exists()
