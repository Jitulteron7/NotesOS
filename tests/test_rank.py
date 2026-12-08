"""Smarter ranking of screenshot candidates (notesos/rank.py) and the score threshold."""

from __future__ import annotations

import json
from pathlib import Path

from notesos import frames, rank
from notesos.config import Config


def test_cues():
    seg = [{"start": 10, "end": 14, "text": "As you can see on this slide, the loop repeats"},
           {"start": 30, "end": 33, "text": "So that's how we got here"},
           {"start": 50, "end": 52, "text": "Here's the code for the agent"}]
    assert rank.has_cue(seg, 8, 20)
    assert not rank.has_cue(seg, 25, 40)  # "how we got here" isn't pointing at anything
    assert rank.has_cue(seg, 51, 60)


def test_text_and_cue_outrank_a_face(tmp_path: Path, monkeypatch):
    cands = [
        {"id": "face", "path": "face.jpg", "start": 0, "end": 30, "on_screen": 30, "detail": 8, "score": 0.52},
        {"id": "slide", "path": "slide.jpg", "start": 30, "end": 45, "on_screen": 15, "detail": 5, "score": 0.29},
    ]
    (tmp_path / "frames.json").write_text(json.dumps(cands))
    monkeypatch.setattr(rank.ocr, "words", lambda p: {"face.jpg": 0, "slide.jpg": 30}[p])
    seg = [{"start": 32, "end": 35, "text": "this diagram shows the loop"}]
    out = {f["id"]: f for f in rank.rescore(cands, seg, Config(), tmp_path)}
    assert out["slide"]["score"] > out["face"]["score"] and out["slide"]["cue"] and not out["face"]["cue"]
    assert json.loads((tmp_path / "frames.json").read_text())[1]["words"] == 30  # counts kept for next time


def test_threshold_keeps_the_best_two():
    fr = [{"id": str(i), "start": i, "time": i, "score": s} for i, s in enumerate([0.3, 1.5, 0.4, 0.9, 1.3])]
    assert [f["id"] for f in frames.frames_for(fr, 0, 10, 8)] == ["0", "1", "2", "3", "4"]
    assert [f["id"] for f in frames.frames_for(fr, 0, 10, 8, min_score=1.2)] == ["1", "4"]
    assert [f["id"] for f in frames.frames_for(fr, 0, 10, 8, min_score=2.0)] == ["1", "4"]  # never fewer than 2
    assert [f["id"] for f in frames.frames_for(fr, 0, 10, 8, min_score=0.8)] == ["1", "3", "4"]
