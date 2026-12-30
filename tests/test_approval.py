"""Nothing is paid for without a yes, and a no loses nothing (docs/design/confirm-before-notes-plan.md)."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import pytest
from conftest import allowed
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from notesos import batch, cli, llm, pipeline, usage
from notesos.approval import Approval, NotApproved, SetAside
from notesos.ask import cost_screen, cost_text, describe, time_text
from notesos.config import Config
from notesos.models import NotesError, Reply
from notesos.server import create_app

H = {"X-Notesos-Token": "t"}


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    """Real pipeline, with only the AI's reply faked. `cfg.calls` lists every call that got past the lock."""
    class C(Config):
        calls: list = []

    cfg = C(jobs_dir=tmp_path / "jobs", output_dir=tmp_path / "notes", screenshots="off", smart_ranking=False)

    def fake_ask(client, c, system, content, model, max_tokens):
        cfg.calls.append(model.__name__)
        overview = {"tldr": "S.", "key_takeaways": ["t"], "glossary": [], "review_questions": []}
        data = {"title": "Sec", "notes_markdown": f"Notes {len(cfg.calls)}.", "key_points": ["a"], "frames": []}
        if model is llm.LessonNotes:
            data.update(lesson_title="L", **overview)
        elif model is llm.Overview:
            data = {"title": "L", **overview}
        elif model is llm.ChapterPlans:
            data = {"chapters": [{"title": "All", "first_section": 1, "last_section": 3}]}
        return Reply(model.model_validate(data), usage={"input_tokens": 1000, "output_tokens": 100})

    monkeypatch.setattr(llm, "ask", fake_ask)
    monkeypatch.setattr(llm, "make_client", lambda c: None)
    return cfg


def _capture(cfg: Config, n: int = 1, minutes: float = 20, course: str | None = None) -> Path:
    job = cfg.jobs_dir / f"cap-{n:012d}"
    (job / "frames_raw").mkdir(parents=True, exist_ok=True)
    (job / "source.json").write_text(json.dumps({
        "job_id": job.name, "title": f"Lesson {n}", "video_path": None, "duration": minutes * 60,
        "url": f"https://x.test/{n}", "kind": "capture", "course": course}))
    _captions(job, minutes)
    return job


def _captions(job: Path, minutes: float) -> None:
    (job / "captions.json").write_text(json.dumps(
        [{"start": t, "end": t + 10, "text": f"words at {t}"} for t in range(0, int(minutes * 60), 10)]))


def _snapshot(*folders: Path) -> dict:
    return {str(p): hashlib.sha1(p.read_bytes()).hexdigest() for f in folders for p in sorted(f.rglob("*")) if p.is_file()}


def yes(plan):
    return True


# ---------- The lock ----------

def test_a_call_nobody_approved_is_refused(env, tmp_path):
    for approval in (None, Approval(), allowed(section=1)):
        with pytest.raises(NotesError, match="nobody approved"):
            llm._call(None, env, "s", [], llm.Overview, kind="overview", approval=approval)
    with pytest.raises(NotesError, match="nobody approved"):
        batch.run_batch(tmp_path, [("id", "s", [], llm.SectionNotes)], env, client=object())
    assert env.calls == []


def test_a_yes_covers_only_what_was_shown(env):
    approval = allowed(section=1)
    llm._call(None, env, "s", [], llm.SectionNotes, kind="section", approval=approval)
    with pytest.raises(NotesError):
        llm._call(None, env, "s", [], llm.SectionNotes, kind="section", approval=approval)
    assert len(env.calls) == 1


# ---------- Asking once, for everything ----------

def test_one_question_covers_sections_summary_and_chapters(env):
    env.chapters = "topic"
    job, plans = _capture(env), []
    pipeline.run_captured(job, env, confirm=lambda p: plans.append(p) or env.calls == [])
    assert [p.calls for p in plans] == [{"section": 3, "overview": 1, "chapters": 1}]
    assert env.calls.count("SectionNotes") == 3 and {"Overview", "ChapterPlans"} < set(env.calls)
    row = usage.read(job)[0]
    assert row["seconds"] >= 0 and row["effort"] == "medium"

    # Everything is there: no question, no call.
    env.calls.clear()
    pipeline.run_captured(job, env, confirm=lambda p: pytest.fail("asked again"))
    pipeline.run_captured(job, env)  # not even a way to ask is needed
    assert env.calls == []

    # Only the summary is missing: asks for that alone.
    (job / "overview.json").unlink()
    pipeline.run_captured(job, env, confirm=lambda p: plans.append(p) or True)
    assert plans[-1].calls == {"overview": 1} and env.calls == ["Overview"]
    assert "Left to write: the summary" in describe(plans[-1])[0]


