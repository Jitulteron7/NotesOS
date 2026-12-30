"""The cost screen before Claude writes the notes (notesos/ask.py), without Claude."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesos import llm
from notesos.approval import Approval
from notesos.ask import cost_screen, describe
from notesos.chunk import make_sections
from notesos.config import Config
from notesos.ingest import Source


def _answers(*replies):
    it = iter(replies)
    return lambda prompt: next(it)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return Config(jobs_dir=tmp_path / "jobs", model="claude-sonnet-5-5", cost_warn_usd=5)


def test_screen_describes_the_plan(cfg):
    plan = llm.cost_plan(10, 7, cfg)
    lines = describe(plan)
    assert lines[0] == "7 sections to write · 3 already done · then the summary"
    assert "claude-sonnet-5-5" in lines[1] and "a guess" in lines[1] and plan.low < plan.high
    cfg.provider = "vertex"
    assert "Vertex AI bills separately" in describe(llm.cost_plan(10, 7, cfg))[1]


def test_enter_starts_and_n_cancels(cfg):
    plan = llm.cost_plan(4, 4, cfg)
    out = []
    assert cost_screen(plan, cfg, ask=_answers(""), say=out.append, batch_ready=lambda: False) is True
    assert not any("batch" in line for line in out)  # no Anthropic key: no batch choice
    assert cost_screen(plan, cfg, ask=_answers("n"), say=out.append, batch_ready=lambda: False) is False


def test_over_the_limit_needs_a_yes(cfg):
    cfg.cost_warn_usd = 0.01
    plan = llm.cost_plan(4, 4, cfg)
    out = []
    assert cost_screen(plan, cfg, ask=_answers("", "y"), say=out.append, batch_ready=lambda: False) is True
    assert any("over your $0.01 limit" in line for line in out)


def test_batch_and_model_choices(cfg):
    plan = llm.cost_plan(4, 4, cfg)
    assert cost_screen(plan, cfg, ask=_answers("b"), say=lambda s: None, batch_ready=lambda: True) == {"batch": True}
    out = []
    choice = cost_screen(plan, cfg, ask=_answers("m", "1"), say=out.append, batch_ready=lambda: False)
    assert choice == {"model": "claude-opus-5-5"}
    menu = [line.strip() for line in out if line.strip()[:2] in ("1.", "2.", "3.")]
    assert [m.split()[1] for m in menu] == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
    assert "(current)" in menu[1]
    # Keeping the model (Enter) goes back to the main question.
    assert cost_screen(plan, cfg, ask=_answers("m", "", "n"), say=lambda s: None, batch_ready=lambda: False) is False


def test_rough_plan_guesses_sections_from_length(cfg):
    assert llm.rough_plan(10 * 60, cfg).todo == 1  # up to 12 minutes: one call
    assert llm.rough_plan(80 * 60, cfg).todo == 10


def test_changing_the_model_rewrites_the_plan(cfg, tmp_path, monkeypatch):
    used, shown = [], []

    def fake_call(client, c, system, content, model, **kw):
        used.append(c.model)
        return model.model_validate({"title": "S", "notes_markdown": "N.", "key_points": ["a"], "frames": []})

    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setattr(llm, "make_client", lambda c: None)
    cfg.screenshots = "off"
    src = Source(job_id="x", title="L", video_path=None, duration=1200)
    segments = [{"start": t, "end": t + 10, "text": f"w {t}"} for t in range(0, 1200, 10)]
    sections = make_sections(src, segments, cfg)
    replies = iter([{"model": "claude-opus-5-5"}, True])

    def confirm(plan):
        shown.append(plan.model)
        return next(replies)

    llm.write_sections(src, sections, [], cfg, tmp_path / "job", Approval(confirm))
    assert shown == ["claude-sonnet-5-5", "claude-opus-5-5"]  # shown again with the new price
    assert set(used) == {"claude-opus-5-5"} and len(used) == len(sections)


def test_cancel_stops_before_any_call(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "_call", lambda *a, **k: pytest.fail("Claude was called"))
    src = Source(job_id="x", title="L", video_path=None, duration=1200)
    segments = [{"start": t, "end": t + 10, "text": f"w {t}"} for t in range(0, 1200, 10)]
    cfg.screenshots = "off"
    with pytest.raises(llm.NotesError, match="nothing was spent"):
        llm.write_sections(src, make_sections(src, segments, cfg), [], cfg, tmp_path / "job", Approval(lambda p: False))
