"""Cropping screenshots to their content (notesos/crop.py), on made-up frames."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from notesos import crop

W, H = 1280, 720
FONT = ImageFont.load_default(size=36)
SMALL = ImageFont.load_default(size=22)


def slide(w=W, h=H, title="Small commits", lines=4) -> Image.Image:
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    d.text((int(w * 0.06), int(h * 0.06)), title, fill="#1a73e8", font=FONT)
    for i in range(lines):
        d.text((int(w * 0.1), int(h * 0.25) + i * int(h * 0.12)), f"Point number {i + 1} about testing", fill="black", font=SMALL)
    return img


def face(w: int, h: int) -> Image.Image:
    """A webcam picture: a face in front of a busy bookshelf."""
    rnd = random.Random(5)
    img = Image.new("RGB", (w, h), "#3a3a3a")
    d = ImageDraw.Draw(img)
    for _ in range(300):
        x, y = rnd.randrange(w), rnd.randrange(h)
        d.rectangle((x, y, x + 12, y + 40), fill=tuple(rnd.randrange(256) for _ in range(3)))
    d.ellipse((w * 0.25, h * 0.2, w * 0.75, h * 0.8), fill="#e0b090")
    return img


def gradient() -> Image.Image:
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for x in range(W):
        d.line((x, 0, x, H), fill=(60 + x * 120 // W, 110 + x * 100 // W, 230))
    return img


def near(box, want, tol=12):
    return all(abs(a - b) <= tol for a, b in zip(box, want))


def test_letterbox_trimmed():
    img = Image.new("RGB", (W, H), "black")
    img.paste(slide(W, 540), (0, 90))
    box, kind = crop.find(img, "bars")
    assert kind == "bars" and near(box, (0, 90, W, 630))


def test_pillarbox_trimmed():
    img = Image.new("RGB", (W, H), "black")
    img.paste(slide(960, 720), (160, 0))
    box, kind = crop.find(img, "slide")  # no slide card here, so the bars rule applies
    assert kind == "bars" and near(box, (160, 0, 1120, H))


def test_slide_beside_webcam_on_background():
    img = gradient()
    d = ImageDraw.Draw(img)
    img.paste(face(380, 640), (30, 40))
    d.rounded_rectangle((440, 40, 1250, 680), radius=16, fill="white")
    img.paste(slide(780, 600), (455, 60))
    box, kind = crop.find(img, "slide")
    assert kind == "slide" and near(box, (440, 40, 1251, 681), tol=16)
    assert crop.find(img, "bars") is None  # the default leaves it whole


@pytest.mark.parametrize("name", ["full slide", "panel on a full slide", "diagram to the edges", "screen share", "dark code", "all black"])
def test_left_whole(name):
    if name == "full slide":
        img = slide()
    elif name == "panel on a full slide":
        img = slide(lines=0, title="Playbooks overview")
        d = ImageDraw.Draw(img)
        d.rectangle((300, 150, 1100, 600), outline="#c000c0", width=4)
        d.text((340, 200), "A playbook is a sequence of steps", fill="black", font=SMALL)
    elif name == "diagram to the edges":
        img = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(img)
        for x in range(0, W, 320):
            d.rectangle((x, 200, x + 300, 520), outline="black", width=4)
            d.text((x + 20, 340), f"Stage {x // 320 + 1}", fill="black", font=SMALL)
        d.line((0, 100, W, 100), fill="black", width=4)
    elif name == "screen share":
        img = Image.new("RGB", (W, H), "#f3f3f3")
        d = ImageDraw.Draw(img)
        for i in range(25):
            d.text((20, 20 + i * 27), f"file_{i}.py", fill="black", font=SMALL)
        d.rectangle((300, 40, 1240, 680), fill="white", outline="#888", width=2)
        for i in range(20):
            d.text((330, 60 + i * 30), f"def step_{i}(x): return x * {i}", fill="#333", font=SMALL)
    elif name == "dark code":
        img = Image.new("RGB", (W, H), "#1e1e1e")
        d = ImageDraw.Draw(img)
        for i in range(10):
            d.text((60, 60 + i * 60), f"const value{i} = compute({i});", fill="#9cdcfe", font=SMALL)
    else:
        img = Image.new("RGB", (W, H), "black")
    assert crop.find(img, "slide") is None


def test_save_writes_crop_or_copy(tmp_path: Path):
    src = tmp_path / "in.jpg"
    img = Image.new("RGB", (W, H), "black")
    img.paste(slide(W, 540), (0, 90))
    img.save(src)
    assert crop.save(src, tmp_path / "a.jpg", "bars") == "bars"
    assert Image.open(tmp_path / "a.jpg").height < 560
    assert crop.save(src, tmp_path / "b.jpg", "off") is None
    assert (tmp_path / "b.jpg").read_bytes() == src.read_bytes()
