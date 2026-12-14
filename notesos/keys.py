"""The Anthropic API key `notesos setup` saves, and the Claude client that uses it.

On a Mac the key goes in the login Keychain (service "notesos"); elsewhere in
~/.notesos/anthropic-key, readable only by you. It is never printed.

Which credential the client uses, first found wins:
  ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN in the environment,
  the saved key,
  an `ant auth login` sign-in (the SDK finds it itself).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache

from .config import home_dir

SERVICE, ACCOUNT = "notesos", "anthropic-api-key"
KEY_SHAPE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")


def _keychain() -> bool:
    return sys.platform == "darwin" and shutil.which("security") is not None


def where() -> str:
    return "your Mac's Keychain" if _keychain() else str(home_dir() / "anthropic-key")


@lru_cache(maxsize=1)
def saved_key() -> str | None:
    if _keychain():
        r = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"],
                           capture_output=True, text=True)
        key = r.stdout.strip() if r.returncode == 0 else ""
    else:
        path = home_dir() / "anthropic-key"
        key = path.read_text().strip() if path.exists() else ""
    return key or None


def save_key(key: str) -> None:
    if not KEY_SHAPE.fullmatch(key):
        raise ValueError("That doesn't look like an Anthropic API key (they start with sk-ant-).")
    if _keychain():
        # Sent on stdin to `security -i`, so the key never shows in the process list.
        r = subprocess.run(["security", "-i"], input=f"add-generic-password -U -s {SERVICE} -a {ACCOUNT} "
                           f"-l NotesOS -w {key}\n", capture_output=True, text=True)
        if r.returncode != 0 or "error" in (r.stderr + r.stdout).lower():
            raise RuntimeError("Couldn't save the key in the Keychain: " + (r.stderr or r.stdout).strip())
    else:
        path = home_dir() / "anthropic-key"
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
    saved_key.cache_clear()


def forget_key() -> None:
    if _keychain():
        subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", ACCOUNT], capture_output=True)
    else:
        (home_dir() / "anthropic-key").unlink(missing_ok=True)
    saved_key.cache_clear()


def env_credential() -> str | None:
    """The environment variable that will sign the requests, if one is set."""
    return next((v for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN") if os.environ.get(v)), None)


def anthropic_client(api_key: str | None = None, **kw):
    """An Anthropic client: `api_key` if given, else the order in the module docstring."""
    import anthropic

    key = api_key or (None if env_credential() else saved_key())
    if key:
        return anthropic.Anthropic(api_key=key, **kw)
    return anthropic.Anthropic(**kw)


def has_credential(client) -> bool:
    """Newer SDKs make a client with nothing to sign in with and only fail on the first request."""
    return bool(client.api_key or client.auth_token or getattr(client, "credentials", None) is not None)
