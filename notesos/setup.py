"""`notesos setup` (also offered the first time) and `notesos doctor`.

Setup asks four things and writes ~/.notesos/config.yaml:
  1. which AI to use and how to reach it: Claude (an API key kept in the Keychain, `ant auth login`, or
     Vertex AI), or another company's model
  2. which model writes the notes, with what an hour of video costs
  3. where notes go
  4. ffmpeg (needed) and tesseract (optional), offering Homebrew to install them
Nothing is saved until the end, so Ctrl-C leaves everything as it was.

Doctor checks the same things without changing anything. Checking an Anthropic sign-in and
model is free (it lists models); a test message, which costs a fraction of a cent, is sent only
with --call (or when asked, for Vertex AI, which has no free check).
"""

from __future__ import annotations

import getpass
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import keys
from .config import Config, _read_yaml, home_dir, library_dir, project_dir

KEYS_URL = "https://platform.claude.com/settings/keys"
ANT_DOCS = "https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart"
HEADER = ("# NotesOS settings, written by `notesos setup` (run it again to change them).\n"
          "# Every setting is described in config.example.yaml.\n")


def home_settings() -> Path:
    return home_dir() / "config.yaml"


def needs_setup(config: Path | None = None) -> bool:
    """First run: no settings file named, none in this folder, and none at home."""
    return config is None and project_dir() is None and not home_settings().exists()


# ---------- How Claude is reached ----------

@dataclass
class Access:
    how: str  # "env", "key", "ant", "vertex", "other" or "" (nothing found)
    says: str = ""


# Setup's list of other companies: (name in `model`, shown as, where to get a key; None = no key needed)
COMPANIES = [
    ("openai", "OpenAI (ChatGPT models)", "https://platform.openai.com/api-keys"),
    ("google", "Google Gemini", "https://aistudio.google.com/apikey"),
    ("bedrock", "Amazon Bedrock (uses your AWS sign-in)", None),
    ("openrouter", "OpenRouter (many companies with one key)", "https://openrouter.ai/keys"),
    ("ollama", "Ollama (models on this computer, free)", None),
]


def find_access(cfg: Config) -> Access:
    if not cfg.is_claude:
        from .models import NotesError, company_name, connect

        try:
            connect(cfg)
        except NotesError:
            return Access("")
        return Access("other", company_name(cfg))
    if cfg.provider == "vertex":
        project = cfg.vertex_project or "from the credentials file"
        return Access("vertex", f"Google Vertex AI (project {project}, region {cfg.vertex_region})")
    env = keys.env_credential()
    if env:
        return Access("env", f"{env} in your environment")
    if keys.saved_key():
        return Access("key", f"an API key in {keys.where()}")
    try:
        import anthropic

        if keys.has_credential(anthropic.Anthropic()):
            return Access("ant", "an `ant auth login` sign-in")
    except Exception:  # noqa: BLE001 - no sign-in found
        pass
    return Access("")


def explain(e: Exception) -> str:
    """A Claude or Google error, in a sentence."""
    import anthropic

    from .models import NotesError

    if isinstance(e, NotesError):
        return str(e)
    msg = getattr(e, "message", None) or str(e)
    if isinstance(e, anthropic.AuthenticationError):
        return "Claude didn't accept the sign-in: the key is wrong or revoked, or the sign-in ran out."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "This account or project isn't allowed to use that: " + msg
    if isinstance(e, anthropic.NotFoundError):
        return "That model isn't available to this account or project."
    if isinstance(e, anthropic.APIConnectionError):
        return "Couldn't reach Claude: no internet connection, or a proxy is in the way."
    if "credit balance" in msg.lower():
        return "The sign-in works, but the account has no credits left: add some in the Console under Billing."
    if type(e).__name__ == "DefaultCredentialsError":
        return "No Google Cloud login on this machine: run `gcloud auth application-default login`."
    return msg


def free_check(client, model: str | None = None) -> None:
    """Raises if the sign-in (and `model`) doesn't work. Lists models, so it costs nothing."""
    if model:
        client.models.retrieve(model)
    else:
        client.models.list(limit=1)


def test_message(cfg: Config) -> None:
    """One tiny message with cfg's model and sign-in: a fraction of a cent."""
    from .models import ping

    ping(cfg)


