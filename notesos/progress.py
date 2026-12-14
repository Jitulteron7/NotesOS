"""Progress for the long steps (download, transcription, screenshots, Claude calls).

Code reports through `log(msg)` and `with task("Transcribing", total=...) as t: t.update(done)`.
By default that prints plain lines, as before (the capture server, logs, piped output); the CLI
turns on a live display in a terminal with `with live():`, where each task is a bar that turns
into a "✓ label · time" line when it ends.
"""

from __future__ import annotations

import sys
import threading
import time
from contextlib import contextmanager


class Task:
    """One step. `note` lines are milestones for plain output; the live display shows the bar instead."""

    def __init__(self, reporter: "Plain", label: str, total: float | None):
        self.reporter, self.label, self.total = reporter, label, total
        self.completed = 0.0
        self.started = time.monotonic()
        self.done_label: str | None = None

    def update(self, completed: float | None = None, *, total: float | None = None, advance: float = 0,
               label: str | None = None, note: str | None = None) -> None:
        with self.reporter.lock:
            if total is not None:
                self.total = total
            if completed is not None:
                self.completed = completed
            self.completed += advance
            if label:
                self.label = label
        self.reporter.changed(self, note)

    def advance(self, n: float = 1, note: str | None = None) -> None:
        self.update(advance=n, note=note)

    def finish(self, label: str) -> None:
        """What the "✓" line says when the task ends, instead of its label."""
        self.done_label = label


class Plain:
    def __init__(self) -> None:
        self.lock = threading.Lock()

    def log(self, msg: str) -> None:
        print(f"• {msg}", flush=True)

    def start(self, t: Task) -> None:
        self.log(t.label)

    def changed(self, t: Task, note: str | None) -> None:
        if note:
            self.log(f"  {note}")

    def end(self, t: Task, ok: bool) -> None:
        if ok and t.done_label:
            self.log(t.done_label)

    @contextmanager
    def paused(self):
        yield


class Live(Plain):
    def __init__(self) -> None:
        super().__init__()
        from rich.console import Console
        from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

        self.console = Console()
        self.bars = Progress(
            SpinnerColumn(), TextColumn("{task.description}"), BarColumn(bar_width=24),
            TextColumn("{task.fields[amount]}"), TimeElapsedColumn(),
            console=self.console, transient=True,
        )
        self.ids: dict[int, int] = {}

    def log(self, msg: str) -> None:
        from rich.markup import escape

        self.console.print("[dim]•[/dim] " + escape(msg), highlight=False, soft_wrap=True)

    def start(self, t: Task) -> None:
        from rich.markup import escape

        self.ids[id(t)] = self.bars.add_task(escape(t.label), total=t.total, amount=_amount(t))

    def changed(self, t: Task, note: str | None) -> None:
        tid = self.ids.get(id(t))
        if tid is not None:
            from rich.markup import escape

            self.bars.update(tid, description=escape(t.label), total=t.total, completed=t.completed, amount=_amount(t))

    def end(self, t: Task, ok: bool) -> None:
        tid = self.ids.pop(id(t), None)
        if tid is not None:
            self.bars.remove_task(tid)
            self.bars.refresh()  # or the finished bar is redrawn under the lines printed next
        if ok:
            took = time.monotonic() - t.started
            when = f" [dim]· {_took(took)}[/dim]" if took >= 1 else ""
            from rich.markup import escape

            self.console.print(f"[green]✓[/green] {escape(t.done_label or t.label)}{when}", highlight=False,
                               soft_wrap=True)

    @contextmanager
    def paused(self):
        """Stop drawing while asking a question in the terminal."""
        self.bars.stop()
        try:
            yield
        finally:
            self.bars.start()


def _amount(t: Task) -> str:
    unit = getattr(t, "unit", "")
    if not t.total:
        return ""
    if unit == "s":
        return f"{_clock(t.completed)} / {_clock(t.total)}"
    if unit == "B":
        digits = 1 if t.total < 10e6 else 0
        return f"{t.completed / 1e6:.{digits}f} / {t.total / 1e6:.{digits}f} MB"
    return f"{int(t.completed)}/{int(t.total)}"


def _clock(s: float) -> str:
    s = int(s)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _took(s: float) -> str:
    return f"{s:.0f}s" if s < 60 else _clock(s)


_reporter: Plain = Plain()


def log(msg: str) -> None:
    _reporter.log(msg)


@contextmanager
def task(label: str, total: float | None = None, unit: str = ""):
    """A step with a bar (`total` known) or a spinner. unit: "" (items), "s" (video time) or "B" (bytes)."""
    rep = _reporter
    t = Task(rep, label, total)
    t.unit = unit
    rep.start(t)
    ok = False
    try:
        yield t
        ok = True
    finally:
        rep.end(t, ok)


@contextmanager
def live(enabled: bool | None = None):
    """Show live progress while inside, if stdout is a terminal (or `enabled`)."""
    global _reporter
    if enabled is None:
        enabled = sys.stdout.isatty()
    if not enabled or isinstance(_reporter, Live):
        yield
        return
    rep = Live()
    previous, _reporter = _reporter, rep
    rep.bars.start()
    try:
        yield
    finally:
        rep.bars.stop()
        _reporter = previous


@contextmanager
def paused():
    with _reporter.paused():
        yield


def is_live() -> bool:
    return isinstance(_reporter, Live)
