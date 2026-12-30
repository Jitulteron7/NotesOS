"""`notesos` with nothing after it: a prompt to paste links or drop video files into.

    › ~/Downloads/lecture.mp4                  make notes (several at once: separate them by spaces)
    › /model                                   change a setting for this session
    › /open                                    open the last notes

Settings changed here last for the session; config.yaml stays as it is.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse

from .approval import NotApproved
from .config import Config, home_dir
from .util import fmt_ts, read_json

BROWSERS = ["chrome", "safari", "firefox", "edge", "brave", "chromium", "opera", "vivaldi"]
STYLES = ["study", "summary", "cheatsheet"]


@dataclass
class Command:
    name: str
    args: str
    help: str


COMMANDS = [
    Command("help", "", "this list"),
    Command("model", "[name]", "which model writes the notes (with prices); company:model for others"),
    Command("style", "[study|summary|cheatsheet]", "kind of notes"),
    Command("language", "[name|auto]", "write the notes in this language"),
    Command("batch", "", "turn half-price batch mode on or off"),
    Command("youtube-login", "[browser|off]", "reuse a browser's YouTube sign-in"),
    Command("settings", "", "what's in use now and where notes go"),
    Command("history", "", "videos you've made notes for"),
    Command("open", "[number]", "open the last notes (or one from /history)"),
    Command("redo", "<number>", "write the notes for a /history video again"),
    Command("cost", "", "what the AI has cost so far"),
    Command("setup", "", "AI company, model, where notes go (saved)"),
    Command("doctor", "", "check that everything is in place"),
    Command("clear", "", "clear the screen"),
    Command("exit", "", "quit (or Ctrl-D)"),
]
COMMAND_NAMES = {c.name for c in COMMANDS}
ALIASES = {"quit": "exit", "q": "exit", "bye": "exit", "cls": "clear", "?": "help"}
# Typed out of habit from a terminal: say where they are instead of "not a file".
SHELL_WORDS = {"ls", "ll", "dir", "cd", "pwd", "cat", "rm", "mv", "cp", "mkdir", "echo", "sudo",
               "git", "python", "python3", "pip", "brew", "notesos", "vim", "nano", "code", "man", "which"}


# ---------- Reading what was typed ----------

def parse_sources(line: str) -> tuple[list[str], list[str]]:
    """Links and files in a line, as typed, pasted or dropped from Finder: quoted, with escaped
    spaces, or as file:// URLs. Returns (sources, problems)."""
    line = line.strip()
    try:
        words = shlex.split(line)
    except ValueError:  # an unmatched quote: take the line as one path
        words = [line.strip("'\"")]
    if len(words) > 1 and Path(line).expanduser().exists():
        words = [line]  # a path with unescaped spaces
    sources, problems = [], []
    for word in words:
        if word.startswith("file://"):
            word = unquote(urlparse(word).path)
        if word.startswith(("http://", "https://")):
            sources.append(word)
            continue
        path = Path(word).expanduser()
        if path.is_file():
            sources.append(str(path.resolve()))
        elif path.is_dir():
            problems.append(f"{word} is a folder; drop a video file from it")
        else:
            problems.append(f"Not a link or a file: {word}")
    return sources, problems


# ---------- The shell ----------