def test_changing_the_model_asks_again_and_changes_the_id(env):
    shown = []

    def confirm(plan):
        shown.append(plan)
        return {"model": "claude-opus-5-5"} if len(shown) == 1 else False

    with pytest.raises(NotApproved):
        pipeline.run_captured(_capture(env), env, confirm=confirm)
    assert [p.model for p in shown] == ["claude-sonnet-5-5", "claude-opus-5-5"] and shown[0].id != shown[1].id
    assert env.calls == []


# ---------- No loses nothing ----------

def _boom(plan):
    raise KeyboardInterrupt


@pytest.mark.parametrize("answer", [lambda p: False, None, _boom])
def test_no_to_a_remake_leaves_everything_as_it_was(env, answer):
    job = _capture(env)
    pipeline.run_captured(job, env, confirm=yes)
    before = _snapshot(job, env.output_dir)
    env.calls.clear()
    with pytest.raises((NotApproved, KeyboardInterrupt)):
        pipeline.run_captured(job, env, redo_notes=True, confirm=answer)
    after = {k: v for k, v in _snapshot(job, env.output_dir).items() if "/.prepared/" not in k}
    assert after == before and env.calls == []


def test_remake_replaces_the_notes_after_a_yes(env):
    job = _capture(env)
    pipeline.run_captured(job, env, confirm=yes)
    with pytest.raises(NotApproved):  # waiting, as in the server...
        pipeline.run_captured(job, env, redo_notes=True)
    assert (job / ".prepared").is_dir()
    env.calls.clear()
    pipeline.run_captured(job, env, redo_notes=True, confirm=yes)  # ...then the yes
    assert len(env.calls) == 4
    assert not [p.name for p in job.iterdir() if p.name.startswith(".")]


def test_a_remake_that_fails_halfway_carries_on(env, monkeypatch):
    job = _capture(env)
    env.max_workers = 1
    pipeline.run_captured(job, env, confirm=yes)
    real, env.calls = llm.ask, []

    def flaky(*a):
        if len(env.calls) == 2:
            raise NotesError("busy")
        return real(*a)

    monkeypatch.setattr(llm, "ask", flaky)
    with pytest.raises(NotesError, match="Some sections failed"):
        pipeline.run_captured(job, env, redo_notes=True, confirm=yes)
    monkeypatch.setattr(llm, "ask", real)
    env.calls.clear()
    plans = []
    pipeline.run_captured(job, env, redo_notes=True, confirm=lambda p: plans.append(p) or True)
    assert plans[0].calls == {"section": 1, "overview": 1}  # the two that were paid for are kept
    assert not (job / ".before-remake").exists()


@pytest.mark.parametrize("answer", [False, True])
def test_fresh_keeps_the_old_job_until_the_yes(env, monkeypatch, answer):
    from notesos import transcribe
    from notesos.ingest import Source, job_id_for

    job = env.jobs_dir / job_id_for("https://youtu.be/abcdefghijk")

    def fake_ingest(source, cfg, job_dir, on_details=None):
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "video.mp4").write_text("new")
        return Source(job_id=job_dir.name, title="V", video_path=str(job_dir / "video.mp4"), duration=300)

    monkeypatch.setattr(pipeline, "ingest", fake_ingest)
    monkeypatch.setattr(transcribe, "transcribe", lambda *a: [{"start": 0, "end": 9, "text": "hi"}])
    job.mkdir(parents=True)
    (job / "video.mp4").write_text("old")
    (job / "usage.jsonl").write_text('{"time": 1, "kind": "section", "usd": 1}\n')
    before = _snapshot(job)
    if answer:
        pipeline.run("https://youtu.be/abcdefghijk", env, fresh=True, confirm=yes)
        assert (job / "video.mp4").read_text() == "new"
        assert len(usage.read(job)) == 2  # what was spent before is still counted
    else:
        with pytest.raises(NotApproved):
            pipeline.run("https://youtu.be/abcdefghijk", env, fresh=True, confirm=lambda p: False)
        assert _snapshot(job) == before


