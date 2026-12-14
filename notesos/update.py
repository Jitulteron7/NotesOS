"""`notesos --version` and `notesos update`.

How NotesOS was installed decides how it updates:
  uv    install.sh or `uv tool install` (the environment has a uv-receipt.toml): `uv tool upgrade notesos`,
        which fetches the newest code and the newest yt-dlp, Whisper and the rest
  git   a clone installed with `pip install -e .`: `git pull`, then reinstall it and update yt-dlp
  pip   anything else: pip installs the newest code from GitHub
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from . import __version__

REPO = "https://github.com/Jitulteron7/NotesOS"


class UpdateError(Exception):
    pass


def how_installed(prefix: Path | None = None, package: Path | None = None) -> tuple[str, Path | None]:
    prefix = prefix or Path(sys.prefix)
    repo = (package or Path(__file__).resolve().parent).parent
    if (prefix / "uv-receipt.toml").exists():
        return "uv", None
    if (repo / ".git").exists() and (repo / "pyproject.toml").exists():
        return "git", repo
    return "pip", None


def version_text() -> str:
    """"0.1.0 (a1b2c3d)": the commit, when it's known."""
    commit = None
    kind, repo = how_installed()
    if kind == "git":
        r = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
        commit = r.stdout.strip() or None
    else:
        try:
            info = json.loads(metadata.distribution("notesos").read_text("direct_url.json") or "{}")
            commit = (info.get("vcs_info") or {}).get("commit_id", "")[:7] or None
        except metadata.PackageNotFoundError:
            pass
    return __version__ + (f" ({commit})" if commit else "")


def plan(kind: str, repo: Path | None, which=shutil.which, run=subprocess.run) -> list[list[str]]:
    """The commands an update runs. Raises UpdateError when it shouldn't go ahead."""
    py = [sys.executable, "-m", "pip", "install", "--quiet"]
    if kind == "uv":
        uv = which("uv") or next((str(p) for p in (Path.home() / ".local/bin/uv", Path.home() / ".cargo/bin/uv")
                                  if p.exists()), None)
        if not uv:
            raise UpdateError("uv isn't on your PATH. Run the installer again:\n"
                              f"  curl -LsSf {raw_url('install.sh')} | sh")
        return [[uv, "tool", "upgrade", "notesos"]]
    if kind == "git":
        r = run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"],
                capture_output=True, text=True)
        if r.stdout.strip():
            raise UpdateError(f"{repo} has changes that aren't committed. Update it with git yourself, then:\n"
                              f"  {sys.executable} -m pip install -e {repo}")
        return [["git", "-C", str(repo), "pull", "--ff-only"], [*py, "-e", str(repo)], [*py, "--upgrade", "yt-dlp"]]
    return [[*py, "--upgrade", f"notesos @ git+{REPO}", "yt-dlp"]]


def raw_url(name: str) -> str:
    return REPO.replace("github.com", "raw.githubusercontent.com") + f"/main/{name}"


def _say(line: str) -> None:
    print(line, flush=True)  # before the output of the commands it runs


def update(say=_say, run=subprocess.run, which=shutil.which) -> bool:
    kind, repo = how_installed()
    before = version_text()
    how = {"uv": "with uv", "git": f"from the clone in {repo}", "pip": "with pip"}[kind]
    say(f"NotesOS {before}, installed {how}. Updating…")
    try:
        steps = plan(kind, repo, which, run)
    except UpdateError as e:
        say(f"✗ {e}")
        return False
    for cmd in steps:
        if run(cmd).returncode != 0:
            say("✗ The update stopped at: " + " ".join(cmd))
            return False
    # The code on disk changed: ask the new copy for its version.
    r = run([sys.executable, "-m", "notesos.cli", "--version"], capture_output=True, text=True)
    after = (r.stdout or "").strip().removeprefix("notesos ") or "?"
    say(f"✓ Up to date: {after}" if after == before else f"✓ Updated: {before} → {after}")
    return True
