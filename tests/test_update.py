"""`notesos update` and `--version` (notesos/update.py), without installing anything."""

from __future__ import annotations

import subprocess
import sys

import pytest
from typer.testing import CliRunner

from notesos import __version__
from notesos import update as up
from notesos.cli import app


def done(cmd, out=""):
    return subprocess.CompletedProcess(cmd, 0, stdout=out)


def test_how_installed(tmp_path):
    env, pkg = tmp_path / "env", tmp_path / "clone" / "notesos"
    env.mkdir()
    pkg.mkdir(parents=True)
    assert up.how_installed(env, pkg) == ("pip", None)
    (pkg.parent / ".git").mkdir()
    (pkg.parent / "pyproject.toml").write_text("")
    assert up.how_installed(env, pkg) == ("git", pkg.parent)
    (env / "uv-receipt.toml").write_text("")
    assert up.how_installed(env, pkg) == ("uv", None)


def test_plans(tmp_path):
    assert up.plan("uv", None, which=lambda t: "/bin/uv") == [["/bin/uv", "tool", "upgrade", "notesos"]]
    clean = up.plan("git", tmp_path, run=lambda cmd, **kw: done(cmd))
    assert clean[0] == ["git", "-C", str(tmp_path), "pull", "--ff-only"] and clean[1][-2:] == ["-e", str(tmp_path)]
    with pytest.raises(up.UpdateError, match="aren't committed"):
        up.plan("git", tmp_path, run=lambda cmd, **kw: done(cmd, " M notesos/cli.py\n"))
    assert up.plan("pip", None)[0][-2:] == [f"notesos @ git+{up.REPO}", "yt-dlp"]


def test_update_reports_old_and_new(monkeypatch):
    monkeypatch.setattr(up, "how_installed", lambda: ("uv", None))
    monkeypatch.setattr(up, "version_text", lambda: "0.1.0 (aaaaaaa)")
    ran, out = [], []

    def run(cmd, **kw):
        ran.append(cmd)
        return done(cmd, "notesos 0.1.0 (bbbbbbb)\n" if "--version" in cmd else "")

    assert up.update(say=out.append, run=run, which=lambda t: "/bin/uv")
    assert ran == [["/bin/uv", "tool", "upgrade", "notesos"], [sys.executable, "-m", "notesos.cli", "--version"]]
    assert out[-1] == "✓ Updated: 0.1.0 (aaaaaaa) → 0.1.0 (bbbbbbb)"
    failed = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1)  # noqa: E731
    assert not up.update(say=out.append, run=failed, which=lambda t: "/bin/uv")
    assert out[-1].startswith("✗ The update stopped at: /bin/uv tool upgrade")


def test_version_flag_is_not_a_video():
    for flag in ("--version", "-V"):
        result = CliRunner().invoke(app, [flag])
        assert result.exit_code == 0 and result.output.startswith(f"notesos {__version__}")
