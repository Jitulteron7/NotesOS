"""Cost controls, without Claude: run with `.venv/bin/python -m pytest tests`."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from notesos import llm, usage
from notesos.chunk import make_sections
from notesos.config import Config
from notesos.frames import _collapse_builds
from notesos.ingest import Source


def _segments(minutes: float) -> list[dict]:
    return [{"start": t, "end": t + 10, "text": f"words at {t}"} for t in range(0, int(minutes * 60), 10)]


def _src(minutes: float, kind: str = "capture") -> Source:
    return Source(job_id="cap-000000000001", title="A lesson", video_path=None, duration=minutes * 60, kind=kind)


class RecordingConfig(Config):
    calls: list = []


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch):
    c = RecordingConfig()
    c.jobs_dir = tmp_path / "jobs"
    c.screenshots = "off"

    def fake_call(client, cfg, system, content, model, **kw):
        c.calls.append((model.__name__, kw.get("kind")))
        data = {"title": "Section", "notes_markdown": "Notes.", "key_points": ["a"], "frames": []}
        overview = {"tldr": "Sum.", "key_takeaways": ["t"], "glossary": [], "review_questions": []}
        if model is llm.LessonNotes:
            data.update(lesson_title="Lesson", **overview)
        elif model is llm.Overview:
            data = {"title": "Lesson", **overview}
        return model.model_validate(data)

    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setattr(llm, "make_client", lambda cfg: None)
    return c


def _notes(minutes: float, cfg: Config, job: Path) -> dict:
    src = _src(minutes)
    sections = make_sections(src, _segments(minutes), cfg)
    notes = llm.write_sections(src, sections, [], cfg, job)
    return llm.write_overview(src, notes, cfg, job)


# ---------- Phase 0: usage log ----------

def test_usage_is_logged_and_priced(tmp_path):
    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                return SimpleNamespace(
                    stop_reason="end_turn",
                    usage=SimpleNamespace(input_tokens=10_000, output_tokens=2_000, cache_read_input_tokens=0,
                                          cache_creation_input_tokens=0),
                    content=[SimpleNamespace(type="text", text=json.dumps(
                        {"title": "t", "tldr": "s", "key_takeaways": [], "glossary": [], "review_questions": []}))])

    c = Config()
    c.provider = "vertex"
    llm._call(Client(), c, "sys", [{"type": "text", "text": "hi"}], llm.Overview, log_dir=tmp_path, kind="overview")
    rows = usage.read(tmp_path)
    assert len(rows) == 1 and rows[0]["kind"] == "overview"
    assert rows[0]["usd"] == pytest.approx((10_000 * 2 + 2_000 * 10) / 1e6)  # Sonnet 5.5: $2 in / $10 out
    assert "1 call" in usage.summary(rows) and "$0.04" in usage.summary(rows)
    assert usage.cost("some-new-model", 1, 1) is None
    assert usage.cost("some-new-model", 1_000_000, 0, prices={"some-new-model": [3, 9]}) == 3


def test_over_the_cost_limit_asks_first(cfg, tmp_path):
    cfg.cost_warn_usd = 0.10  # three sections at the default estimate is more than this
    src = _src(20)
    sections = make_sections(src, _segments(20), cfg)
    with pytest.raises(llm.NotesError, match="cost limit"):
        llm.write_sections(src, sections, [], cfg, tmp_path / "job", confirm=lambda msg: False)
    assert cfg.calls == []
    llm.write_sections(src, sections, [], cfg, tmp_path / "job", confirm=lambda msg: True)
    assert len(cfg.calls) == 3


# ---------- Phase 1: only changed sections are rewritten ----------

def test_capturing_more_rewrites_only_the_last_section(cfg, tmp_path):
    job = tmp_path / "job"
    _notes(20, cfg, job)  # 0-8, 8-16, 16-20
    assert cfg.calls.count(("SectionNotes", "section")) == 3 and cfg.calls.count(("Overview", "overview")) == 1

    cfg.calls.clear()
    _notes(20, cfg, job)  # nothing new
    assert cfg.calls == []

    cfg.calls.clear()
    _notes(23, cfg, job)  # watched 3 more minutes: only 16-23 changed, so 1 section + the overview
    assert cfg.calls == [("SectionNotes", "section"), ("Overview", "overview")]
    assert len(list((job / "sections").glob("*.json"))) == 3  # the replaced section's notes are gone


def test_changed_settings_rewrite_everything(cfg, tmp_path):
    job = tmp_path / "job"
    _notes(20, cfg, job)
    cfg.calls.clear()
    cfg.style = "cheatsheet"
    _notes(20, cfg, job)
    assert cfg.calls.count(("SectionNotes", "section")) == 3


# ---------- Phase 3: one call for short lessons ----------

def test_short_lesson_is_one_call(cfg, tmp_path):
    overview = _notes(10, cfg, tmp_path / "job")
    assert cfg.calls == [("LessonNotes", "lesson")]
    assert overview["title"] == "Lesson" and overview["tldr"] == "Sum."
    section = json.loads(next((tmp_path / "job" / "sections").glob("*.json")).read_text())
    assert section["title"] == "Section" and "tldr" not in section  # section fields stay separate


# ---------- Phase 4: section sizes ----------

@pytest.mark.parametrize("minutes, kind, expected", [
    (11.98, "capture", 1),
    (12.0, "youtube", 1),
    (12.1, "youtube", 2),
    (16.5, "capture", 2),   # 0-8, then 8-16.5 (the 30 s tail joins it)
    (19.0, "capture", 3),   # 0-8, 8-16, 16-19
    (30.0, "youtube", 4),
])
def test_section_boundaries(minutes, kind, expected):
    secs = make_sections(_src(minutes, kind), _segments(minutes), Config())
    assert len(secs) == expected
    assert sum(len(s["segments"]) for s in secs) == len(_segments(minutes))


# ---------- Phase 5: slides that build up ----------

def _slide(path: Path, lines: int, title: str = "Title") -> str:
    img = Image.new("RGB", (640, 360), "white")
    d = ImageDraw.Draw(img)
    d.text((40, 30), title * 3, fill="black")
    for i in range(lines):
        d.rectangle((40, 80 + i * 50, 560, 100 + i * 50), outline="black", width=2)
        d.text((50, 84 + i * 50), f"bullet point number {i} " * 2, fill="black")
    img.save(path)
    return str(path)


def _cand(fid: str, path: str, start: float) -> dict:
    return {"id": fid, "path": path, "time": start, "start": start, "end": start + 20,
            "on_screen": 20, "detail": 10.0, "score": 1.0}


def test_progressive_slide_keeps_only_its_final_state(tmp_path):
    cfg = Config()
    frames = [
        _cand("f00000", _slide(tmp_path / "a.png", 1), 0),
        _cand("f00020", _slide(tmp_path / "b.png", 2), 20),
        _cand("f00040", _slide(tmp_path / "c.png", 4), 40),
        _cand("f00060", _slide(tmp_path / "d.png", 2, title="Other"), 60),  # a different slide
    ]
    kept = _collapse_builds(frames, cfg)
    assert [f["id"] for f in kept] == ["f00040", "f00060"]
    assert kept[0]["start"] == 0 and kept[0]["on_screen"] == 60  # takes over the first step's start


def test_slides_shown_apart_are_not_merged(tmp_path):
    frames = [_cand("f00000", _slide(tmp_path / "a.png", 1), 0),
              _cand("f00100", _slide(tmp_path / "b.png", 3), 100)]
    assert len(_collapse_builds(frames, Config())) == 2


# ---------- Phase 7: batch ----------

class _FakeBatches:
    """Anthropic's Message Batches, in memory: every request succeeds unless its id is in `fail`."""

    def __init__(self, fail=()):
        self.created, self.fail, self.polls = [], set(fail), 0

    def create(self, requests):
        self.created.append(requests)
        self.requests = requests
        return SimpleNamespace(id="msgbatch_1", processing_status="in_progress")

    def retrieve(self, batch_id):
        self.polls += 1
        status = "ended" if self.polls > 1 else "in_progress"
        return SimpleNamespace(processing_status=status, request_counts=SimpleNamespace(
            succeeded=0, errored=0, canceled=0, expired=0, processing=len(self.requests)))

    def results(self, batch_id):
        for r in self.requests:
            cid = r["custom_id"]
            if cid in self.fail:
                yield SimpleNamespace(custom_id=cid, result=SimpleNamespace(type="errored"))
                continue
            body = {"title": "Batched", "notes_markdown": "N", "key_points": ["k"], "frames": []}
            msg = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(body))],
                                  usage={"input_tokens": 10_000, "output_tokens": 2_000})
            yield SimpleNamespace(custom_id=cid, result=SimpleNamespace(type="succeeded", message=msg))


