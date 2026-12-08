"""Screenshots with small text go to Claude at full size (Phase 4 of docs/design/screenshot-quality-plan.md)."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from notesos import frames, llm
from notesos.config import Config
from notesos.ingest import Source


def small_text_slide(path: Path, w=1920, h=1080) -> Path:
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=18)
    for i in range(40):
        d.text((60, 30 + i * 26), f"{i:>3}  def step_{i}(x, y): return transform(x, y, depth={i}) if x else None", fill="black", font=font)
    img.save(path, quality=92)
    return path


def face(path: Path, w=1920, h=1080) -> Path:
    img = Image.new("RGB", (w, h), "#6b7d8f")
    d = ImageDraw.Draw(img)
    d.ellipse((700, 150, 1220, 900), fill="#e0b090")
    d.rectangle((500, 850, 1420, h), fill="#2b2b2b")
    img.filter(ImageFilter.GaussianBlur(6)).save(path, quality=92)
    return path


def test_fine_tells_small_text_from_a_face(tmp_path: Path):
    cfg = Config()
    assert frames._fine(small_text_slide(tmp_path / "a.jpg"), 1024) >= cfg.dense_threshold
    assert frames._fine(face(tmp_path / "b.jpg"), 1024) < cfg.dense_threshold
    assert frames._fine(small_text_slide(tmp_path / "c.jpg", 900, 506), 1024) == 0  # already small enough


def test_dense_frames_sent_larger(tmp_path: Path):
    cfg = Config()
    a, b = small_text_slide(tmp_path / "a.jpg"), face(tmp_path / "b.jpg")
    fr = [
        {"id": "f00001", "path": str(a), "start": 1, "on_screen": 10, "fine": frames._fine(a, 1024)},
        {"id": "f00002", "path": str(b), "start": 20, "on_screen": 10, "fine": frames._fine(b, 1024)},
        {"id": "f00003", "path": str(a), "start": 30, "on_screen": 10},  # from before Phase 4: no measure
    ]
    src = Source(job_id="x", title="T", video_path=None, duration=60)
    sec = {"index": 0, "start": 0, "end": 60, "segments": [{"start": 0, "text": "hello"}]}
    content = llm._section_content(src, sec, fr, cfg)
    widths = [Image.open(io.BytesIO(base64.b64decode(c["source"]["data"]))).width for c in content if c["type"] == "image"]
    assert widths == [1920, 1024, 1024]
