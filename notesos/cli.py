import os
import signal
import sys
from pathlib import Path
from typing import Annotated, Optional

import typer
from typer.core import TyperGroup

from . import progress
from .config import Chapters, Config, Effort, Screenshots, Style
from .approval import Approval, NotApproved
from .models import NotesError, SignInError
from .pipeline import run, run_captured


class _DefaultToMake(TyperGroup):
    """`notesos <url or file>` is short for `notesos make <url or file>`."""

    def parse_args(self, ctx, args):
        if args and args[0] not in self.commands and args[0] not in (*ctx.help_option_names, "--version", "-V"):
            args = ["make", *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    cls=_DefaultToMake,
    add_completion=False,
    invoke_without_command=True,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="Turn a YouTube video or local video file into Markdown notes with screenshots: "
         "`notesos <url or file>`, or just `notesos` for a prompt to paste links into.",
)


def _show_version(value: bool) -> None:
    if value:
        from .update import version_text

        print(f"notesos {version_text()}")
        raise typer.Exit()


@app.callback()
def _start(
    ctx: typer.Context,
    version: Annotated[bool, typer.Option("--version", "-V", is_eager=True, callback=_show_version,
                                          help="show the version and exit")] = False,
):
    """With nothing after `notesos`: the interactive prompt in a terminal, this help otherwise."""
    if ctx.invoked_subcommand is None:
        if sys.stdin.isatty() and sys.stdout.isatty():
            _shell(None)
        else:
            print(ctx.get_help())

ConfigFile = Annotated[Optional[Path], typer.Option(
    "-c", "--config", help="settings file (default: ./config.yaml if there is one, else ~/.notesos/config.yaml)")]
OutputDir = Annotated[Optional[Path], typer.Option("-o", "--output-dir", help="where to write notes (default: next to the video file, or the current folder for a link)")]
StyleOpt = Annotated[Optional[Style], typer.Option("-s", "--style")]
ScreenshotsOpt = Annotated[Optional[Screenshots], typer.Option("--screenshots")]
FormatOpt = Annotated[Optional[str], typer.Option(
    "-f", "--format", help="output layout(s), comma-separated: book, page, markdown, chapters-md (default: book)")]
ChaptersOpt = Annotated[Optional[Chapters], typer.Option(
    "--chapters", help="split chapters by time/YouTube chapters, or let the AI group them by topic")]
SectionMinutes = Annotated[Optional[float], typer.Option("--section-minutes")]
ModelOpt = Annotated[Optional[str], typer.Option("--model", help="model that writes the notes: a Claude model, or company:model such as openai:… or google:… "
                                        "(default: claude-sonnet-5-5)")]
EffortOpt = Annotated[Optional[Effort], typer.Option("--effort")]
NotesLanguage = Annotated[Optional[str], typer.Option(
    "--notes-language", help="write notes in this language, e.g. English")]
WhisperModel = Annotated[Optional[str], typer.Option(
    "--whisper-model", help="Whisper size when transcribing: tiny, base, small, medium, large-v3")]
RedoNotes = Annotated[bool, typer.Option("--redo-notes", help="keep download and transcript, rewrite the notes")]
YoutubeLogin = Annotated[Optional[str], typer.Option(
    "--youtube-login", metavar="BROWSER",
    help="reuse this browser's YouTube sign-in (chrome, safari, firefox, edge, brave) for age-restricted, "
         "members-only or 'not a bot' videos")]
Batch = Annotated[Optional[bool], typer.Option(
    "--batch", help="half price: send the sections as one batch to Anthropic's API and wait for it "
                    "(usually under an hour; needs ANTHROPIC_API_KEY or `ant auth login`)")]


Yes = Annotated[bool, typer.Option("-y", "--yes", help="make the notes without asking; the cost and time are still shown")]


