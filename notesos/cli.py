import sys
from pathlib import Path
from typing import Annotated, Optional

import anthropic
import typer
from typer.core import TyperGroup

from .config import Chapters, Config, Effort, Screenshots, Style
from .llm import NotesError
from .pipeline import run, run_captured


class _DefaultToMake(TyperGroup):
    """`notesos <url or file>` is short for `notesos make <url or file>`."""

    def parse_args(self, ctx, args):
        if args and args[0] not in self.commands and args[0] not in ctx.help_option_names:
            args = ["make", *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    cls=_DefaultToMake,
    add_completion=False,
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="Turn a YouTube video or local video file into Markdown notes with screenshots: "
         "`notesos <url or file>`.",
)

ConfigFile = Annotated[Path, typer.Option("-c", "--config", help="settings file")]
OutputDir = Annotated[Optional[Path], typer.Option("-o", "--output-dir", help="where to write notes (default: notes/)")]
StyleOpt = Annotated[Optional[Style], typer.Option("-s", "--style")]
ScreenshotsOpt = Annotated[Optional[Screenshots], typer.Option("--screenshots")]
FormatOpt = Annotated[Optional[str], typer.Option(
    "-f", "--format", help="output layout(s), comma-separated: book, page, markdown, chapters-md (default: book)")]
ChaptersOpt = Annotated[Optional[Chapters], typer.Option(
    "--chapters", help="split chapters by time/YouTube chapters, or let Claude group them by topic")]
SectionMinutes = Annotated[Optional[float], typer.Option("--section-minutes")]
ModelOpt = Annotated[Optional[str], typer.Option("--model", help="Claude model ID (default: claude-sonnet-5-5)")]
EffortOpt = Annotated[Optional[Effort], typer.Option("--effort")]
NotesLanguage = Annotated[Optional[str], typer.Option(
    "--notes-language", help="write notes in this language, e.g. English")]
WhisperModel = Annotated[Optional[str], typer.Option(
    "--whisper-model", help="Whisper size when transcribing: tiny, base, small, medium, large-v3")]
RedoNotes = Annotated[bool, typer.Option("--redo-notes", help="keep download and transcript, rewrite the notes")]
Batch = Annotated[Optional[bool], typer.Option(
    "--batch", help="half price: send the sections as one batch to Anthropic's API and wait for it "
                    "(usually under an hour; needs ANTHROPIC_API_KEY or `ant auth login`)")]


def _load(config: Path, **overrides) -> Config:
    try:
        cfg = Config.load(config)
        cfg.update(overrides)
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="settings") from None
    return cfg


@app.command()
def make(
    sources: Annotated[list[str], typer.Argument(help="YouTube URL(s) or video file path(s)")],
    config: ConfigFile = Path("config.yaml"), output_dir: OutputDir = None, style: StyleOpt = None,
    screenshots: ScreenshotsOpt = None, format: FormatOpt = None, chapters: ChaptersOpt = None,
    section_minutes: SectionMinutes = None, model: ModelOpt = None, effort: EffortOpt = None,
    notes_language: NotesLanguage = None, whisper_model: WhisperModel = None, redo_notes: RedoNotes = False,
    batch: Batch = None,
    fresh: Annotated[bool, typer.Option("--fresh", help="ignore all cached work for these videos")] = False,
):
    """Make notes from YouTube videos or video files (`make` can be left out)."""
    cfg = _load(config, output_dir=output_dir, style=style, screenshots=screenshots, format=format,
                chapters=chapters, section_minutes=section_minutes, model=model, effort=effort,
                notes_language=notes_language, whisper_model=whisper_model, batch=batch)
    _run_all(sources, cfg, lambda s: run(s, cfg, fresh=fresh, redo_notes=redo_notes, confirm=_confirm))


