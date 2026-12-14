"""`notesos setup`, the first-run offer and `notesos doctor` (notesos/setup.py), without the network."""

from __future__ import annotations

import subprocess
from pathlib import Path

import anthropic
import httpx
import pytest
import yaml

from notesos import keys, setup
from notesos.config import Config

GOOD = "sk-ant-api03-" + "A" * 40


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "NOTESOS_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_PROFILE", "notesos-test-no-such-profile")
    return tmp_path


def _not_found(model):
    req = httpx.Request("GET", f"https://api.anthropic.com/v1/models/{model}")
    return anthropic.NotFoundError("not found", response=httpx.Response(404, request=req), body=None)


def _wizard(replies, secrets=(), which=None, sh=None):
    out, ran = [], []
    answers, pasted = iter(replies), iter(secrets)
    tools = {"ffmpeg", "ffprobe", "brew"} if which is None else which

    def fake_sh(cmd, **kw):
        ran.append(cmd)
        return (sh or (lambda c: subprocess.CompletedProcess(c, 0, stdout="")))(cmd)

    s = setup.Setup(ask=lambda q: (out.append(q), next(answers))[1], secret=lambda q: next(pasted),
                    say=out.append, sh=fake_sh, which=lambda t: f"/bin/{t}" if t in tools else None)
    return s, out, ran


def test_key_order(monkeypatch, _no_saved_key):
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    _no_saved_key["key"] = GOOD
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    assert keys.anthropic_client().api_key == "sk-ant-from-env"  # the environment wins
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert keys.anthropic_client().api_key == GOOD  # then the saved key


def test_paste_a_key(home, monkeypatch, _no_saved_key):
    checked = []
    monkeypatch.setattr(setup, "free_check", lambda client, model=None: checked.append((client.api_key, model)))
    # 1 = API key; a wrong paste, then a good one; Enter = Opus; 2 = one folder; ffmpeg found, no tesseract
    s, out, ran = _wizard(["1", "", "2", "n"], secrets=["hello", GOOD])
    assert s.run() == home / ".notesos" / "config.yaml"
    data = yaml.safe_load((home / ".notesos" / "config.yaml").read_text())
    assert data == {"provider": "anthropic", "model": "claude-opus-5-5", "output_dir": "~/Documents/NotesOS"}
    assert _no_saved_key["key"] == GOOD and checked == [(GOOD, None), (GOOD, "claude-opus-5-5")]
    assert not any(GOOD in line for line in out)  # never shown
    assert any("doesn't look like an Anthropic API key" in line for line in out)
    assert ran == []  # the tesseract offer was declined
    cfg = Config.locate()
    assert (cfg.model, cfg.output_dir) == ("claude-opus-5-5", home / "Documents" / "NotesOS")


def test_ctrl_c_saves_nothing(home, monkeypatch, _no_saved_key):
    monkeypatch.setattr(setup, "free_check", lambda client, model=None: None)

    def interrupted(q):
        raise KeyboardInterrupt

    s, out, _ = _wizard(["1"], secrets=[GOOD])
    s.ask = lambda q: "1" if "Number" in q and not s.key else interrupted(q)
    assert s.run() is None
    assert not (home / ".notesos" / "config.yaml").exists() and "key" not in _no_saved_key
    assert "nothing was saved" in out[-1]


def test_model_not_available_asks_again(home, monkeypatch):
    def check(client, model=None):
        if model == "claude-opus-5-5":
            raise _not_found(model)

    monkeypatch.setattr(setup, "free_check", check)
    s, out, _ = _wizard(["1", "", "2", "1", "n"], secrets=[GOOD])
    s.run()
    assert yaml.safe_load(s.path.read_text())["model"] == "claude-sonnet-5-5"
    assert any("isn't available to this account" in line for line in out)


def test_vertex(home, monkeypatch):
    monkeypatch.setattr(setup, "gcloud_login_ok", lambda: True)
    sent = []
    monkeypatch.setattr(setup, "test_message", lambda cfg: sent.append(cfg.model))
    gcloud = lambda c: subprocess.CompletedProcess(c, 0, stdout="my-proj\n")  # noqa: E731
    # 3 = Vertex; Enter = project from gcloud; region; Enter = gcloud login; Enter = Opus; test: yes; 1 = next to video
    s, out, _ = _wizard(["3", "", "us-east5", "", "", "y", "1", "n"], which={"gcloud", "ffmpeg", "ffprobe", "brew"},
                        sh=gcloud)
    s.run()
    data = yaml.safe_load(s.path.read_text())
    assert data == {"provider": "vertex", "vertex_project": "my-proj", "vertex_region": "us-east5",
                    "model": "claude-opus-5-5"}
    assert sent == ["claude-opus-5-5"] and any("Claude is ready" in line for line in out)


def test_first_run_offer(home):
    assert setup.needs_setup()
    assert not setup.needs_setup(Path("other.yaml"))
    out = []
    setup.first_run(ask=lambda q: "n", say=out.append)
    assert not setup.needs_setup() and "notesos setup" in out[-1]
    assert Config.locate().model == Config().model  # an empty settings file: defaults


def test_doctor_says_what_to_fix(home, monkeypatch):
    out = []
    cfg = Config.locate()
    tools = {"ffprobe"}
    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}" if t in tools else None)
    assert setup.doctor(cfg, home / ".notesos" / "config.yaml", say=out.append) is False
    text = "\n".join(out)
    assert "✗ ffmpeg" in text and "✗ Claude        no API key or sign-in found" in text
    assert "→ notesos setup" in text and "Fix the ✗ lines" in out[-1]


def test_doctor_checks_the_model_for_free(home, monkeypatch, _no_saved_key):
    _no_saved_key["key"] = GOOD
    asked = []
    monkeypatch.setattr(setup, "free_check", lambda client, model=None: asked.append(model))
    c = setup.claude_check(Config(model="claude-opus-5-5"), call=False)
    assert (c.state, asked) == ("ok", ["claude-opus-5-5"]) and "an API key in" in c.detail
    monkeypatch.setattr(setup, "free_check", lambda client, model=None: (_ for _ in ()).throw(_not_found(model)))
    c = setup.claude_check(Config(model="claude-opus-5-5"), call=False)
    assert c.state == "fail" and "isn't available" in c.detail