class Shell:
    def __init__(self, cfg: Config, make_notes: Callable[[str, Config], Path], say=print,
                 ask=input, open_path=None, config: Path | None = None, clear=None):
        self.cfg = cfg
        self.config = config  # the -c file, if one was named
        self.make_notes = make_notes  # (source, cfg) -> notes path; raises on failure
        self.say = say
        self.ask = ask
        self.open_path = open_path or _open
        self.clear = clear or (lambda: None)
        self.last: Path | None = None

    # One line typed at the prompt. Returns False to quit.
    def handle(self, line: str) -> bool:
        line = line.strip()
        if not line:
            return True
        first = line.split()[0]
        # /model is a command; /Users/me/talk.mp4 (a dropped file) is not.
        if first.startswith("/") and "/" not in first[1:] and not Path(first).exists():
            name, _, arg = line[1:].partition(" ")
            return self.command(name.lower(), arg.strip())
        # Commands typed without the slash ("help", "exit", "clear"), unless a file has that name.
        word = first.lower()
        if not Path(first).expanduser().exists():
            if word in COMMAND_NAMES or word in ALIASES:
                name, _, arg = line.partition(" ")
                return self.command(ALIASES.get(word, word), arg.strip())
            if word == "notesos" and " " in line:  # "notesos talk.mp4", typed out of habit
                return self.handle(line.partition(" ")[2])
            if word in SHELL_WORDS and len(line.split()) <= 2:
                self.say(f"{first} is a terminal command; this prompt takes YouTube links and video files. "
                         "/help lists what it can do; /exit goes back to the terminal.")
                return True
        sources, problems = parse_sources(line)
        for p in problems:
            self.say(f"✗ {p}")
        if problems and not sources:
            self.say("  Paste a YouTube link or drop a video file here, or type /help.")
        for i, source in enumerate(sources, 1):
            if len(sources) > 1:
                self.say(f"\nVideo {i} of {len(sources)}")
            self.run(source, **({"first": i == 1, "videos": len(sources)} if len(sources) > 1 else {}))
        return True

    def run(self, source: str, **kw) -> None:
        try:
            self.last = self.make_notes(source, self.cfg, **kw)
            self.say("  /open to read them")
        except KeyboardInterrupt:
            self.say("\nStopped. Paste it again to carry on from where it stopped; finished steps are saved.")
        except NotApproved:
            self.say("Not started; nothing was spent. Paste it again when you want the notes.")
        except Exception as e:  # noqa: BLE001 - shown, and the prompt carries on
            self.say(f"✗ {e}")

    def command(self, name: str, arg: str) -> bool:
        name = ALIASES.get(name, name)
        if name == "exit":
            return False
        fn = getattr(self, "cmd_" + name.replace("-", "_"), None)
        if fn is None:
            close = [c.name for c in COMMANDS if c.name.startswith(name[:2])] if name else []
            self.say(f"Unknown command /{name}." + (f" Did you mean /{close[0]}?" if close else "")
                     + " /help lists them.")
            return True
        fn(arg)
        return True

    # ---------- Commands ----------

    def cmd_clear(self, arg: str) -> None:
        self.clear()

    def cmd_help(self, arg: str) -> None:
        self.say("Paste a YouTube link or drop a video file, then press Enter. Several at once: separate them "
                 "with spaces.\n")
        for c in COMMANDS:
            self.say(f"  /{c.name:<14} {c.args:<28} {c.help}")
        self.say("\nSettings changed here last for this session.")

    def cmd_model(self, arg: str) -> None:
        from .ask import MODELS, money
        from .llm import rough_plan

        names = [m for m, _ in MODELS]
        if not arg:
            self.say("Price for an hour of video:")
            for i, (model, what) in enumerate(MODELS, 1):
                p = rough_plan(3600, self.cfg.model_copy(update={"model": model}))
                here = "  (current)" if model == self.cfg.model else ""
                self.say(f"  {i}. {model:<20} {money(p.low)}–{money(p.high)}  {what}{here}")
            arg = self.ask("Model number or name (Enter to keep) › ").strip()
            if not arg:
                return
        if arg.isdigit() and 1 <= int(arg) <= len(names):
            arg = names[int(arg) - 1]
        self.set(model=arg)

    def cmd_style(self, arg: str) -> None:
        if arg not in STYLES:
            self.say(f"Style is {self.cfg.style}. Choose: " + ", ".join(STYLES))
            return
        self.set(style=arg)

    def cmd_language(self, arg: str) -> None:
        if not arg:
            self.say(f"Notes are written in {self.cfg.notes_language or 'the video’s own language'}. "
                     "/language English, or /language auto")
            return
        if arg.lower() == "auto":
            self.cfg.notes_language = None  # update() would skip None
            self.say("✓ Notes in the video's own language")
        else:
            self.set(notes_language=arg)

    def cmd_batch(self, arg: str) -> None:
        if self.cfg.batch:
            self.set(batch=False)
            return
        from .batch import NO_KEY, make_batch_client

        try:
            make_batch_client()
        except RuntimeError:
            self.say(f"✗ {NO_KEY}")
            return
        self.set(batch=True)
        self.say("  Sections go to Claude as a batch at half price; most finish within an hour.")

    def cmd_youtube_login(self, arg: str) -> None:
        arg = arg.lower()
        if arg == "off":
            self.cfg.youtube_login = None
            self.say("✓ Not using a browser's YouTube sign-in")
            return
        if arg not in BROWSERS:
            now = self.cfg.youtube_login or "off"
            self.say(f"YouTube sign-in: {now}. For age-restricted or members-only videos, or when YouTube asks "
                     "to confirm you're not a bot, reuse a browser where you're signed in to YouTube:\n"
                     "  /youtube-login chrome   (or " + ", ".join(BROWSERS[1:5]) + ")\n"
                     "It's read on this machine when a video downloads; nothing is typed or stored. "
                     "Your Mac may ask to allow access to the browser's saved data.")
            return
        self.set(youtube_login=arg)

    def cmd_settings(self, arg: str) -> None:
        from .models import company_name

        c = self.cfg
        where = (str(c.output_dir) if c.output_dir else "next to the video file; for a link, " + str(Path.cwd()))
        rows = [
            ("Model", f"{c.model} · effort {c.effort}" + (" · batch (half price)" if c.batch else "")),
            ("Served by", {"vertex": "Vertex AI", "anthropic": "Anthropic API"}.get(c.company) or company_name(c)),
            ("Notes", f"{c.style} · {c.notes_language or 'video’s language'} · {', '.join(c.format)}"),
            ("Screenshots", c.screenshots),
            ("Notes go to", where),
            ("YouTube sign-in", c.youtube_login or "off"),
            ("Ask above", f"${c.cost_warn_usd:g}" if c.cost_warn_usd else "never"),
            ("Cache", str(c.jobs_dir)),
        ]
        for k, v in rows:
            self.say(f"  {k:<16} {v}")

    def cmd_history(self, arg: str) -> None:
        items = history(self.cfg)
        if not items:
            self.say("No notes yet. Paste a YouTube link or drop a video file.")
            return
        for i, h in enumerate(items, 1):
            when = time.strftime("%b %d", time.localtime(h["time"]))
            self.say(f"  {i:>2}. {h['title'][:60]:<60} {fmt_ts(h['duration']):>8}  {when}")
        self.say("/open <number> to read · /redo <number> to write the notes again")

    def cmd_open(self, arg: str) -> None:
        path = self.last
        if arg:
            item = self._pick(arg)
            if not item:
                return
            path = Path(item["notes_path"])
        elif path is None:
            items = history(self.cfg)
            path = Path(items[0]["notes_path"]) if items else None
        if path is None or not path.exists():
            self.say("No notes to open yet.")
            return
        self.say(f"  {path}")
        self.open_path(path)

    def cmd_redo(self, arg: str) -> None:
        item = self._pick(arg)
        if item:
            self.run(item["source"], redo_notes=True)

    def cmd_cost(self, arg: str) -> None:
        from .cli import print_costs

        print_costs(self.cfg, arg or None)

    def cmd_setup(self, arg: str) -> None:
        from .setup import Setup

        try:
            saved = Setup(ask=self.ask, say=self.say).run()
        except ValueError as e:
            self.say(f"✗ {e}")
            return
        if saved:
            try:
                self.cfg = Config.locate(self.config)
            except ValueError as e:
                self.say(f"✗ {e}")
                return
            self.say("Settings reloaded (changes made with / commands this session are reset).")

    def cmd_doctor(self, arg: str) -> None:
        from .config import settings_file
        from .setup import doctor

        doctor(self.cfg, settings_file(self.config), say=self.say, call=arg == "--call")

    # ---------- Helpers ----------

    def set(self, **change) -> None:
        try:
            self.cfg.update(change)
        except ValueError as e:
            self.say(f"✗ {e}")
            return
        for k, v in change.items():
            self.say(f"✓ {k.replace('_', ' ')}: {v}")

    def _pick(self, arg: str) -> dict | None:
        items = history(self.cfg)
        if not arg.isdigit() or not 1 <= int(arg) <= len(items):
            self.say("Give a number from /history." if items else "No notes yet.")
            return None
        return items[int(arg) - 1]