class _Confirmer:
    """The answer to "make these notes?" for one command: asked in a terminal, --yes for scripts."""

    def __init__(self, cfg: Config, yes: bool = False, videos: int = 1):
        self.cfg, self.yes, self.videos = cfg, yes, videos

    def __call__(self, plan) -> bool | dict:
        from .ask import cost_screen, describe

        if self.yes:
            for line in describe(plan):
                progress.log(line)
            return True
        with progress.paused():
            _forget_typed_keys()
            print("\a", end="", flush=True)  # the question may come long after the start
            answer = cost_screen(plan, self.cfg, more=self.videos > 1)
        if answer == {"all": True}:
            self.yes = True
            return True
        return answer


def _confirmer(cfg: Config, yes: bool, videos: int = 1):
    """None when there is nobody to ask: then the estimate is shown and nothing is paid for."""
    if yes or (sys.stdin.isatty() and sys.stdout.isatty()):
        return _Confirmer(cfg, yes, videos)
    return None


def _forget_typed_keys() -> None:
    """Keys pressed while the video was downloading must not answer the question."""
    try:
        import termios

        termios.tcflush(sys.stdin, termios.TCIFLUSH)
    except (ImportError, OSError, ValueError):  # Windows, or not a real terminal
        pass


def _first_run(config: Path | None) -> None:
    """Offer setup the first time NotesOS runs in a terminal."""
    if sys.stdin.isatty() and sys.stdout.isatty():
        from .setup import first_run, needs_setup

        if needs_setup(config):
            first_run()
            print()


def _load(config: Path, **overrides) -> Config:
    try:
        cfg = Config.locate(config)
        cfg.update(overrides)
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="settings") from None
    return cfg


@app.command()
def make(
    sources: Annotated[list[str], typer.Argument(help="YouTube URL(s) or video file path(s)")],
    config: ConfigFile = None, output_dir: OutputDir = None, style: StyleOpt = None,
    screenshots: ScreenshotsOpt = None, format: FormatOpt = None, chapters: ChaptersOpt = None,
    section_minutes: SectionMinutes = None, model: ModelOpt = None, effort: EffortOpt = None,
    notes_language: NotesLanguage = None, whisper_model: WhisperModel = None, redo_notes: RedoNotes = False,
    batch: Batch = None, youtube_login: YoutubeLogin = None,
    fresh: Annotated[bool, typer.Option("--fresh", help="ignore all cached work for these videos")] = False,
    yes: Yes = False,
):
    """Make notes from YouTube videos or video files (`make` can be left out)."""
    _first_run(config)
    cfg = _load(config, output_dir=output_dir, style=style, screenshots=screenshots, format=format,
                chapters=chapters, section_minutes=section_minutes, model=model, effort=effort,
                notes_language=notes_language, whisper_model=whisper_model, batch=batch,
                youtube_login=youtube_login)
    confirm = _confirmer(cfg, yes, len(sources))
    _run_all(sources, cfg, lambda s: run(s, cfg, fresh=fresh, redo_notes=redo_notes, confirm=confirm))


@app.command()
def finish(
    sources: Annotated[list[str], typer.Argument(metavar="JOB...", help="captured job id (cap-...) or its folder in jobs/")],
    config: ConfigFile = None, output_dir: OutputDir = None, style: StyleOpt = None,
    screenshots: ScreenshotsOpt = None, format: FormatOpt = None, chapters: ChaptersOpt = None,
    section_minutes: SectionMinutes = None, model: ModelOpt = None, effort: EffortOpt = None,
    notes_language: NotesLanguage = None, whisper_model: WhisperModel = None, redo_notes: RedoNotes = False,
    batch: Batch = None, yes: Yes = False,
):
    """Make notes for lesson(s) captured while watching in the browser."""
    # Captured lessons can't be fetched again, so there is no --fresh here.
    cfg = _load(config, output_dir=output_dir, style=style, screenshots=screenshots, format=format,
                chapters=chapters, section_minutes=section_minutes, model=model, effort=effort,
                notes_language=notes_language, whisper_model=whisper_model, batch=batch)
    confirm = _confirmer(cfg, yes, len(sources))
    _run_all(sources, cfg, lambda s: run_captured(s, cfg, redo_notes=redo_notes, confirm=confirm))


def _run_all(sources: list[str], cfg: Config, make_notes) -> None:
    with progress.live():
        _run_each(sources, cfg, make_notes)