def gcloud_login_ok() -> bool:
    """A Google Cloud login file on this machine (looked for directly: asking google.auth also probes
    for a cloud server, which takes seconds when there's none)."""
    named = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if named:
        return Path(named).expanduser().is_file()
    folder = Path(os.environ.get("CLOUDSDK_CONFIG") or Path.home() / ".config" / "gcloud")
    return (folder / "application_default_credentials.json").is_file()


# ---------- The setup questions ----------

class Stop(Exception):
    pass


class Setup:
    def __init__(self, ask=input, secret=getpass.getpass, say=print, sh=subprocess.run, which=shutil.which):
        self.ask, self.secret, self.say, self.sh, self.which = ask, secret, say, sh, which
        self.path = home_settings()
        self.data = _read_yaml(self.path)
        self.cfg = Config()
        self.cfg.update(self.data)
        self.changes: dict = {}
        self.drop: set[str] = set()
        self.key: str | None = None  # a pasted key, saved at the end
        self.other: str | None = None  # another company than Anthropic; the key is for it
        self.forget = False

    def trial(self) -> Config:
        cfg = self.cfg.model_copy(deep=True)
        cfg.update(self.changes)
        for k in self.drop:
            setattr(cfg, k, Config.model_fields[k].default)
        return cfg

    def run(self) -> Path | None:
        self.say("NotesOS setup: four questions, about a minute. Nothing is saved until the end; Ctrl-C stops.")
        try:
            self.claude()
            if self.other:
                self.other_model()
            else:
                self.model_and_check()
            self.notes()
            self.tools()
        except (KeyboardInterrupt, EOFError):
            self.say("\nSetup stopped; nothing was saved. Run `notesos setup` any time.")
            return None
        return self.save()

    # -- helpers --

    def choose(self, options: list[str], default: int | None, keep: str = "") -> int:
        """1-based choice; 0 when Enter keeps what's there (`keep`)."""
        for i, text in enumerate(options, 1):
            self.say(f"    {i}. {text}")
        hint = keep or (f"Enter for {default}" if default else "")
        while True:
            answer = self.ask(f"  Number{f' ({hint})' if hint else ''} › ").strip()
            if not answer:
                if keep:
                    return 0
                if default:
                    return default
            elif answer.isdigit() and 1 <= int(answer) <= len(options):
                return int(answer)
            self.say(f"  Type a number from 1 to {len(options)}.")

    def yes(self, question: str, default: bool = True) -> bool:
        answer = self.ask(f"  {question} [{'Y/n' if default else 'y/N'}] › ").strip().lower()
        return default if not answer else answer.startswith("y")

    def can_brew(self) -> bool:
        return sys.platform == "darwin" and bool(self.which("brew"))

    # -- 1. Claude --

    def claude(self) -> None:
        self.say("\n1/4 · Which AI writes the notes")
        found = find_access(self.cfg)
        if found.how:
            self.say(f"  Found {found.says}.")
        else:
            self.say("  NotesOS works best with Claude: through Anthropic's API, billed to an Anthropic Console account "
                     "(separate from a claude.ai plan), or through Google Vertex AI.")
        options = [f"Paste an Anthropic API key (kept in {keys.where()})",
                   "Sign in to Anthropic in your browser (`ant auth login`; no key to copy)",
                   "Google Vertex AI (Claude through your Google Cloud project)",
                   "Another company (ChatGPT, Gemini, Amazon Bedrock, OpenRouter, Ollama, ...)"]
        while True:
            pick = self.choose(options, default=None if found.how else 1,
                               keep="Enter keeps it" if found.how else "")
            if pick == 0:
                if not self.cfg.is_claude:
                    self.other = self.cfg.company
                return
            if [None, self.paste_key, self.ant_login, self.vertex, self.company][pick]():
                return

    def paste_key(self) -> bool:
        self.say(f"  Create a key at {KEYS_URL} and copy it.")
        for _ in range(3):
            key = self.secret("  Paste the key (it won't show; Enter to go back) › ").strip()
            if not key:
                return False
            if not keys.KEY_SHAPE.fullmatch(key):
                self.say("  ✗ That doesn't look like an Anthropic API key (they start with sk-ant-).")
                continue
            try:
                free_check(keys.anthropic_client(api_key=key, max_retries=1))
            except Exception as e:  # noqa: BLE001
                import anthropic

                if not isinstance(e, anthropic.APIConnectionError):
                    self.say(f"  ✗ {explain(e)}")
                    continue
                self.say(f"  ! {explain(e)} The key is kept anyway; `notesos doctor` checks it later.")
            else:
                self.say("  ✓ Anthropic accepted the key.")
            self.key = key
            self.changes["provider"] = "anthropic"
            self.env_warning()
            return True
        return False

    def ant_login(self) -> bool:
        ant = self.which("ant")
        if not ant and self.can_brew() and self.yes("`ant`, Anthropic's command-line tool, isn't installed. "
                                                     "Install it with Homebrew (brew install anthropics/tap/ant)?"):
            self.sh(["brew", "install", "anthropics/tap/ant"])
            ant = self.which("ant")
        if not ant:
            self.say(f"  Install `ant` ({ANT_DOCS}), then choose this again; or paste an API key instead.")
            return False
        self.say("  A browser tab opens: sign in, pick the organization and workspace to bill, and approve.\n"
                 "  If you also use Claude Code: should it warn that its own login is ending, run /login there\n"
                 "  first, or Claude Code may switch to this sign-in and bill your Console organization.")
        if self.sh([ant, "auth", "login"]).returncode != 0:
            self.say("  ✗ The sign-in didn't finish.")
            return False
        import anthropic

        try:
            free_check(anthropic.Anthropic(max_retries=1))
            self.say("  ✓ Signed in.")
        except Exception as e:  # noqa: BLE001
            self.say(f"  ✗ {explain(e)}")
            return False
        self.changes["provider"] = "anthropic"
        if keys.saved_key() and self.yes(f"Remove the API key saved earlier in {keys.where()}, so this sign-in "
                                         "is used?"):
            self.forget = True
        self.env_warning()
        return True

    def env_warning(self) -> None:
        env = keys.env_credential()
        if env:
            self.say(f"  ! {env} is set in your environment and is used instead while it is. "
                     f"Remove it from your shell profile to use this.")

    def vertex(self) -> bool:
        guess = self.cfg.vertex_project
        if not guess and self.which("gcloud"):
            r = self.sh(["gcloud", "config", "get-value", "project"], capture_output=True, text=True)
            guess = (r.stdout or "").strip() or None
        project = self.ask(f"  Google Cloud project ID{f' (Enter for {guess})' if guess else ''} › ").strip() or guess
        if not project:
            return False
        region = self.ask(f"  Region (Enter for {self.cfg.vertex_region}) › ").strip() or self.cfg.vertex_region
        while True:
            creds = self.ask("  Service-account JSON file (Enter to use your gcloud login) › ").strip().strip("'\"")
            creds = creds.replace("\\ ", " ")
            if not creds or Path(creds).expanduser().is_file():
                break
            self.say(f"  ✗ No file at {creds}")
        self.changes.update(provider="vertex", vertex_project=project, vertex_region=region)
        if creds:
            self.changes["vertex_credentials"] = str(Path(creds).expanduser().resolve())
            return True
        self.drop.add("vertex_credentials")
        if not gcloud_login_ok():
            if self.which("gcloud") and self.yes("No Google Cloud login found. Sign in now "
                                                 "(gcloud auth application-default login)?"):
                self.sh(["gcloud", "auth", "application-default", "login"])
            if not gcloud_login_ok():
                self.say("  ! Still no Google Cloud login; run `gcloud auth application-default login` later.")
        return True

    def company(self) -> bool:
        self.say("  Which company?")
        pick = self.choose([what for _, what, _ in COMPANIES] + ["Another one", "Go back"], default=1)
        if pick == len(COMPANIES) + 2:
            return False
        if pick == len(COMPANIES) + 1:
            company, url, needs_key = self.ask("  Its name in Pydantic AI, e.g. groq or mistral › ").strip().lower(), "", True
            if not company:
                return False
        else:
            company, _, url = COMPANIES[pick - 1]
            needs_key = url is not None
        if needs_key:
            if url:
                self.say(f"  Create a key at {url} and copy it.")
            key = self.secret("  Paste the key (it won't show; Enter if it's in your environment or saved) › ").strip()
            if key and not keys.looks_like_key(key, company):
                self.say("  ✗ That doesn't look like an API key.")
                return False
            if key:
                self.key = keys.pending[company] = key
        self.other = company
        return True

    # -- 2. Model --

    def other_model(self) -> None:
        """A model from another company: typed in, since the list changes all the time."""
        from .ask import money
        from .llm import rough_plan
        from .models import NAMES
        from pydantic_ai.models import known_model_names

        self.say(f"\n2/4 · Which {NAMES.get(self.other, self.other)} model writes the notes")
        self.say("  It has to read images and follow a fixed answer format; a test message checks the format.")
        known = [m.partition(":")[2] for m in known_model_names() if m.startswith(self.other + ":")]
        if known:
            self.say("  For example: " + ", ".join(known[:8]))
        now = self.cfg.model.partition(":")[2] if self.cfg.company == self.other else ""
        for _ in range(3):
            name = self.ask(f"  Model name{f' (Enter for {now})' if now else ''} › ").strip() or now
            if not name:
                continue
            self.changes["model"] = name if name.startswith(self.other + ":") else f"{self.other}:{name}"
            trial = self.trial()
            plan = rough_plan(3600, trial)
            self.say(f"  An hour of video costs roughly {money(plan.low)}–{money(plan.high)}." if plan.priced else
                     "  No price is known for this model; add it under `prices:` to see costs.")
            if not self.yes("Send a tiny test message to check it? It costs well under $0.01."):
                return
            try:
                test_message(trial)
            except Exception as e:  # noqa: BLE001 - shown; the settings are kept
                self.say(f"  ✗ {explain(e)}")
                if self.yes("Try another model name?"):
                    continue
            else:
                self.say(f"  ✓ {trial.model} is ready.")
            return
        if "model" not in self.changes:
            raise EOFError

    def model_and_check(self) -> None:
        from .ask import MODELS, money
        from .llm import rough_plan

        names = [m for m, _ in MODELS]
        for _ in range(3):
            self.say("\n2/4 · Which Claude model writes the notes")
            trial = self.trial()
            self.say("  What an hour of video costs, at list prices:")
            options = []
            for model, what in MODELS:
                p = rough_plan(3600, trial.model_copy(update={"model": model}))
                options.append(f"{model:<18} {money(p.low)}–{money(p.high)}  {what}")
            current = self.changes.get("model") or self.data.get("model")
            default = names.index(current) + 1 if current in names else 1
            self.changes["model"] = names[self.choose(options, default) - 1]
            if self.check_model():
                return

    def check_model(self) -> bool:
        """False to choose again (the model isn't available)."""
        import anthropic

        trial = self.trial()
        try:
            if trial.provider == "vertex":
                if not trial.vertex_credentials and not gcloud_login_ok():
                    return True  # nothing to test with yet (said above)
                if not self.yes("Send a tiny test message to check Claude on Vertex AI? It costs well "
                                "under $0.01."):
                    return True
                test_message(trial)
            else:
                client = (anthropic.Anthropic(max_retries=1) if self.forget
                          else keys.anthropic_client(api_key=self.key, max_retries=1))
                free_check(client, trial.model)
        except anthropic.NotFoundError:
            where = "in this Google Cloud project (enable it in Vertex AI Model Garden)" \
                if trial.provider == "vertex" else "to this account"
            self.say(f"  ✗ {trial.model} isn't available {where}. Choose another.")
            return False
        except Exception as e:  # noqa: BLE001 - shown; setup still saves
            self.say(f"  ! {explain(e)} Settings are saved anyway; `notesos doctor` checks again.")
            return True
        self.say(f"  ✓ Claude is ready: {trial.model} answered.")
        return True

    # -- 3. Notes folder --

    def notes(self) -> None:
        self.say("\n3/4 · Where notes go")
        library = library_dir()
        options = ["Next to each video file (for a YouTube link: the folder you run notesos in)",
                   f"One folder for all notes: {_pretty(library)}",
                   "Another folder"]
        now = self.data.get("output_dir")
        default = 1 if not now else 2 if Path(now).expanduser() == library else 3
        if default == 3:
            options[2] += f" (now {now})"
        pick = self.choose(options, default)
        if pick == 1:
            self.drop.add("output_dir")
            self.changes.pop("output_dir", None)
            return
        if pick == 2:
            folder = library
        else:
            answer = self.ask("  Folder › ").strip().strip("'\"").replace("\\ ", " ")
            folder = Path(answer).expanduser().resolve() if answer else Path(now or library).expanduser()
        self.changes["output_dir"] = _pretty(folder)
        self.drop.discard("output_dir")

    # -- 4. Video tools --

    def tools(self) -> None:
        self.say("\n4/4 · Video tools")
        missing = [t for t in ("ffmpeg", "ffprobe") if not self.which(t)]
        if not missing:
            self.say("  ✓ ffmpeg is installed.")
        elif self.can_brew() and self.yes("ffmpeg (needed to read videos) isn't installed. Install it with "
                                          "Homebrew (brew install ffmpeg)?"):
            self.sh(["brew", "install", "ffmpeg"])
        else:
            self.say("  ✗ ffmpeg is needed to read videos. " + _install_hint("ffmpeg"))
        if self.which("tesseract"):
            self.say("  ✓ tesseract is installed (screenshots with readable text rank higher).")
        elif self.can_brew() and self.yes("Optional: tesseract helps pick screenshots full of text (slides, "
                                          "code). Install it (brew install tesseract)?", default=False):
            self.sh(["brew", "install", "tesseract"])

    # -- Save --

    def save(self) -> Path:
        data = {**self.data, **self.changes}
        for k in self.drop:
            data.pop(k, None)
        Config().update(data)  # raises before anything is written if a value is wrong
        if self.key:
            keys.save_key(self.key, self.other or "anthropic")
            self.say(f"\n✓ API key saved in {keys.where(self.other or 'anthropic')}")
        if self.forget:
            keys.forget_key()
            self.say(f"✓ Removed the API key from {keys.where()}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(HEADER + (yaml.safe_dump(data, sort_keys=False, allow_unicode=True) if data else ""))
        self.say(f"✓ Settings saved in {_pretty(self.path)}")
        project = project_dir()
        if project:
            self.say(f"  In {project}, its own config.yaml is used instead.")
        self.say("\nReady. Run `notesos`, then paste a YouTube link or drop a video file.")
        return self.path


def first_run(ask=input, say=print, **kw) -> None:
    """Offer setup the first time; a "no" leaves an empty settings file so it isn't asked again."""
    say("Welcome to NotesOS. First, a one-minute setup: which AI to use, and where notes go.")
    setup = Setup(ask=ask, say=say, **kw)
    if setup.yes("Set up now?"):
        setup.run()
        return
    home_settings().parent.mkdir(parents=True, exist_ok=True)
    home_settings().write_text(HEADER)
    say("Skipped. Run `notesos setup` any time; `notesos doctor` shows what's missing.")


# ---------- Doctor ----------

@dataclass
class Check:
    state: str  # ok, warn, fail, info
    name: str
    detail: str
    fix: str = ""

    def line(self) -> str:
        mark = {"ok": "✓", "warn": "!", "fail": "✗", "info": "·"}[self.state]
        return f"{mark} {self.name:<13} {self.detail}" + (f"\n  {'':<13} → {self.fix}" if self.fix else "")


def checks(cfg: Config, settings: Path, call: bool = False, which=None):
    """Each check as it finishes (the Claude one needs the network)."""
    from . import usage

    which = which or shutil.which
    if settings.exists():
        yield Check("ok", "Settings", _pretty(settings))
    else:
        yield Check("info", "Settings", f"built-in defaults (no {_pretty(settings)})", "notesos setup")

    missing = [t for t in ("ffmpeg", "ffprobe") if not which(t)]
    yield (Check("fail", "ffmpeg", "not found: needed to read videos", _install_hint("ffmpeg", short=True))
           if missing else Check("ok", "ffmpeg", which("ffmpeg")))

    try:
        from yt_dlp.version import __version__ as ytv

        age = (time.time() - time.mktime(time.strptime(".".join(ytv.split(".")[:3]), "%Y.%m.%d"))) / 86400
        yield (Check("warn", "yt-dlp", f"{ytv}, {age:.0f} days old: YouTube changes often and old versions "
                     "stop downloading", "notesos update")
               if age > 120 else Check("ok", "yt-dlp", ytv))
    except (ImportError, ValueError):
        yield Check("fail", "yt-dlp", "not installed", "reinstall NotesOS")

    try:
        import faster_whisper

        yield Check("ok", "Whisper", f"faster-whisper {faster_whisper.__version__} (for videos without captions)")
    except ImportError:
        yield Check("fail", "Whisper", "faster-whisper isn't installed", "reinstall NotesOS")

    yield (Check("ok", "tesseract", which("tesseract")) if which("tesseract") else
           Check("info", "tesseract", "not installed (optional: ranks screenshots by readable text)",
                 _install_hint("tesseract", short=True)))

    yield claude_check(cfg, call)
    if usage.price(cfg.model, cfg.prices) is None:
        yield Check("warn", "Prices", f"no price known for {cfg.model}, so costs can't be estimated",
                    f"add it under `prices:` in {_pretty(settings)}")
    if cfg.company == "anthropic" and os.environ.get("ANTHROPIC_BASE_URL"):
        yield Check("info", "API address", "ANTHROPIC_BASE_URL is set, so requests go there "
                    "instead of api.anthropic.com")

    yield folder_check("Cache", cfg.jobs_dir)
    if cfg.output_dir:
        yield folder_check("Notes", cfg.output_dir)
    else:
        yield Check("ok", "Notes", "next to each video file; for a link, the current folder; browser "
                    f"lessons in {_pretty(library_dir())}")
    if cfg.youtube_login:
        yield Check("info", "YouTube", f"uses your {cfg.youtube_login} sign-in for restricted videos")


def claude_check(cfg: Config, call: bool) -> Check:
    if not cfg.is_claude:
        return other_check(cfg, call)
    found = find_access(cfg)
    if not found.how:
        return Check("fail", "Claude", "no API key or sign-in found", "notesos setup")
    try:
        if cfg.provider == "vertex":
            if cfg.vertex_credentials and not Path(cfg.vertex_credentials).expanduser().is_file():
                return Check("fail", "Claude", f"credentials file not found: {cfg.vertex_credentials}",
                             "notesos setup")
            if not cfg.vertex_credentials and not gcloud_login_ok():
                return Check("fail", "Claude", "Vertex AI, but no Google Cloud login on this machine",
                             "gcloud auth application-default login")
            if not call:
                return Check("ok", "Claude", f"{found.says}, model {cfg.model}; not tested",
                             "notesos doctor --call sends a tiny test message (well under $0.01)")
        else:
            from .keys import anthropic_client

            free_check(anthropic_client(max_retries=1), cfg.model)
        if call:
            test_message(cfg)
    except Exception as e:  # noqa: BLE001
        fix = "notesos setup"
        if found.how == "env":
            fix = f"fix or unset {keys.env_credential()}, or run notesos setup"
        return Check("fail", "Claude", f"{found.says}: {explain(e)}", fix)
    return Check("ok", "Claude", f"{found.says}; {cfg.model} " + ("answered a test message" if call else "available"))


def other_check(cfg: Config, call: bool) -> Check:
    from .models import NotesError, company_name, connect

    try:
        connect(cfg)
        if call:
            test_message(cfg)
    except NotesError as e:
        return Check("fail", "AI model", str(e).splitlines()[0], "notesos setup")
    if call:
        return Check("ok", "AI model", f"{company_name(cfg)}; {cfg.model} answered a test message")
    return Check("ok", "AI model", f"{company_name(cfg)}, model {cfg.model}; not tested",
                 "notesos doctor --call sends a tiny test message (well under $0.01)")


def folder_check(name: str, folder: Path) -> Check:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError as e:
        return Check("fail", name, f"can't write to {_pretty(folder)}: {e.strerror}")
    free = shutil.disk_usage(folder).free / 1e9
    if free < 2:
        return Check("warn", name, f"{_pretty(folder)}: only {free:.1f} GB free (videos need room)")
    return Check("ok", name, f"{_pretty(folder)} ({free:.0f} GB free)")


def doctor(cfg: Config, settings: Path, say=print, call: bool = False) -> bool:
    """Print the checks; False if any failed."""
    ok = True
    for c in checks(cfg, settings, call):
        say(c.line())
        ok = ok and c.state != "fail"
    say("All set." if ok else "Fix the ✗ lines above, then run `notesos doctor` again.")
    return ok


def _install_hint(tool: str, short: bool = False) -> str:
    if sys.platform == "darwin":
        return f"brew install {tool}" if short else f"Install Homebrew (https://brew.sh), then: brew install {tool}"
    if sys.platform.startswith("linux"):
        return f"sudo apt install {tool if tool != 'tesseract' else 'tesseract-ocr'}  (or your system's installer)"
    return f"install {tool} and put it on your PATH"


def _pretty(path: Path) -> str:
    path = Path(path)
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)