def history(cfg: Config, limit: int = 20) -> list[dict]:
    """Videos made into notes with the CLI, newest first (captured lessons are in the browser popup)."""
    out = []
    for marker in cfg.jobs_dir.glob("*/notes.json"):
        job = marker.parent
        try:
            done, src = read_json(marker), read_json(job / "source.json")
        except (OSError, ValueError):
            continue
        if src.get("kind") == "capture" or not Path(done["notes_path"]).exists():
            continue
        source = src.get("url") or src.get("video_path")
        out.append({"title": src.get("title") or job.name, "duration": src.get("duration") or 0,
                    "time": done.get("time", 0), "notes_path": done["notes_path"], "source": source})
    return sorted(out, key=lambda h: -h["time"])[:limit]


def _open(path: Path) -> None:
    opener = {"darwin": ["open"], "win32": ["cmd", "/c", "start", ""]}.get(sys.platform, ["xdg-open"])
    try:
        subprocess.run([*opener, str(path)], check=False, capture_output=True)
    except FileNotFoundError:
        import webbrowser

        webbrowser.open(path.as_uri())


# ---------- The prompt itself ----------

def banner(cfg: Config) -> str:
    return (f"NotesOS · {cfg.model} · {cfg.style} notes\n"
            "Paste a YouTube link or drop a video file here, then press Enter.\n"
            "/help for commands · Ctrl-D to quit")