def _run_each(sources: list[str], cfg: Config, make_notes) -> None:
    failed = waiting = 0
    for i, source in enumerate(sources, 1):
        if len(sources) > 1:
            progress.log(f"Video {i} of {len(sources)}: {source}")
        try:
            make_notes(source)
        except SignInError as e:
            print(f"✗ {e}", file=sys.stderr)
            raise typer.Exit(2)
        except NotApproved as e:
            waiting += not e.asked
            _say_not_approved(e)
        except (NotesError, RuntimeError, FileNotFoundError) as e:
            print(f"✗ {source}: {e}", file=sys.stderr)
            failed += 1
        except KeyboardInterrupt:
            print("\nStopped. Rerun the same command to resume; finished steps are saved"
                  + (" (a batch keeps running at Anthropic and is picked up again)." if cfg.batch else "."),
                  file=sys.stderr)
            # Python waits for Claude calls already under way so their notes are saved;
            # a second Ctrl-C quits at once.
            signal.signal(signal.SIGINT, lambda *_: os._exit(130))
            raise typer.Exit(130)
    if failed:
        raise typer.Exit(1)
    if waiting:
        raise typer.Exit(NEEDS_YES)


NEEDS_YES = 3  # exit code: the notes wait for a --yes (nobody was there to ask)


def _say_not_approved(e: NotApproved) -> None:
    from .ask import describe

    if not e.asked:
        for line in describe(e.plan):
            print(line)
    print(e, flush=True)


@app.command()
def shell(config: ConfigFile = None):
    """The interactive prompt: paste links or drop video files; /help for commands."""
    _shell(config)


def _shell(config: Path | None) -> None:
    from . import shell as sh

    _first_run(config)
    cfg = _load(config)

    asking: list = []  # one confirmer for videos pasted together, so "yes to all" carries over

    def make_notes(source: str, cfg: Config, redo_notes: bool = False, first: bool = True, videos: int = 1) -> Path:
        if first:
            asking[:] = [_confirmer(cfg, False, videos)]
        with progress.live():
            try:
                return run(source, cfg, redo_notes=redo_notes, confirm=asking[0])
            except SignInError as e:
                raise NotesError(f"{e}\n/setup fixes it and /doctor checks it. Finished steps are saved.") from None

    sh.main(cfg, make_notes, config)


@app.command()
def cost(
    target: Annotated[Optional[str], typer.Argument(
        help="job id (or its folder), or part of a course name; default: all jobs")] = None,
    config: ConfigFile = None,
):
    """What AI calls have cost so far: per job, or totals for a course or everything."""
    cfg = _load(config)
    if not print_costs(cfg, target):
        raise typer.Exit(1 if target else 0)


def print_costs(cfg: Config, target: str | None = None) -> bool:
    """Print the cost table; False if there is nothing to show."""
    from . import usage
    from .util import read_json, slugify

    dirs = sorted(d for d in cfg.jobs_dir.glob("*") if (d / usage.FILE).exists())
    dirs += sorted(d for d in (cfg.jobs_dir / "_courses").glob("*") if (d / usage.FILE).exists())
    if target:
        t = Path(target)
        if t.is_dir():
            dirs = [t]
        elif (cfg.jobs_dir / target).is_dir():
            dirs = [cfg.jobs_dir / target]
        else:
            want = slugify(target)

            def course_of(d: Path) -> str:
                if d.parent.name == "_courses":
                    return d.name
                try:
                    return slugify(read_json(d / "source.json").get("course") or "")
                except FileNotFoundError:
                    return ""
            dirs = [d for d in dirs if want and want in course_of(d)]
    if not dirs:
        print("No AI usage recorded yet" + (f" for “{target}”" if target else "") + ".")
        return False
    rows_all = []
    for d in dirs:
        rows = usage.read(d)
        rows_all += rows
        try:
            title = read_json(d / "source.json")["title"]
        except (FileNotFoundError, KeyError):
            title = f"course book: {d.name}" if d.parent.name == "_courses" else d.name
        print(f"{d.name:<20} {usage.summary(rows).partition(': ')[2]}  {title}")
    if len(dirs) > 1:
        print(f"{'Total':<20} {usage.summary(rows_all).partition(': ')[2]}")
    print("(List prices; Vertex AI bills separately and may differ.)")
    return True


