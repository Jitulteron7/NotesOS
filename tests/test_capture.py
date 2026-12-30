"""Checks for the captured-lesson path that don't call Claude.

Run with `.venv/bin/python -m pytest tests` or `.venv/bin/python tests/test_capture.py`.
"""

from __future__ import annotations

import json
import random
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from notesos.config import Config  # noqa: E402
from notesos.frames import find_frames  # noqa: E402
from notesos.ingest import Source, capture_job_id, load_capture  # noqa: E402
from notesos.transcribe import transcribe  # noqa: E402


def _slide(path: Path, label: str) -> None:
    """A detailed, slide-like image whose look depends on the label."""
    rnd = random.Random(label)
    img = Image.new("RGB", (640, 360), "white")
    d = ImageDraw.Draw(img)
    for _ in range(12):  # blocks of "text" in different places for each label
        x, y = rnd.randrange(0, 480), rnd.randrange(0, 320)
        for i in range(4):
            d.line([(x, y + i * 8), (x + rnd.randrange(40, 160), y + i * 8)], fill="black", width=3)
    img.save(path, "JPEG")


def _job(tmp: Path, shots: dict[float, str], captions: list[dict]) -> tuple[Source, Path]:
    job = tmp / "cap-test"
    raw = job / "frames_raw"
    raw.mkdir(parents=True)
    for t, label in shots.items():
        _slide(raw / f"t{int(t * 1000):09d}.jpg", label)
    (job / "captions.json").write_text(json.dumps(captions))
    (job / "source.json").write_text(json.dumps({
        "job_id": "cap-test", "title": "Lesson 1", "video_path": None, "duration": 0,
        "url": "https://example.com/lesson/1", "kind": "capture", "site": "Example", "course": "Course",
    }))
    return load_capture(job), job


def test_gap_splits_group_and_repeat_is_dropped():
    cfg = Config()
    # Slide A from 0-20s, skipped part 20-60s, slide A again 60-72s, slide B 72-96s.
    shots = {t: "A" for t in range(0, 21, 4)}
    shots |= {t: "A" for t in range(60, 72, 4)}
    shots |= {t: "B" for t in range(72, 97, 4)}
    with tempfile.TemporaryDirectory() as d:
        src, job = _job(Path(d), shots, [{"start": 0, "end": 2, "text": "hi"}])
        frames = find_frames(src, cfg, job)
    starts = [f["start"] for f in frames]
    assert starts == [0, 72], starts  # A after the gap is the same slide: not repeated
    assert frames[0]["on_screen"] == 24  # 0..20 + one interval, the gap is not counted
    assert frames[1]["on_screen"] == 28


def test_captions_dedupe_and_sort():
    caps = [
        {"start": 10, "end": 12, "text": "second line"},
        {"start": 0, "end": 3, "text": "first   line"},
        {"start": 10.02, "end": 12, "text": "second line"},  # sent again after a rewatch
        {"start": 20, "end": 21, "text": "  "},
    ]
    with tempfile.TemporaryDirectory() as d:
        src, job = _job(Path(d), {}, caps)
        segs = transcribe(src, Config(), job)
    assert [s["text"] for s in segs] == ["first line", "second line"], segs


def test_no_captions_is_a_clear_error():
    with tempfile.TemporaryDirectory() as d:
        src, job = _job(Path(d), {}, [])
        try:
            transcribe(src, Config(), job)
        except RuntimeError as e:
            assert "No captions" in str(e)
        else:
            raise AssertionError("expected an error")


def test_job_id_is_stable_per_page():
    assert capture_job_id("https://x/lesson/1") == capture_job_id("https://x/lesson/1")
    assert capture_job_id("https://x/lesson/1") != capture_job_id("https://x/lesson/2")
    assert capture_job_id("https://x/lesson/1").startswith("cap-")


def test_old_source_json_still_loads():
    old = {"job_id": "file-1", "title": "t", "video_path": "/v.mp4", "duration": 1.0}
    assert Source(**old).kind == "video"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok  {name}")


def _wav(path: Path, seconds: float) -> None:
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))


