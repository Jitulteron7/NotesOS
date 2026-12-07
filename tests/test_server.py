"""The capture server, without Claude: run with `.venv/bin/python -m pytest tests`."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from vnotes import pipeline
from vnotes.config import Config
from vnotes.server import create_app, load_token

TOKEN = "test-token"
H = {"X-Vnotes-Token": TOKEN}


@pytest.fixture
def env(tmp_path: Path):
    cfg = Config()
    cfg.jobs_dir = tmp_path / "jobs"
    cfg.output_dir = tmp_path / "notes"
    client = TestClient(create_app(cfg, TOKEN, allowed_hosts={"testserver"}))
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
    assert client.get("/health").json() == {"ok": True, "app": "vnotes", "authorized": False}
    assert client.get("/health", headers=H).json()["authorized"] is True
    assert client.get("/sessions").status_code == 401
    assert client.get("/sessions", headers={"X-Vnotes-Token": "wrong"}).status_code == 401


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

    def fake_run(job_dir, cfg, redo_notes=False):
        time.sleep(0.2)
        return lesson / "notes.html"

    monkeypatch.setattr(pipeline, "run_captured", fake_run)
    r = client.post(f"/sessions/{job}/finish", headers=H)
    assert r.status_code == 202 and r.json()["state"] == "working"
    for _ in range(50):
        st = client.get(f"/sessions/{job}", headers=H).json()
        if st["state"] != "working":
            break
        time.sleep(0.05)
    assert st["state"] == "done", st
    assert st["notes_url"] == "/notes/course-x/lesson-1/notes.html"
    assert client.get(st["notes_url"]).text == "<p>notes</p>"  # notes open without the token


def test_finish_error_is_reported(env, monkeypatch):
    client, _ = env
    job = _session(client)

    def boom(job_dir, cfg, redo_notes=False):
        raise RuntimeError("No captions were captured for this lesson")

    monkeypatch.setattr(pipeline, "run_captured", boom)
    client.post(f"/sessions/{job}/finish", headers=H)
    for _ in range(50):
        st = client.get(f"/sessions/{job}", headers=H).json()
        if st["state"] != "working":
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
    from vnotes import course, usage

    client, cfg = env
    job = _session(client)
    assert client.get(f"/sessions/{job}", headers=H).json()["cost_usd"] is None
    usage.record(cfg.jobs_dir / job, "lesson", "claude-opus-5-5", {"input_tokens": 50_000, "output_tokens": 5_000})
    assert client.get(f"/sessions/{job}", headers=H).json()["cost_usd"] == pytest.approx(0.3)

    calls = []
    monkeypatch.setattr(course, "find_lessons", lambda cfg: {"Course X": ["l1", "l2"]})
    monkeypatch.setattr(course, "build_course", lambda name, lessons, cfg, refresh=True: calls.append(refresh))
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
