"""Make clip.mp4 + clip.vtt for tests/extension/page.html from an existing Notes OS job.

    .venv/bin/python tests/extension/make_clip.py jobs/<job-id> OUT_DIR [--minutes 6]
"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path


def ts(sec: float) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("job", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--minutes", type=float, default=6)
    a = p.parse_args()
    src = json.loads((a.job / "source.json").read_text())
    limit = a.minutes * 60
    a.out.mkdir(parents=True, exist_ok=True)
    # No audio: Chromium (unlike Chrome) can't play AAC, and the test needs no sound.
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src["video_path"], "-t", str(limit),
                    "-an", "-c", "copy", "-movflags", "+faststart", str(a.out / "clip.mp4")], check=True)
    cues = [s for s in json.loads((a.job / "transcript.json").read_text()) if s["start"] < limit]
    lines = ["WEBVTT", ""]
    for i, c in enumerate(cues, 1):
        lines += [str(i), f"{ts(c['start'])} --> {ts(min(c['end'], limit))}", c["text"], ""]
    (a.out / "clip.vtt").write_text("\n".join(lines))
    shutil.copy(Path(__file__).with_name("page.html"), a.out / "page.html")
    print(f"{a.out}: clip.mp4, clip.vtt ({len(cues)} cues), page.html")


if __name__ == "__main__":
    main()