def test_a_run_killed_at_its_question_is_undone_by_the_next(tmp_path):
    (tmp_path / "frames.json").write_text("old")
    SetAside(tmp_path).start(["frames.json", "transcript.json"])
    (tmp_path / "transcript.json").write_text("new")  # killed here
    SetAside(tmp_path)
    assert _snapshot(tmp_path).keys() == {str(tmp_path / "frames.json")}
    assert (tmp_path / "frames.json").read_text() == "old"


# ---------- Cost and time shown ----------

def test_time_comes_from_past_calls(env):
    plan = llm.cost_plan(8, 8, env)
    assert not plan.time_from_history and "rough guess" in describe(plan)[2]
    for s in (10, 30, 32, 34, 900):  # one stuck call doesn't matter
        usage.record(env.jobs_dir / "a", "section", env.model, {"input_tokens": 1}, seconds=s, effort="medium")
    usage.record(env.jobs_dir / "a", "overview", env.model, {"input_tokens": 1}, seconds=20, effort="medium")
    plan = llm.cost_plan(8, 8, env)
    assert plan.time_from_history
    assert plan.secs_low == pytest.approx(0.8 * (2 * 32 + 20))  # 8 sections, 4 at once
    assert not llm.cost_plan(8, 8, env.model_copy(update={"effort": "high"})).time_from_history


def test_words_for_cost_and_time(env):
    def shown(**kw):
        return llm.cost_plan(10, 10, env.model_copy(update=kw))

    assert cost_text(shown(model="ollama:llava")) == "free" and not shown(model="ollama:llava").careful
    unknown = shown(model="openai:not-a-model")
    assert unknown.careful and "no price is known" in describe(unknown)[1]
    assert "at most 24 hours" in time_text(shown(batch=True))
    assert "minute" in time_text(shown()) and "seconds" in time_text(llm.cost_plan(1, 1, env))


def test_unknown_price_needs_a_typed_yes_and_closed_input_is_a_no(env):
    plan = llm.cost_plan(1, 1, env.model_copy(update={"model": "openai:not-a-model"}))
    replies = iter(["", "y"])
    assert cost_screen(plan, env, ask=lambda q: next(replies), say=lambda s: None, batch_ready=lambda: False) is True

    def closed(q):
        raise EOFError

    assert cost_screen(plan, env, ask=closed, say=lambda s: None, batch_ready=lambda: False) is False


# ---------- Batch ----------

def _fake_batch(env, monkeypatch, fail: int):
    from types import SimpleNamespace as N

    class Batches:
        sent = []

        def create(self, requests):
            self.sent.append(requests)
            return N(id="b1")

        def retrieve(self, _):
            return N(processing_status="ended")

        def results(self, _):
            for i, r in enumerate(self.sent[-1]):
                body = {"title": "B", "notes_markdown": "N", "key_points": [], "frames": []}
                yield N(custom_id=r["custom_id"], result=N(type="errored" if i < fail else "succeeded", message=N(
                    stop_reason="end_turn", content=[N(type="text", text=json.dumps(body))], usage={"input_tokens": 1})))

    b = Batches()
    monkeypatch.setattr(batch, "make_batch_client", lambda: N(messages=N(batches=b)))
    env.batch = True
    return b


def test_failed_batch_sections_ask_again_and_the_rest_is_saved(env, monkeypatch):
    b = _fake_batch(env, monkeypatch, fail=1)
    job, plans = _capture(env), []
    with pytest.raises(NotApproved):
        pipeline.run_captured(job, env, confirm=lambda p: plans.append(p) or len(plans) == 1)
    assert [(p.todo, p.batch) for p in plans] == [(3, True), (1, False)]
    assert len(b.sent) == 1 and env.calls == []
    assert len(list((job / "sections").glob("*.json"))) == 2  # paid for, so kept


