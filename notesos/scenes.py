"""Screenshot when the picture changes, instead of every few seconds.

Every half second of video, the picture is shrunk to a 64×36 grey thumbnail and compared with the
one before. From that:

- **change**: more than `change_threshold` of the thumbnail moved at once (a new slide, a cut, a
  scroll). These moments are kept in a timeline so the frame filter knows when each picture
  appeared and when it was replaced.
- **new still content**: pixels that have stayed put for a second and differ from the last
  screenshot (a new slide, the next bullet, a finished line of code). When the picture as a whole
  is settled (no change for two samples in a row: not mid-fade or mid-scroll), that triggers a
  screenshot. "Stayed put" is strict (STILL_PIX), so a slow fade doesn't pass for still. Pixels that keep moving on
  their own (the presenter's webcam box, a talking head) are "busy" and don't count, so they don't
  trigger screenshots. Each burst of movement counts once (a fade over a second is one change,
  like a cut), so a slide changing every few seconds stays usable while a head that moves every
  second or two becomes busy, along with the pixels next to it (the edges of a head that shifts a
  little don't move every time, but they sit next to ones that do).
- **backup**: a screenshot at least every `backup_interval` seconds of video, whatever happens,
  so moving demos are still covered.

The browser extension runs the same rules on the video while you watch (extension/content.js,
`sceneWatch`); this module is the offline version for downloads and YouTube, using ffmpeg.
Keep the two in step.
"""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .progress import task
from .util import write_json

SAMPLE = 0.5  # video seconds between thumbnails
THUMB_W, THUMB_H = 64, 36
PIX = 20  # brightness difference (of 255) that counts as a changed pixel
STILL_PIX = 8  # ...and the most a pixel may vary to count as still
NEW = 0.01  # share of the thumbnail that is new and still: enough for a screenshot
MIN_GAP = 1.5  # video seconds between two screenshots taken on change
JUMP = 3.0  # a bigger step between samples is a seek or a skipped part: start a new span
HEAT_DECAY = 0.95  # per sample: how quickly a pixel's recent local movement is forgotten
BUSY = 2.0  # a pixel that started moving this often lately is busy (about 3 times in 5 seconds)
SPREAD = 2  # ...and so are the pixels this close to it


class Detector:
    """Feed it thumbnails in video order; it says when to take a screenshot and keeps the timeline.

    A span is one stretch of continuous playing: {"start", "end", "changes": [times]}.
    """

    def __init__(self, change: float = 0.10, backup: float = 12.0):
        self.change = change
        self.backup = backup
        self.shot: np.ndarray | None = None  # thumbnail of the last screenshot
        self.since = MIN_GAP  # video seconds played since the last screenshot
        self.spans: list[dict] = []
        self.span: dict | None = None
        self._reset()

    def _reset(self) -> None:
        self.prev: np.ndarray | None = None
        self.prev_t: float | None = None
        self.recent: np.ndarray | None = None  # pixels that weren't still at the previous sample
        self.calm = False  # the previous sample had no change
        self.heat: np.ndarray | None = None  # how often each pixel started moving lately

    def end_span(self) -> None:
        if self.span and self.span["end"] > self.span["start"]:
            self.spans.append(self.span)
        self.span = None
        self._reset()

    def feed(self, t: float, thumb: np.ndarray) -> bool:
        cur = thumb.astype(np.int16).ravel()
        if self.prev_t is not None and not (0 <= t - self.prev_t <= JUMP):
            self.end_span()
        if self.span is None:
            self.span = {"start": round(t, 2), "end": round(t, 2), "changes": []}
        self.span["end"] = round(t, 2)
        if self.prev is None:
            self.prev, self.prev_t = cur, t
            return False

        step = np.abs(cur - self.prev)
        changed = step > PIX
        stirred = step > STILL_PIX
        moved = changed.mean()
        if moved > self.change:
            self.span["changes"].append(round((t + self.prev_t) / 2, 2))
        self.since += t - self.prev_t
        calm = moved <= self.change
        settled = calm and self.calm
        self.calm = calm
        if self.heat is None:
            self.heat = np.zeros(cur.shape)
        self.heat *= HEAT_DECAY
        self.heat += changed if self.recent is None else changed & ~self.recent  # a new burst of movement
        had_recent = self.recent is not None
        if self.shot is None:
            new = 1.0
        elif had_recent:
            still = ~stirred & ~self.recent & (_spread(self.heat) < BUSY)
            new = (still & (np.abs(cur - self.shot) > PIX)).mean()
        else:
            new = 0.0
        self.recent = stirred
        self.prev, self.prev_t = cur, t
        return (settled and had_recent and new > NEW and self.since >= MIN_GAP) or self.since >= self.backup

    def taken(self, thumb: np.ndarray) -> None:
        self.shot = thumb.astype(np.int16).ravel()
        self.since = 0.0

    def finish(self) -> list[dict]:
        self.end_span()
        return self.spans


def _spread(heat: np.ndarray) -> np.ndarray:
    """Each pixel takes the highest value within SPREAD pixels of it."""
    a = np.pad(heat.reshape(THUMB_H, THUMB_W), SPREAD, mode="edge")
    k = 2 * SPREAD + 1
    a = np.max([a[:, i:i + THUMB_W] for i in range(k)], axis=0)
    a = np.max([a[i:i + THUMB_H, :] for i in range(k)], axis=0)
    return a.ravel()


def extract(video: Path, out_dir: Path, scenes_path: Path, change: float, backup: float,
            duration: float | None = None) -> int:
    """Offline version: find the moments with ffmpeg, then save full-size frames at those times
    as t<milliseconds>.jpg, like the extension's, and the timeline to scenes_path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in [*out_dir.glob("f*.jpg"), *out_dir.glob("t*.jpg"), *out_dir.glob(".done*")]:
        old.unlink()
    det = Detector(change, backup)
    times: list[float] = []
    size = THUMB_W * THUMB_H
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(video), "-an",
         "-vf", f"fps={1 / SAMPLE:g},scale={THUMB_W}:{THUMB_H}:flags=area,format=gray",
         "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE,
    )
    assert proc.stdout
    k = 0
    with task("Finding slide and screen changes", total=duration, unit="s") as bar:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            thumb = np.frombuffer(buf, dtype=np.uint8)
            t = k * SAMPLE
            if det.feed(t, thumb):
                det.taken(thumb)
                times.append(t)
            k += 1
            if k % 20 == 0:
                bar.update(t)
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg could not read {video.name}")
        bar.finish(f"Found {len(times)} moments the picture changes")
    spans = det.finish()

    def grab(t: float) -> None:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
             "-vf", "scale='min(1920,iw)':-2", "-q:v", "2", str(out_dir / f"t{round(t * 1000):09d}.jpg")],
            check=True, capture_output=True,
        )

    with task("Saving screenshots", total=len(times)) as bar, ThreadPoolExecutor(4) as pool:
        for _ in pool.map(grab, times):
            bar.advance()
        bar.finish(f"Saved {len(times)} screenshots")
    write_json(scenes_path, [{"id": f"offline-{i}", **s} for i, s in enumerate(spans)])
    (out_dir / ".done-scenes").touch()
    return len(times)