def _batch_env(cfg, monkeypatch, fail=()):
    from notesos import batch

    fake = _FakeBatches(fail)
    monkeypatch.setattr(batch, "make_batch_client", lambda: SimpleNamespace(messages=SimpleNamespace(batches=fake)))
    cfg.batch, cfg.batch_poll_seconds = True, 0
    return fake


def test_batch_writes_sections_at_half_price(cfg, tmp_path, monkeypatch):
    fake = _batch_env(cfg, monkeypatch)
    job = tmp_path / "job"
    src = _src(20)
    notes = llm.write_sections(src, make_sections(src, _segments(20), cfg), [], cfg, job)
    assert [n["title"] for n in notes] == ["Batched"] * 3
    assert len(fake.created) == 1 and len(fake.requests) == 3
    assert "fallbacks" not in fake.requests[0]["params"]  # not allowed in batches
    assert cfg.calls == []  # no normal-price calls
    rows = usage.read(job)
    assert len(rows) == 3 and all(r["batch"] for r in rows)
    assert rows[0]["usd"] == pytest.approx((10_000 * 2 + 2_000 * 10) / 1e6 / 2)
    assert not (job / "batch.json").exists()


def test_batch_is_resumed_not_sent_again(cfg, tmp_path, monkeypatch):
    fake = _batch_env(cfg, monkeypatch)
    job = tmp_path / "job"
    src = _src(20)
    sections = make_sections(src, _segments(20), cfg)
    keys = [llm._request_key(cfg, llm.SYSTEM, llm._section_content(src, s, [], cfg), llm.SectionNotes)
            for s in sections]
    job.mkdir()
    (job / "batch.json").write_text(json.dumps({"id": "msgbatch_1", "ids": sorted(keys)}))
    fake.requests = [{"custom_id": k} for k in keys]  # the batch sent before the stop
    llm.write_sections(src, sections, [], cfg, job)
    assert fake.created == []


def test_failed_batch_sections_fall_back_to_normal_calls(cfg, tmp_path, monkeypatch):
    src = _src(20)
    sections = make_sections(src, _segments(20), cfg)
    first = llm._request_key(cfg, llm.SYSTEM, llm._section_content(src, sections[0], [], cfg), llm.SectionNotes)
    _batch_env(cfg, monkeypatch, fail={first})
    notes = llm.write_sections(src, sections, [], cfg, tmp_path / "job")
    assert cfg.calls == [("SectionNotes", "section")]  # only the failed one, at the normal price
    assert [n["title"] for n in notes] == ["Section", "Batched", "Batched"]


def test_batch_without_anthropic_key_says_how_to_fix(cfg, tmp_path, monkeypatch):
    from notesos import batch  # noqa: F401

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_PROFILE", "notesos-test-no-such-profile")
    monkeypatch.setenv("HOME", str(tmp_path))  # no saved `ant auth login`
    cfg.batch = True
    src = _src(10)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        llm.write_sections(src, make_sections(src, _segments(10), cfg), [], cfg, tmp_path / "job")