@app.command()
def course(
    name: Annotated[Optional[str], typer.Argument(help="course name, or part of it")] = None,
    config: ConfigFile = None,
    output_dir: Annotated[Optional[Path], typer.Option("-o", "--output-dir", help="where the notes are (default: ~/Documents/NotesOS)")] = None,
    yes: Yes = False,
):
    """Collect a course's finished lessons (captured in the browser) into one book. Without a name, lists the courses."""
    cfg = _load(config, output_dir=output_dir)

    from .course import build_course, find_lessons, match_course

    courses = find_lessons(cfg)
    if not name:
        if not courses:
            print("No finished course lessons yet. Capture some with the browser extension and `notesos serve`.")
        for course_name, lessons in courses.items():
            print(f"{course_name}  ({len(lessons)} lesson{'s' if len(lessons) != 1 else ''})")
        return
    match = match_course(courses, name)
    if not match:
        print(f"✗ No single course matches “{name}”. Courses: " + (", ".join(courses) or "none yet"),
              file=sys.stderr)
        raise typer.Exit(1)
    try:
        with progress.live():
            build_course(match, courses[match], cfg, approval=Approval(_confirmer(cfg, yes)))
    except SignInError as e:
        print(f"✗ {e}", file=sys.stderr)
        raise typer.Exit(2)
    except NotApproved as e:
        _say_not_approved(e)
        if not e.asked:
            raise typer.Exit(NEEDS_YES)
    except NotesError as e:
        print(f"✗ {e}", file=sys.stderr)
        raise typer.Exit(1)


@app.command()
def share(
    notes: Annotated[list[Path], typer.Argument(metavar="FOLDER...", help="notes folder(s), or the .html file in one")],
):
    """Make one file with the screenshots inside, to send on WhatsApp or by email. New notes get it already."""
    from .share import find_page, write_share

    failed = False
    for target in notes:
        page = find_page(target)
        if page is None:
            print(f"✗ {target}: no notes.html (or course index.html) there", file=sys.stderr)
            failed = True
            continue
        out, missing = write_share(page)
        print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)"
              + (f" — {missing} picture(s) not found" if missing else ""))
    if failed:
        raise typer.Exit(1)


@app.command()
def serve(
    config: ConfigFile = None,
    port: Annotated[Optional[int], typer.Option("-p", "--port", help="port to listen on (default: 8765)")] = None,
    host: Annotated[Optional[str], typer.Option(
        "--host", help="address to listen on (default: 127.0.0.1; 0.0.0.0 in a container)")] = None,
):
    """Receive screenshots and captions from the browser extension and make notes for each lesson."""
    cfg = _load(config)

    from .server import serve as run_server

    try:
        run_server(cfg, port, host)
    except KeyboardInterrupt:
        pass


@app.command()
def setup():
    """Choose the AI company, the model and where notes go (offered the first time too)."""
    from .setup import Setup

    if not sys.stdin.isatty():
        print("✗ Setup asks questions, so run it in a terminal.", file=sys.stderr)
        raise typer.Exit(2)
    try:
        saved = Setup().run()
    except ValueError as e:
        print(f"✗ {e}", file=sys.stderr)
        raise typer.Exit(1)
    if saved is None:
        raise typer.Exit(1)


@app.command()
def doctor(
    config: ConfigFile = None,
    call: Annotated[bool, typer.Option(
        "--call", help="also send the model a tiny test message (well under $0.01; shows the account has credits)")] = False,
):
    """Check that everything NotesOS needs is in place, and say how to fix what isn't."""
    from .config import settings_file
    from .setup import doctor as check_all

    cfg = _load(config)
    if not check_all(cfg, settings_file(config), call=call):
        raise typer.Exit(1)


@app.command()
def update():
    """Update NotesOS, and yt-dlp with it (YouTube changes often)."""
    from .update import update as run_update

    if not run_update():
        raise typer.Exit(1)


def main(argv: list[str] | None = None):
    app(args=argv, prog_name="notesos")


if __name__ == "__main__":
    main()