class _FakeWhisper:
    """Returns prepared segments per audio piece, in the order pieces are transcribed."""

    def __init__(self, per_piece):
        self.per_piece = list(per_piece)

    def transcribe(self, samples, **_):
        from types import SimpleNamespace as N

        return [N(start=a, end=b, text=t) for a, b, t in self.per_piece.pop(0)], N(language="en")


def test_recorded_audio_times_map_to_the_video(monkeypatch):
    from notesos import transcribe as tr

    with tempfile.TemporaryDirectory() as d:
        src, job = _job(Path(d), {}, [])
        audio = job / "audio"
        audio.mkdir()
        # Piece A: video 0-10 s at normal speed. Piece B: from 5 s at 2x, 5 s of audio = video 5-15 s.
        for name, t, rate, secs in [("a000000000", 0, 1.0, 10), ("a000005000", 5, 2.0, 5)]:
            (audio / f"{name}.webm").write_bytes(b"x")
            (audio / f"{name}.json").write_text(json.dumps({"t": t, "rate": rate}))
            _wav(audio / f"{name}.wav", secs)  # decoded copy already there: no ffmpeg needed
        monkeypatch.setattr(tr, "_model", lambda cfg: _FakeWhisper([
            [(1, 3, "first"), (6, 8, "second")],
            [(0, 1, "rewatched part"), (3, 4, "third")],  # 5-7 s is already covered by piece A
        ]))
        segs = transcribe(src, Config(), job)
        assert [(s["start"], s["end"], s["text"]) for s in segs] == [
            (1, 3, "first"), (6, 8, "second"), (11, 13, "third")]


def test_captions_win_over_recorded_audio(monkeypatch):
    from notesos import transcribe as tr

    with tempfile.TemporaryDirectory() as d:
        src, job = _job(Path(d), {}, [{"start": 0, "end": 2, "text": "from captions"}])
        (job / "audio").mkdir()
        (job / "audio" / "a000000000.webm").write_bytes(b"x")
        monkeypatch.setattr(tr, "_model", lambda cfg: (_ for _ in ()).throw(AssertionError("Whisper not needed")))
        assert [s["text"] for s in transcribe(src, Config(), job)] == ["from captions"]


def test_screenshot_settings_rebuild_frames_style_does_not(monkeypatch):
    """Changing crop or screenshots rebuilds frames.json. Changing only the note style keeps it
    and writes new section notes, because those are cached by what the Claude call sends."""
    from notesos import crop, llm, pipeline

    modes = []
    real_save = crop.save

    def spy(src, dest, mode):
        modes.append(mode)
        return real_save(src, dest, mode)

    monkeypatch.setattr(crop, "save", spy)
    calls = []

    def fake_call(client, cfg, system, content, model, **kw):
        calls.append(cfg.style)
        overview = {"tldr": "Sum.", "key_takeaways": ["t"], "glossary": [], "review_questions": []}
        data = {"title": "Section", "notes_markdown": "Notes.", "key_points": ["a"], "frames": []}
        if model is llm.LessonNotes:
            data.update(lesson_title="Lesson", **overview)
        elif model is llm.Overview:
            data = {"title": "Lesson", **overview}
        return model.model_validate(data)

    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setattr(llm, "make_client", lambda cfg: None)

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        shots = {float(t): "A" for t in range(0, 21, 4)}
        _src, job = _job(tmp, shots, [{"start": 0, "end": 4, "text": "hello there"}])
        cfg = Config()
        cfg.output_dir = tmp / "notes"
        cfg.jobs_dir = tmp
        cfg.smart_ranking = False  # skips tesseract
        cfg.cost_warn_usd = 0

        pipeline.run_captured(job, cfg, confirm=lambda plan: True)
        assert modes and calls == ["study"]
        cropped = len(modes)

        cfg.style = "cheatsheet"
        pipeline.run_captured(job, cfg, confirm=lambda plan: True)
        assert len(modes) == cropped  # frames.json reused
        assert calls == ["study", "cheatsheet"]  # the section notes were written again

        cfg.crop = "off"
        pipeline.run_captured(job, cfg, confirm=lambda plan: True)
        assert len(modes) > cropped and modes[-1] == "off"

        cfg.screenshots = "off"
        pipeline.run_captured(job, cfg, confirm=lambda plan: True)
        assert json.loads((job / "frames.json").read_text()) == []
        assert calls[-1] == "cheatsheet"
