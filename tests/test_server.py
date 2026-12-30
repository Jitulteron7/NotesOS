"""The capture server, without Claude: run with `.venv/bin/python -m pytest tests`."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from notesos import pipeline
from notesos.config import Config
from notesos.server import create_app, load_token

TOKEN = "test-token"
H = {"X-Notesos-Token": TOKEN}


@pytest.fixture
def env(tmp_path: Path):
    cfg = Config()
    cfg.jobs_dir = tmp_path / "jobs"
    cfg.output_dir = tmp_path / "notes"
    client = TestClient(create_app(cfg, TOKEN, allowed_hosts={"testserver"},
                                   settings_path=tmp_path / "note-settings.json"))
    return client, cfg


def _jpeg(color: str = "white", size=(1920, 1080)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def _session(client) -> str:
    r = client.post("/sessions", headers=H, json={
        "url": "https://www.coursera.org/learn/x/lecture/1", "title": "Lesson 1",
        "course": "Course X", "site": "Coursera", "duration": 600})
    assert r.status_code == 200, r.text
    return r.json()["job_id"]


def test_token_required(env):
    client, _ = env
    assert client.get("/health").json() == {"ok": True, "app": "notesos", "authorized": False, "asks_first": True}
    assert client.get("/health", headers=H).json()["authorized"] is True
    assert client.get("/sessions").status_code == 401
    assert client.get("/sessions", headers={"X-Notesos-Token": "wrong"}).status_code == 401


def test_unknown_host_rejected(env):
    client, _ = env
    assert client.get("/health", headers={"Host": "evil.example"}).status_code == 400


def test_allowed_hosts_from_config(tmp_path: Path):
    cfg = Config()
    cfg.jobs_dir = tmp_path / "jobs"
    cfg.output_dir = tmp_path / "notes"
    cfg.update({"allowed_hosts": ["notes.example.com"]})
    client = TestClient(create_app(cfg, TOKEN))
    assert client.get("/health", headers={"Host": "notes.example.com"}).status_code == 200
    assert client.get("/health", headers={"Host": "127.0.0.1:8765"}).status_code == 200
    assert client.get("/health", headers={"Host": "evil.example"}).status_code == 400


def test_session_is_stable_and_keeps_course(env):
    client, cfg = env
    job = _session(client)
    again = client.post("/sessions", headers=H, json={
        "url": "https://www.coursera.org/learn/x/lecture/1", "title": "Lesson 1 (renamed)"}).json()
    assert again["job_id"] == job
    assert again["course"] == "Course X"  # not lost when a later call leaves it out
    assert (cfg.jobs_dir / job / "source.json").exists()


def test_frames_saved_resized_and_replaced_per_slot(env):
    client, cfg = env
    job = _session(client)
    for t in (0.5, 4.2, 5.9):  # 4.2 and 5.9 fall in the same 4-second slot
        r = client.post(f"/sessions/{job}/frames", headers=H, data={"t": str(t)},
                        files={"image": ("f.jpg", _jpeg(size=(2560, 1440)), "image/jpeg")})
        assert r.status_code == 200, r.text
    names = sorted(p.name for p in (cfg.jobs_dir / job / "frames_raw").glob("t*.jpg"))
    assert names == ["t000000500.jpg", "t000005900.jpg"]
    with Image.open(cfg.jobs_dir / job / "frames_raw" / names[0]) as img:
        assert img.size == (1920, 1080)  # full HD kept, larger scaled down
    assert client.get(f"/sessions/{job}", headers=H).json()["frames"] == 2


def test_bad_frame_inputs(env):
    client, _ = env
    job = _session(client)
    r = client.post(f"/sessions/{job}/frames", headers=H, data={"t": "1"},
                    files={"image": ("f.jpg", b"not an image", "image/jpeg")})
    assert r.status_code == 400
    r = client.post(f"/sessions/{job}/frames", headers=H, data={"t": "-1"},
                    files={"image": ("f.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 422
    r = client.post("/sessions/cap-000000000000/frames", headers=H, data={"t": "1"},
                    files={"image": ("f.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 404
    assert client.get("/sessions/..%2F..%2Fetc", headers=H).status_code == 404


def test_captions_merge(env):
    client, _ = env
    job = _session(client)
    client.post(f"/sessions/{job}/captions", headers=H, json={"segments": [
        {"start": 5, "end": 7, "text": "second"}, {"start": 0, "end": 2, "text": "first"}]})
    r = client.post(f"/sessions/{job}/captions", headers=H, json={"segments": [
        {"start": 5, "end": 7, "text": "second"}, {"start": 9, "text": "third"}]})
    assert r.json()["caption_segments"] == 3


def test_finish_runs_in_background(env, monkeypatch):
    client, cfg = env
    job = _session(client)
    lesson = cfg.output_dir / "course-x" / "lesson-1"
    lesson.mkdir(parents=True)
    (lesson / "notes.html").write_text("<p>notes</p>")

    def fake_run(job_dir, cfg, redo_notes=False, **_):
        time.sleep(0.2)
        return lesson / "notes.html"

    monkeypatch.setattr(pipeline, "run_captured", fake_run)
    r = client.post(f"/sessions/{job}/finish", headers=H)
    assert r.status_code == 202 and r.json()["state"] == "preparing"
    for _ in range(50):
        st = client.get(f"/sessions/{job}", headers=H).json()
        if st["state"] not in ("preparing", "working"):
            break
        time.sleep(0.05)
    assert st["state"] == "done", st
    assert st["notes_url"] == "/notes/course-x/lesson-1/notes.html"
    assert client.get(st["notes_url"]).text == "<p>notes</p>"  # notes open without the token


def test_finish_error_is_reported(env, monkeypatch):
    client, _ = env
    job = _session(client)

    def boom(job_dir, cfg, redo_notes=False, **_):
        raise RuntimeError("No captions were captured for this lesson")

    monkeypatch.setattr(pipeline, "run_captured", boom)
    client.post(f"/sessions/{job}/finish", headers=H)
    for _ in range(50):
        st = client.get(f"/sessions/{job}", headers=H).json()
        if st["state"] not in ("preparing", "working"):
            break
        time.sleep(0.05)
    assert st["state"] == "error" and "No captions" in st["error"]


def test_interrupted_run_shows_as_error(env):
    client, cfg = env
    job = _session(client)
    (cfg.jobs_dir / job / "status.json").write_text('{"state": "working", "error": null, "notes_path": null}')
    st = client.get(f"/sessions/{job}", headers=H).json()
    assert st["state"] == "error" and "Finish again" in st["error"]


def test_token_file_created_private(tmp_path):
    path = tmp_path / "token"
    tok = load_token(path)
    assert len(tok) > 20 and load_token(path) == tok
    assert oct(path.stat().st_mode & 0o777) == "0o600"


WEBM = b"\x1a\x45\xdf\xa3" + b"\0" * 200  # enough of a WebM header for the server's check


def test_audio_pieces_saved_and_replaced(env):
    client, cfg = env
    job = _session(client)
    url = f"/sessions/{job}/audio"
    r = client.post(url, headers=H, data={"t": "12.5", "rate": "1.5"}, files={"audio": ("p.webm", WEBM, "audio/webm")})
    assert r.status_code == 200, r.text
    d = cfg.jobs_dir / job / "audio"
    assert (d / "a000012500.webm").read_bytes() == WEBM
    assert json.loads((d / "a000012500.json").read_text()) == {"t": 12.5, "rate": 1.5}
    # Same start again (rewatched from there): replaced, not added.
    client.post(url, headers=H, data={"t": "12.5"}, files={"audio": ("p.webm", WEBM + b"1", "audio/webm")})
    assert client.get(f"/sessions/{job}", headers=H).json()["audio_chunks"] == 1
    assert json.loads((d / "a000012500.json").read_text())["rate"] == 1.0


def test_bad_audio_inputs(env):
    client, _ = env
    job = _session(client)
    url = f"/sessions/{job}/audio"
    piece = {"audio": ("p.webm", WEBM, "audio/webm")}
    assert client.post(url, data={"t": "1"}, files=piece).status_code == 401
    assert client.post(url, headers=H, data={"t": "1"}, files={"audio": ("p.webm", b"RIFF....", "audio/wav")}).status_code == 400
    assert client.post(url, headers=H, data={"t": "1", "rate": "9"}, files=piece).status_code == 422
    assert client.post(url, headers=H, data={"t": "-1"}, files=piece).status_code == 422
    assert client.post("/sessions/cap-000000000000/audio", headers=H, data={"t": "1"}, files=piece).status_code == 404


def test_cost_shown_and_course_refresh_runs_in_background(env, monkeypatch):
    from notesos import course, usage

    client, cfg = env
    job = _session(client)
    assert client.get(f"/sessions/{job}", headers=H).json()["cost_usd"] is None
    usage.record(cfg.jobs_dir / job, "lesson", "claude-opus-5-5", {"input_tokens": 50_000, "output_tokens": 5_000})
    assert client.get(f"/sessions/{job}", headers=H).json()["cost_usd"] == pytest.approx(0.3)

    calls = []
    monkeypatch.setattr(course, "find_lessons", lambda cfg: {"Course X": [SimpleNamespace(job_dir=Path("l1")), SimpleNamespace(job_dir=Path("l2"))]})
    monkeypatch.setattr(course, "build_course", lambda name, lessons, cfg, refresh=True, approval=None: calls.append(refresh))
    monkeypatch.setattr(course, "overview_plan", lambda name, lessons, cfg: None)  # up to date: nothing to pay
    assert client.post(f"/sessions/{job}/course", headers=H).status_code == 202
    for _ in range(50):
        if calls:
            break
        time.sleep(0.05)
    assert calls == [True]


def test_frames_on_change_replace_only_close_ones(env):
    client, cfg = env
    job = _session(client)
    for t, scene in ((4.2, "true"), (5.9, "true"), (6.5, "true"), (8.1, "false")):
        r = client.post(f"/sessions/{job}/frames", headers=H, data={"t": str(t), "scene": scene},
                        files={"image": ("f.jpg", _jpeg(), "image/jpeg")})
        assert r.status_code == 200, r.text
    names = sorted(p.name for p in (cfg.jobs_dir / job / "frames_raw").glob("t*.jpg"))
    # 4.2 and 5.9 share a 4 s slot but are both kept (taken on change); 6.5 replaced 5.9 (within a second).
    assert names == ["t000004200.jpg", "t000006500.jpg", "t000008100.jpg"]
    # One taken on the timer replaces the others in its 4 s slot, as before.
    client.post(f"/sessions/{job}/frames", headers=H, data={"t": "11.0"}, files={"image": ("f.jpg", _jpeg(), "image/jpeg")})
    names = sorted(p.name for p in (cfg.jobs_dir / job / "frames_raw").glob("t*.jpg"))
    assert names == ["t000004200.jpg", "t000006500.jpg", "t000011000.jpg"]
    st = client.get(f"/sessions/{job}", headers=H).json()
    assert st["scene"] == {"on": True, "change": 0.1, "backup": 12.0}


def test_note_settings_round_trip_and_rejects_the_rest(env, tmp_path):
    client, _ = env
    path = tmp_path / "note-settings.json"
    assert client.get("/settings").status_code == 401

    got = client.get("/settings", headers=H)
    assert got.status_code == 200, got.text
    by_key = {s["key"]: s for s in got.json()["settings"]}
    assert by_key["style"]["choices"] == ["study", "summary", "cheatsheet"]
    assert by_key["style"]["value"] == "study" and by_key["style"]["overridden"] is False
    assert by_key["style"]["default"] == "study"
    assert by_key["format"]["control"] == "checks" and "book" in by_key["format"]["choices"]
    assert by_key["whisper_model"]["choices"] == ["tiny", "base", "small", "medium", "large-v3"]
    assert by_key["crop"]["group"] == "advanced"
    assert "claude-sonnet-5-5" in by_key["model"]["suggestions"]
    assert got.json()["summary"] == "Study · book · medium effort"

    bad = client.put("/settings", headers=H, json={"provider": "vertex", "output_dir": "/tmp"})
    assert bad.status_code == 422 and "provider" in bad.json()["detail"]
    bad = client.put("/settings", headers=H, json={"style": "nope"})
    assert bad.status_code == 422 and "style" in bad.json()["detail"]
    assert not path.exists()

    saved = client.put("/settings", headers=H, json={
        "style": "cheatsheet", "effort": "high", "notes_language": "English", "format": ["book", "page"]})
    assert saved.status_code == 200, saved.text
    by_key = {s["key"]: s for s in saved.json()["settings"]}
    assert by_key["style"]["value"] == "cheatsheet" and by_key["style"]["overridden"] is True
    assert by_key["screenshots"]["overridden"] is False  # left out, so config.yaml still applies
    assert saved.json()["summary"] == "Cheatsheet · book + page · English · high effort"
    on_disk = json.loads(path.read_text())
    assert on_disk["style"] == "cheatsheet" and "screenshots" not in on_disk

    # Sending the server's own value forgets the override; the others stay.
    client.put("/settings", headers=H, json={"style": "study"})
    on_disk = json.loads(path.read_text())
    assert "style" not in on_disk and on_disk["effort"] == "high"
    client.put("/settings", headers=H, json={"effort": "medium", "notes_language": "", "format": ["book"]})
    assert not path.exists()


def test_finish_copies_note_settings_onto_the_lesson(env, tmp_path, monkeypatch):
    client, cfg = env
    job = _session(client)
    client.put("/settings", headers=H, json={"style": "cheatsheet", "crop": "off"})
    seen = {}

    def fake_run(job_dir, lesson_cfg, redo_notes=False, **_):
        seen.update(style=lesson_cfg.style, crop=lesson_cfg.crop, redo=redo_notes,
                    output=lesson_cfg.output_dir)
        lesson = cfg.output_dir / "course-x" / "lesson-1"
        lesson.mkdir(parents=True, exist_ok=True)
        (lesson / "notes.html").write_text("n")
        return lesson / "notes.html"

    monkeypatch.setattr(pipeline, "run_captured", fake_run)
    r = client.post(f"/sessions/{job}/finish?redo=true", headers=H)
    assert r.status_code == 202 and r.json()["note_summary"] == "Cheatsheet · book · medium effort"
    for _ in range(50):
        if seen:
            break
        time.sleep(0.05)
    assert seen == {"style": "cheatsheet", "crop": "off", "redo": True, "output": cfg.output_dir}
    snap = json.loads((cfg.jobs_dir / job / "settings.json").read_text())
    assert snap["style"] == "cheatsheet" and snap["crop"] == "off" and snap["screenshots"] == "important"
    # The server config itself is unchanged, and config.yaml was never involved.
    assert cfg.style == "study"


def test_finish_without_overrides_uses_the_server_config(env, monkeypatch):
    client, cfg = env
    job = _session(client)
    seen = {}

    def fake_run(job_dir, lesson_cfg, redo_notes=False, **_):
        seen.update(style=lesson_cfg.style, redo=redo_notes)
        return cfg.output_dir / "missing.html"

    monkeypatch.setattr(pipeline, "run_captured", fake_run)
    client.post(f"/sessions/{job}/finish", headers=H)
    for _ in range(50):
        if seen:
            break
        time.sleep(0.05)
    assert seen == {"style": "study", "redo": False}
    assert json.loads((cfg.jobs_dir / job / "settings.json").read_text())["style"] == "study"


def test_course_refresh_uses_the_lessons_settings(env, monkeypatch):
    from notesos import course

    client, cfg = env
    job = _session(client)
    (cfg.jobs_dir / job / "settings.json").write_text(json.dumps({"style": "summary", "notes_language": "English"}))
    seen = {}
    monkeypatch.setattr(course, "find_lessons", lambda c: {"Course X": [SimpleNamespace(job_dir=Path("l1")), SimpleNamespace(job_dir=Path("l2"))]})
    monkeypatch.setattr(course, "build_course",
                        lambda name, lessons, c, refresh=True, approval=None: seen.update(style=c.style, lang=c.notes_language, refresh=refresh))
    monkeypatch.setattr(course, "overview_plan", lambda name, lessons, cfg: None)
    assert client.post(f"/sessions/{job}/course", headers=H).status_code == 202
    for _ in range(50):
        if seen:
            break
        time.sleep(0.05)
    assert seen == {"style": "summary", "lang": "English", "refresh": True}


def test_scene_timeline_merged_by_span(env):
    client, cfg = env
    job = _session(client)
    url = f"/sessions/{job}/scenes"
    client.post(url, headers=H, json={"spans": [{"id": "a1", "start": 0, "end": 10, "changes": [3.25]}]})
    client.post(url, headers=H, json={"spans": [{"id": "a1", "start": 0, "end": 20, "changes": [3.25, 15.5, 99]}]})
    # An older copy arriving late doesn't shorten it.
    r = client.post(url, headers=H, json={"spans": [{"id": "a1", "start": 0, "end": 12, "changes": [3.25]}]})
    assert r.json()["spans"] == 1
    client.post(url, headers=H, json={"spans": [{"id": "b2", "start": 50, "end": 60}]})
    saved = json.loads((cfg.jobs_dir / job / "scenes.json").read_text())
    assert saved == [{"id": "a1", "start": 0, "end": 20, "changes": [3.25, 15.5]},
                     {"id": "b2", "start": 50, "end": 60, "changes": []}]
    assert client.post(url, headers=H, json={"spans": [{"id": "x", "start": 5, "end": 1}]}).status_code == 422
    assert client.post(url, headers=H, json={"spans": [{"id": "../x", "start": 0, "end": 1}]}).status_code == 422
    assert client.post(url, json={"spans": []}).status_code == 401