def test_a_batch_already_sent_is_not_asked_about_again(env, monkeypatch):
    b = _fake_batch(env, monkeypatch, fail=0)
    job = _capture(env)
    real = batch.run_batch

    def stopped(*a, **kw):  # Ctrl-C while waiting
        raise KeyboardInterrupt

    monkeypatch.setattr(b, "retrieve", stopped, raising=False)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run_captured(job, env, confirm=yes)
    monkeypatch.undo()
    assert real is batch.run_batch
    saved = json.loads((job / "batch.json").read_text())
    assert saved["approved"] == {"overview": 1}
    assert batch.sent_before(job, saved["ids"]) == {"overview": 1} and batch.sent_before(job, ["other"]) is None


# ---------- Terminal and scripts ----------

@pytest.fixture
def command(env, monkeypatch):
    monkeypatch.setattr(cli, "_load", lambda *a, **k: env)
    monkeypatch.setattr(cli, "_first_run", lambda *a: None)
    return lambda *args: CliRunner().invoke(cli.app, list(args))


def test_a_script_stops_unless_yes(env, command):
    job = _capture(env)
    out = command("finish", str(job))
    assert out.exit_code == cli.NEEDS_YES and env.calls == []
    assert "Cost: about $" in out.output and "Time: about" in out.output and "--yes" in out.output
    out = command("finish", str(job), "--yes")
    assert out.exit_code == 0 and len(env.calls) == 4 and "Cost: about $" in out.output


def test_no_skips_one_video_and_all_covers_the_rest(env, command, monkeypatch):
    jobs = [str(_capture(env, n, minutes=5)) for n in (1, 2, 3, 4)]
    replies = iter(["n", "", "a"])
    monkeypatch.setattr(cli, "_confirmer", lambda cfg, y, n=1: cli._Confirmer(cfg, y, n))
    monkeypatch.setattr("builtins.input", lambda q="": next(replies))
    monkeypatch.setattr("notesos.ask.cost_screen.__defaults__", (lambda q: next(replies), print, lambda: False, False))
    out = command("finish", *jobs)
    assert out.exit_code == 0, out.output
    assert env.calls == ["LessonNotes"] * 3 and next(replies, None) is None
    assert out.output.count("Cost: about") == 4  # still shown for the last one
    assert not (Path(jobs[0]) / "sections").exists()


def test_output_to_a_file_counts_as_nobody_there(env, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False, raising=False)
    assert cli._confirmer(env, False) is None


# ---------- The server ----------

@pytest.fixture
def server(env, tmp_path):
    def make():
        client = TestClient(create_app(env, "t", allowed_hosts={"testserver"}, settings_path=tmp_path / "s.json"))
        client.headers.update(H)
        return client

    return make


def _wait(client, job: Path) -> dict:
    for _ in range(200):
        st = client.get(f"/sessions/{job.name}").json()
        if st["state"] not in ("preparing", "working"):
            return st
        time.sleep(0.02)
    raise AssertionError(st)


def _post(client, job: Path, what: str, **kw) -> dict:
    r = client.post(f"/sessions/{job.name}/{what}", **kw)
    assert r.status_code < 300, r.text
    return r.json()


def test_server_waits_for_the_yes(env, server):
    client, job = server(), _capture(env)
    assert client.post(f"/sessions/{job.name}/approve", headers={"X-Notesos-Token": "no"}, json={"id": "x"}).status_code == 401
    _post(client, job, "finish")
    st = _wait(client, job)
    assert st["state"] == "waiting" and env.calls == [] and st["can_decline"] is False
    est = st["estimate"]
    assert est["cost"].startswith("about $") and est["time"].startswith("about") and not est["careful"]

    client = server()  # the computer was restarted
    assert _wait(client, job)["estimate"] == est
    _post(client, job, "decline")  # a new lesson just keeps waiting
    _post(client, job, "approve", json={"id": "something-else"})
    assert _wait(client, job)["state"] == "waiting" and env.calls == []
    for _ in range(3):  # impatient clicks
        _post(client, job, "approve", json={"id": est["id"]})
    st = _wait(client, job)
    assert st["state"] == "done" and st["notes_url"] and len(env.calls) == 4
    _post(client, job, "approve", json={"id": est["id"]})
    assert _wait(client, job)["state"] == "done" and len(env.calls) == 4


