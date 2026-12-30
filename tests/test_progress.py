"""Progress output (notesos/progress.py) and stopping with Ctrl-C, without Claude."""

from __future__ import annotations

import io
import threading
from pathlib import Path

import pytest

from conftest import yes
from notesos import llm, progress
from notesos.chunk import make_sections
from notesos.config import Config
from notesos.ingest import Source
from notesos.util import log


def test_plain_output_keeps_simple_lines(capsys):
    log("Job folder: x")
    with progress.task("Transcribing", total=100, unit="s") as t:
        t.update(40)
        t.update(60, note="transcribed up to 1 min")
        t.finish("Transcribed with Whisper")
    with progress.task("Saving screenshots", total=3) as t:
        t.advance()  # no note: nothing printed
    assert capsys.readouterr().out.splitlines() == [
        "• Job folder: x", "• Transcribing", "•   transcribed up to 1 min", "• Transcribed with Whisper",
        "• Saving screenshots",
    ]


def test_live_output_ticks_off_steps(monkeypatch):
    from rich.console import Console

    out = io.StringIO()
    real_init = progress.Live.__init__

    def init(self):
        real_init(self)
        self.console = Console(file=out, force_terminal=False, width=100)
        self.bars.live.console = self.console

    monkeypatch.setattr(progress.Live, "__init__", init)
    with progress.live(enabled=True):
        assert progress.is_live()
        log("“A lecture” (12:00)")
        with progress.task("Writing notes", total=2) as t:
            t.advance(note="section 1/2 done")  # milestones are for plain output only
            t.advance()
            t.finish("Wrote notes for 2 section(s)")
        with pytest.raises(ValueError), progress.task("Failing step"):
            raise ValueError
    assert not progress.is_live()
    text = out.getvalue()
    assert "• “A lecture” (12:00)" in text and "✓ Wrote notes for 2 section(s)" in text
    assert "section 1/2 done" not in text and "✓ Failing step" not in text


def test_ctrl_c_keeps_running_sections_and_starts_no_more(tmp_path: Path, monkeypatch):
    cfg = Config(screenshots="off", max_workers=1, cost_warn_usd=0)
    src = Source(job_id="cap-1", title="L", video_path=None, duration=2400, kind="capture")
    segments = [{"start": t, "end": t + 10, "text": f"words at {t}"} for t in range(0, 2400, 10)]
    sections = make_sections(src, segments, cfg)
    assert len(sections) > 3
    release, calls = threading.Event(), []

    def fake_call(client, cfg, system, content, model, **kw):
        calls.append(1)
        release.wait(5)
        return model.model_validate({"title": "S", "notes_markdown": "N.", "key_points": ["a"], "frames": []})

    def interrupted(futures):
        release.set()
        raise KeyboardInterrupt
        yield  # a generator, like as_completed

    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setattr(llm, "make_client", lambda cfg: None)
    monkeypatch.setattr(llm, "as_completed", interrupted)
    with pytest.raises(KeyboardInterrupt):
        llm.write_sections(src, sections, [], cfg, tmp_path, yes())
    for th in threading.enumerate():
        if th is not threading.current_thread() and th.name.startswith("ThreadPoolExecutor"):
            th.join(5)
    assert len(calls) == 1  # the one already sent finished; the queued ones never started
    assert len(list((tmp_path / "sections").glob("*.json"))) == 1  # and its notes were saved