@app.command()
def finish(
    sources: Annotated[list[str], typer.Argument(metavar="JOB...", help="captured job id (cap-...) or its folder in jobs/")],
    config: ConfigFile = Path("config.yaml"), output_dir: OutputDir = None, style: StyleOpt = None,
    screenshots: ScreenshotsOpt = None, format: FormatOpt = None, chapters: ChaptersOpt = None,
    section_minutes: SectionMinutes = None, model: ModelOpt = None, effort: EffortOpt = None,
    notes_language: NotesLanguage = None, whisper_model: WhisperModel = None, redo_notes: RedoNotes = False,
    batch: Batch = None,
):
    """Make notes for lesson(s) captured while watching in the browser."""
    # Captured lessons can't be fetched again, so there is no --fresh here.
    cfg = _load(config, output_dir=output_dir, style=style, screenshots=screenshots, format=format,
                chapters=chapters, section_minutes=section_minutes, model=model, effort=effort,
                notes_language=notes_language, whisper_model=whisper_model, batch=batch)
    _run_all(sources, cfg, lambda s: run_captured(s, cfg, redo_notes=redo_notes, confirm=_confirm))


def _run_all(sources: list[str], cfg: Config, make_notes) -> None:
    failed = 0
    for source in sources:
        try:
            make_notes(source)
        except anthropic.AuthenticationError:
            print("✗ Claude API key missing or invalid. Set ANTHROPIC_API_KEY and rerun; "
                  "finished steps are cached.", file=sys.stderr)
            raise typer.Exit(2)
        except (NotesError, RuntimeError, FileNotFoundError) as e:
            print(f"✗ {source}: {e}", file=sys.stderr)
            failed += 1
        except KeyboardInterrupt:
            print("\nStopped. Rerun the same command to resume"
                  + (" (a batch keeps running at Anthropic and is picked up again)." if cfg.batch else "."),
                  file=sys.stderr)
            raise typer.Exit(130)
    if failed:
        raise typer.Exit(1)


def _confirm(message: str) -> bool:
    """Ask before an expensive run; without a terminal to ask, warn and go on."""
    if not sys.stdin.isatty():
        print(f"Warning: {message}", file=sys.stderr)
        return True
    answer = input(f"{message}. Continue? [y/N] ").strip().lower()
    return answer in ("y", "yes")


@app.command()
def cost(
    target: Annotated[Optional[str], typer.Argument(
        help="job id (or its folder), or part of a course name; default: all jobs")] = None,
    config: ConfigFile = Path("config.yaml"),
):
    """What Claude calls have cost so far: per job, or totals for a course or everything."""
    cfg = _load(config)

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
        print("No Claude usage recorded yet" + (f" for “{target}”" if target else "") + ".")
        raise typer.Exit(1 if target else 0)
    rows_all = []
    for d in dirs:
        rows = usage.read(d)
        rows_all += rows
        try:
            title = read_json(d / "source.json")["title"]
        except (FileNotFoundError, KeyError):
            title = f"course book: {d.name}" if d.parent.name == "_courses" else d.name
        print(f"{d.name:<20} {usage.summary(rows).removeprefix('Claude: ')}  {title}")
    if len(dirs) > 1:
        print(f"{'Total':<20} {usage.summary(rows_all).removeprefix('Claude: ')}")
    print("(List prices; Vertex AI bills separately and may differ.)")


@app.command()
def course(
    name: Annotated[Optional[str], typer.Argument(help="course name, or part of it")] = None,
    config: ConfigFile = Path("config.yaml"),
    output_dir: Annotated[Optional[Path], typer.Option("-o", "--output-dir", help="where the notes are (default: notes/)")] = None,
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
        build_course(match, courses[match], cfg)
    except anthropic.AuthenticationError:
        print("✗ Claude API key missing or invalid.", file=sys.stderr)
        raise typer.Exit(2)
    except NotesError as e:
        print(f"✗ {e}", file=sys.stderr)
        raise typer.Exit(1)


@app.command()
def serve(
    config: ConfigFile = Path("config.yaml"),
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


def main(argv: list[str] | None = None):
    app(args=argv, prog_name="notesos")


if __name__ == "__main__":
    main()