def main(cfg: Config, make_notes, config: Path | None = None) -> None:
    """The interactive prompt (prompt_toolkit), for a terminal."""
    import os

    # Some terminals (editor and app panels) don't answer cursor-position requests, and prompt_toolkit
    # then prints a warning. It only uses them to place the completion menu, so don't ask.
    os.environ.setdefault("PROMPT_TOOLKIT_NO_CPR", "1")
    from prompt_toolkit import PromptSession
    from prompt_toolkit.completion import Completer, Completion, PathCompleter
    from prompt_toolkit.history import FileHistory
    from rich.console import Console
    from rich.panel import Panel

    class Complete(Completer):
        paths = PathCompleter(expanduser=True)

        def get_completions(self, document, event):
            text = document.text_before_cursor
            if text.startswith("/") and " " not in text:
                for c in COMMANDS:
                    if c.name.startswith(text[1:]):
                        yield Completion("/" + c.name, start_position=-len(text), display_meta=c.help)
            elif not text.startswith("/") and not text.startswith(("http://", "https://")):
                yield from self.paths.get_completions(document, event)

    console = Console()
    console.print(Panel(banner(cfg), border_style="cyan", expand=False), highlight=False)
    home_dir().mkdir(parents=True, exist_ok=True)
    session = PromptSession(history=FileHistory(str(home_dir() / "history")), completer=Complete(),
                            complete_while_typing=False)
    shell = Shell(cfg, make_notes, say=lambda s: console.print(s, highlight=False, markup=False, soft_wrap=True),
                  ask=lambda q: session.prompt(q), config=config,
                  clear=lambda: (console.clear(), console.print(Panel(banner(shell.cfg), border_style="cyan",
                                                                         expand=False), highlight=False)))
    while True:
        try:
            line = session.prompt("› ")
        except KeyboardInterrupt:
            continue  # Ctrl-C clears the line
        except EOFError:
            break
        if not shell.handle(line):
            break
        console.print()
