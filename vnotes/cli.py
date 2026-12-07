from __future__ import annotations

import argparse
import sys
from pathlib import Path

import anthropic

from .config import Config
from .llm import NotesError
from .pipeline import run, run_captured


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "serve":
        return _serve(argv[1:])
    if argv and argv[0] == "course":
        return _course(argv[1:])
    if argv and argv[0] == "cost":
        return _cost(argv[1:])
    finish = bool(argv) and argv[0] == "finish"
    if finish:
        argv = argv[1:]
        p = argparse.ArgumentParser(
            prog="vnotes finish",
            description="Make notes for lesson(s) captured while watching in the browser.",
        )
        p.add_argument("sources", nargs="+", metavar="job",
                       help="captured job id (cap-...) or its folder in jobs/")
    else:
        p = argparse.ArgumentParser(
            prog="vnotes",
            description="Turn a YouTube video or local video file into Markdown notes with screenshots. "
                        "Use `vnotes finish <job>` for lessons captured in the browser, "
                        "`vnotes course` for one book per course, `vnotes serve` for the extension, "
                        "`vnotes cost` for what Claude has cost.",
        )
        p.add_argument("sources", nargs="+", help="YouTube URL(s) or video file path(s)")
    p.add_argument("-c", "--config", type=Path, default=Path("config.yaml"), help="settings file (default: config.yaml)")
    p.add_argument("-o", "--output-dir", type=Path, help="where to write notes (default: notes/)")
    p.add_argument("-s", "--style", choices=["study", "summary", "cheatsheet"])
    p.add_argument("--screenshots", choices=["off", "slides", "important"])
    p.add_argument("-f", "--format",
                   help="output layout(s), comma-separated: book, page, markdown, chapters-md (default: book)")
    p.add_argument("--chapters", choices=["time", "topic"],
                   help="split chapters by time/YouTube chapters, or let Claude group them by topic")
    p.add_argument("--section-minutes", type=float)
    p.add_argument("--model", help="Claude model ID (default: claude-sonnet-5-5)")
    p.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--notes-language", help="write notes in this language, e.g. English")
    p.add_argument("--whisper-model", help="Whisper size when transcribing: tiny, base, small, medium, large-v3")
    p.add_argument("--redo-notes", action="store_true", help="keep download and transcript, rewrite the notes")
    p.add_argument("--batch", action="store_true", default=None,
                   help="half price: send the sections as one batch to Anthropic's API and wait for it "
                        "(usually under an hour; needs ANTHROPIC_API_KEY or `ant auth login`)")
    if not finish:  # captured lessons can't be fetched again, so there is no starting from scratch
        p.add_argument("--fresh", action="store_true", help="ignore all cached work for these videos")
    args = p.parse_args(argv)

    try:
        cfg = Config.load(args.config)
        cfg.update({"format": args.format, "chapters": args.chapters})
    except ValueError as e:
        p.error(str(e))
    cfg.update({
        "output_dir": args.output_dir, "style": args.style, "screenshots": args.screenshots,
        "section_minutes": args.section_minutes, "model": args.model, "effort": args.effort,
        "notes_language": args.notes_language, "whisper_model": args.whisper_model, "batch": args.batch,
    })

    failed = 0
    for source in args.sources:
        try:
            if finish:
                run_captured(source, cfg, redo_notes=args.redo_notes, confirm=_confirm)
            else:
                run(source, cfg, fresh=args.fresh, redo_notes=args.redo_notes, confirm=_confirm)
        except anthropic.AuthenticationError:
            print("✗ Claude API key missing or invalid. Set ANTHROPIC_API_KEY and rerun; "
                  "finished steps are cached.", file=sys.stderr)
            return 2
        except (NotesError, RuntimeError, FileNotFoundError) as e:
            print(f"✗ {source}: {e}", file=sys.stderr)
            failed += 1
        except KeyboardInterrupt:
            print("\nStopped. Rerun the same command to resume"
                  + (" (a batch keeps running at Anthropic and is picked up again)." if cfg.batch else "."),
                  file=sys.stderr)
            return 130
    return 1 if failed else 0


