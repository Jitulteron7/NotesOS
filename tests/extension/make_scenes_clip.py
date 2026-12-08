"""A test lesson for capture on change (scenes.js), drawn frame by frame:

     0–8  slide A, with the presenter's webcam box moving in the corner
     8–10 slide B, shown for only 2 s (must be caught)
    10–11 crossfade to slide C (nothing may be taken mid-fade)
    11–19 slide C; at 15 s one more bullet appears (must be caught)
    19–23 a code page scrolling (nothing taken mid-scroll)
    23–27 the code page, still (one sharp screenshot)
    27–   a talking head that never sits still (backup screenshots only), to 2:10

    .venv/bin/python tests/extension/make_scenes_clip.py /tmp/notesos-site/scenes.webm

VP9, because the Chrome for Testing build used by the browser tests can't play H.264.
"""

from __future__ import annotations

import math
import random
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

W, H, FPS, LENGTH = 1280, 720, 25, 130  # over 2 minutes, so the extension treats it as a lesson
FONT = ImageFont.load_default(size=44)
SMALL = ImageFont.load_default(size=28)
rnd = random.Random(3)


def slide(title: str, bullets: list[str], color: str) -> Image.Image:
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 110), fill=color)
    d.text((60, 30), title, fill="white", font=FONT)
    for i, b in enumerate(bullets):
        d.ellipse((70, 178 + 80 * i, 90, 198 + 80 * i), fill=color)
        d.text((120, 165 + 80 * i), b, fill="black", font=FONT)
    return img


A = slide("Why tests come first", ["Red: write a failing test", "Green: make it pass", "Refactor with confidence"], "#1a73e8")
B = slide("A two-second slide", ["Shown only briefly", "Still has to be caught"], "#d93025")
C1 = slide("Small commits", ["One change at a time", "Each one tested"], "#188038")
C2 = slide("Small commits", ["One change at a time", "Each one tested", "If it breaks, you know why"], "#188038")


def code_page() -> Image.Image:
    img = Image.new("RGB", (W, H * 3), "#1e1e1e")
    d = ImageDraw.Draw(img)
    for i in range(H * 3 // 40):
        indent = (i % 5) * 40
        d.text((40, 10 + 40 * i), f"{i + 1:>3}", fill="#858585", font=SMALL)
        d.text((120 + indent, 10 + 40 * i), f"def step_{i}(x): return transform(x, {i})", fill="#9cdcfe" if i % 3 else "#ce9178", font=SMALL)
    return img


CODE = code_page()


def webcam(img: Image.Image, t: float) -> Image.Image:
    img = img.copy()
    d = ImageDraw.Draw(img)
    x0, y0 = W - 300, H - 220
    d.rectangle((x0, y0, W - 20, H - 20), fill="#555")
    cx = x0 + 140 + 30 * math.sin(t * 2.1)
    cy = y0 + 100 + 12 * math.sin(t * 3.3)
    d.ellipse((cx - 55, cy - 70, cx + 55, cy + 70), fill="#e0b090")
    return img


def talking_head(t: float) -> Image.Image:
    img = Image.new("RGB", (W, H), "#6b7d8f")
    d = ImageDraw.Draw(img)
    cx = W / 2 + 90 * math.sin(t * 1.7) + 40 * math.sin(t * 4.1)
    cy = H / 2 + 30 * math.sin(t * 2.3)
    d.ellipse((cx - 170, cy - 220, cx + 170, cy + 220), fill="#e0b090")
    d.rectangle((cx - 300, cy + 200, cx + 300, H), fill="#2b2b2b")
    m = 20 + 25 * abs(math.sin(t * 9))
    d.ellipse((cx - 60, cy + 70, cx + 60, cy + 70 + m), fill="#7a2e2e")
    for _ in range(40):  # sensor noise
        x, y = rnd.randrange(W), rnd.randrange(H)
        d.rectangle((x, y, x + 8, y + 8), fill="#808080")
    return img


def frame(t: float) -> Image.Image:
    if t < 8:
        return webcam(A, t)
    if t < 10:
        return B
    if t < 11:
        return Image.blend(B, C1, t - 10)
    if t < 19:
        return C1 if t < 15 else C2
    if t < 27:
        y = int(min(t - 19, 4) * 300)  # 300 px a second for 4 s, then still
        return CODE.crop((0, y, W, y + H))
    return talking_head(t)


def main(out: str) -> None:
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
         "-i", "-", "-c:v", "libvpx-vp9", "-b:v", "2M", "-g", str(FPS), "-deadline", "realtime", "-cpu-used", "8", "-pix_fmt", "yuv420p", out],
        stdin=subprocess.PIPE,
    )
    assert ff.stdin
    for n in range(LENGTH * FPS):
        ff.stdin.write(frame(n / FPS).convert("RGB").tobytes())
    ff.stdin.close()
    if ff.wait():
        sys.exit("ffmpeg failed")
    print(out)


if __name__ == "__main__":
    main(sys.argv[1])
