"""The API keys `notesos setup` saves (one per company), and the Claude client that uses Anthropic's.

On a Mac a key goes in the login Keychain (service "notesos"); elsewhere in ~/.notesos/<company>-key,
readable only by you. It is never printed.

Which credential the Claude client uses, first found wins:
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

SERVICE = "notesos"
KEY_SHAPE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")
OTHER_KEY_SHAPE = re.compile(r"[A-Za-z0-9_\-.:/+=]{12,}")  # nothing `security -i` would read as a new word


def _keychain() -> bool:
    return sys.platform == "darwin" and shutil.which("security") is not None


def _account(company: str) -> str:
    return f"{company}-api-key"


def _file(company: str):
    return home_dir() / f"{company}-key"


def where(company: str = "anthropic") -> str:
    return "your Mac's Keychain" if _keychain() else str(_file(company))


def looks_like_key(key: str, company: str = "anthropic") -> bool:
    return bool((KEY_SHAPE if company == "anthropic" else OTHER_KEY_SHAPE).fullmatch(key))


@lru_cache(maxsize=None)
def saved_key(company: str = "anthropic") -> str | None:
    if _keychain():
        r = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", _account(company), "-w"],
                           capture_output=True, text=True)
        key = r.stdout.strip() if r.returncode == 0 else ""
    else:
        path = _file(company)
        key = path.read_text().strip() if path.exists() else ""
    return key or None


def save_key(key: str, company: str = "anthropic") -> None:
    if not looks_like_key(key, company):
        raise ValueError("That doesn't look like an API key"
                         + (" from Anthropic (they start with sk-ant-)." if company == "anthropic" else "."))
    if not re.fullmatch(r"[a-z0-9\-]+", company):
        raise ValueError(f"Not a company name: {company}")
    if _keychain():
        # Sent on stdin to `security -i`, so the key never shows in the process list.
        r = subprocess.run(["security", "-i"], input=f"add-generic-password -U -s {SERVICE} -a {_account(company)} "
                           f"-l NotesOS -w {key}\n", capture_output=True, text=True)
        if r.returncode != 0 or "error" in (r.stderr + r.stdout).lower():
            raise RuntimeError("Couldn't save the key in the Keychain: " + (r.stderr or r.stdout).strip())
    else:
        path = _file(company)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
    saved_key.cache_clear()


pending: dict[str, str] = {}  # keys pasted in setup, usable before they are saved at its end


def find_key(company: str) -> str | None:
    return pending.get(company) or saved_key(company)


def forget_key(company: str = "anthropic") -> None:
    if _keychain():
        subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", _account(company)], capture_output=True)
    else:
        _file(company).unlink(missing_ok=True)
    saved_key.cache_clear()


def env_credential() -> str | None:
    """The environment variable that will sign the requests, if one is set."""
    return next((v for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN") if os.environ.get(v)), None)


def anthropic_client(api_key: str | None = None, asynchronous: bool = False, **kw):
    """An Anthropic client: `api_key` if given, else the order in the module docstring."""
    import anthropic

    cls = anthropic.AsyncAnthropic if asynchronous else anthropic.Anthropic
    key = api_key or (None if env_credential() else saved_key())
    if key:
        return cls(api_key=key, **kw)
    return cls(**kw)


def has_credential(client) -> bool:
    """Newer SDKs make a client with nothing to sign in with and only fail on the first request."""
    return bool(client.api_key or client.auth_token or getattr(client, "credentials", None) is not None)