def _confirm(message: str) -> bool:
    """Ask before an expensive run; without a terminal to ask, warn and go on."""
    if not sys.stdin.isatty():
        print(f"Warning: {message}", file=sys.stderr)
        return True
    answer = input(f"{message}. Continue? [y/N] ").strip().lower()
    return answer in ("y", "yes")


def _cost(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="vnotes cost",
        description="What Claude calls have cost so far: per job, or totals for a course or everything.",
    )
    p.add_argument("target", nargs="?", help="job id (or its folder), or part of a course name; default: all jobs")
    p.add_argument("-c", "--config", type=Path, default=Path("config.yaml"), help="settings file (default: config.yaml)")
    args = p.parse_args(argv)
    try:
        cfg = Config.load(args.config)
    except ValueError as e:
        p.error(str(e))

    from . import usage
    from .util import read_json, slugify

    dirs = sorted(d for d in cfg.jobs_dir.glob("*") if (d / usage.FILE).exists())
    dirs += sorted(d for d in (cfg.jobs_dir / "_courses").glob("*") if (d / usage.FILE).exists())
    if args.target:
        t = Path(args.target)
        if t.is_dir():
            dirs = [t]
        elif (cfg.jobs_dir / args.target).is_dir():
            dirs = [cfg.jobs_dir / args.target]
        else:
            want = slugify(args.target)

            def course_of(d: Path) -> str:
                if d.parent.name == "_courses":
                    return d.name
                try:
                    return slugify(read_json(d / "source.json").get("course") or "")
                except FileNotFoundError:
                    return ""
            dirs = [d for d in dirs if want and want in course_of(d)]
    if not dirs:
        print("No Claude usage recorded yet" + (f" for “{args.target}”" if args.target else "") + ".")
        return 0 if not args.target else 1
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
    return 0


def _course(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="vnotes course",
        description="Collect a course's finished lessons (captured in the browser) into one book. "
                    "Without a name, lists the courses.",
    )
    p.add_argument("name", nargs="?", help="course name, or part of it")
    p.add_argument("-c", "--config", type=Path, default=Path("config.yaml"), help="settings file (default: config.yaml)")
    p.add_argument("-o", "--output-dir", type=Path, help="where the notes are (default: notes/)")
    args = p.parse_args(argv)
    try:
        cfg = Config.load(args.config)
    except ValueError as e:
        p.error(str(e))
    cfg.update({"output_dir": args.output_dir})

    from .course import build_course, find_lessons, match_course

    courses = find_lessons(cfg)
    if not args.name:
        if not courses:
            print("No finished course lessons yet. Capture some with the browser extension and `vnotes serve`.")
        for name, lessons in courses.items():
            print(f"{name}  ({len(lessons)} lesson{'s' if len(lessons) != 1 else ''})")
        return 0
    name = match_course(courses, args.name)
    if not name:
        print(f"✗ No single course matches “{args.name}”. Courses: " + (", ".join(courses) or "none yet"),
              file=sys.stderr)
        return 1
    try:
        build_course(name, courses[name], cfg)
    except anthropic.AuthenticationError:
        print("✗ Claude API key missing or invalid.", file=sys.stderr)
        return 2
    except NotesError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    return 0


def _serve(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="vnotes serve",
        description="Receive screenshots and captions from the browser extension and make notes for each lesson.",
    )
    p.add_argument("-c", "--config", type=Path, default=Path("config.yaml"), help="settings file (default: config.yaml)")
    p.add_argument("-p", "--port", type=int, help="port to listen on (default: 8765)")
    p.add_argument("--host", help="address to listen on (default: 127.0.0.1; 0.0.0.0 in a container)")
    args = p.parse_args(argv)
    try:
        cfg = Config.load(args.config)
    except ValueError as e:
        p.error(str(e))

    from .server import serve

    try:
        serve(cfg, args.port, args.host)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