def test_changes_while_waiting_need_a_new_yes(env, server):
    client, job = server(), _capture(env)
    _post(client, job, "finish")
    old = _wait(client, job)["estimate"]["id"]
    _captions(job, 24)  # more was captured
    _post(client, job, "approve", json={"id": old})
    st = _wait(client, job)
    assert st["state"] == "waiting" and st["estimate"]["id"] != old and env.calls == []
    old = st["estimate"]["id"]
    client.put("/settings", json={"style": "cheatsheet"})
    _post(client, job, "approve", json={"id": old})
    st = _wait(client, job)
    assert st["state"] == "waiting" and st["estimate"]["id"] != old and env.calls == []
    _post(client, job, "approve", json={"id": st["estimate"]["id"]})
    assert _wait(client, job)["state"] == "done"


def test_not_now_to_a_remake_goes_back_to_the_old_notes(env, server):
    client, job = server(), _capture(env)
    _post(client, job, "finish")
    _post(client, job, "approve", json={"id": _wait(client, job)["estimate"]["id"]})
    done = _wait(client, job)
    env.calls.clear()
    _post(client, job, "finish?redo=true")
    st = _wait(client, job)
    assert st["state"] == "waiting" and st["can_decline"] and st["notes_url"] == done["notes_url"]
    _post(client, job, "decline")
    assert _wait(client, job)["state"] == "done" and env.calls == []
    _post(client, job, "finish?redo=true")
    _post(client, job, "approve", json={"id": _wait(client, job)["estimate"]["id"]})
    assert _wait(client, job)["state"] == "done" and len(env.calls) == 4
    _post(client, job, "finish")  # nothing new: straight to done, no question
    assert _wait(client, job)["state"] == "done" and len(env.calls) == 4


def test_course_summary_is_part_of_the_question(env, server):
    client = server()
    jobs = [_capture(env, n, minutes=5, course="C") for n in (1, 2, 3, 4)]
    # The first book needs a summary, and so does a course that grew by half; the fourth lesson doesn't.
    for job, course in zip(jobs, (False, True, True, False)):
        _post(client, job, "finish")
        est = _wait(client, job)["estimate"]
        assert est["course"] is course and ("a new course summary" in est["lines"][0]) is course
        _post(client, job, "approve", json={"id": est["id"]})
        _wait(client, job)
        time.sleep(0.2)  # the book is rebuilt right after the lesson
    assert env.calls.count("LessonNotes") == 4 and env.calls.count("Overview") == 2

    # "Refresh course summary" shows what it costs first.
    st = _post(client, jobs[0], "course")
    assert st["course_estimate"]["cost"] and st["course_url"]
    _post(client, jobs[0], "course", json={"id": "wrong"})
    assert env.calls.count("Overview") == 2
    _post(client, jobs[0], "course", json={"id": st["course_estimate"]["id"]})
    for _ in range(100):
        st = client.get(f"/sessions/{jobs[0].name}").json()
        if not st["course_refreshing"]:
            break
        time.sleep(0.02)
    assert env.calls.count("Overview") == 3 and st["course_estimate"] is None and st["course_lessons"] == 4


def test_an_unplanned_course_summary_is_not_paid_for(env, server):
    """Two lessons waiting at once: neither estimate had a summary, so none is written."""
    client = server()
    jobs = [_capture(env, n, minutes=5, course="C") for n in (1, 2)]
    for job in jobs:
        _post(client, job, "finish")
    ids = [_wait(client, job)["estimate"]["id"] for job in jobs]
    for job, i in zip(jobs, ids):
        _post(client, job, "approve", json={"id": i})
        assert _wait(client, job)["state"] == "done"
    time.sleep(0.1)
    st = client.get(f"/sessions/{jobs[0].name}").json()
    assert env.calls == ["LessonNotes"] * 2 and st["course_url"] is None and st["course_lessons"] == 2


def test_course_command_asks(env, command):
    from notesos.course import find_lessons

    for n in (1, 2):
        job = _capture(env, n, minutes=5, course="C")
        path = pipeline.run_captured(job, env, confirm=yes)
        (job / "status.json").write_text(json.dumps({"state": "done", "notes_path": str(path)}))
    assert len(find_lessons(env)["C"]) == 2
    env.calls.clear()
    out = command("course", "C")
    assert out.exit_code == cli.NEEDS_YES and env.calls == [] and "a new course summary" in out.output
    assert command("course", "C", "--yes").exit_code == 0 and env.calls == ["Overview"]
    assert command("course", "C").exit_code == 0 and env.calls == ["Overview"]  # up to date: free
