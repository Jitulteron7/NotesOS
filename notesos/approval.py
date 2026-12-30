"""Nothing is paid for until the user has seen the estimate and said yes.

Every paid call needs an `Approval` (llm._call and batch.run_batch take one and check it), and an
Approval only allows calls once `ask` got a yes for a plan that names them. A new feature that
forgets to ask therefore stops with an error instead of spending money.

    approval = Approval(confirm)     # confirm(plan) -> True, False, or settings to change
    approval.ask(plan)               # raises NotApproved unless the answer is yes
    approval.take("section")         # one paid call; raises if the yes didn't cover it
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from .models import NotesError
from .util import read_json, write_json

if TYPE_CHECKING:
    from .llm import CostPlan


class NotApproved(NotesError):
    """The user said no, or there was nobody to ask (`asked` is False). Nothing was spent."""

    def __init__(self, plan: CostPlan, asked: bool):
        self.plan = plan
        self.asked = asked
        super().__init__("Not started; nothing was spent and the work so far is saved. "
                         + ("Run the same command again to make the notes." if asked else
                            "Run it again with --yes to go ahead."))


class Approval:
    def __init__(self, confirm: Callable[[CostPlan], bool | dict] | None = None):
        self.confirm = confirm  # None: nobody to ask, so nothing may be paid for
        self.course_usd: float | None = None  # a new course summary that comes with this lesson
        self.on_yes: list[Callable[[], None]] = []
        self._left: dict[str, int] = {}
        self._lock = threading.Lock()

    def ask(self, plan: CostPlan) -> dict | None:
        """None after a yes. A dict when the user changed a setting: work out a new plan and ask again."""
        if self.confirm is None:
            raise NotApproved(plan, asked=False)
        answer = self.confirm(plan)
        if isinstance(answer, dict):
            return answer
        if answer is not True:
            raise NotApproved(plan, asked=True)
        self.allow(plan.calls)
        for fn in self.on_yes:
            fn()
        self.on_yes = []
        return None

    def allow(self, calls: dict[str, int]) -> None:
        with self._lock:
            for kind, n in calls.items():
                self._left[kind] = self._left.get(kind, 0) + n

    def forget(self) -> None:
        with self._lock:
            self._left.clear()

    def covers(self, kind: str) -> bool:
        with self._lock:
            return self._left.get(kind, 0) > 0

    def left(self) -> dict[str, int]:
        with self._lock:
            return {k: n for k, n in self._left.items() if n > 0}

    def take(self, kind: str, n: int = 1) -> None:
        with self._lock:
            if self._left.get(kind, 0) < n:
                raise NotesError(f"Stopped before an AI call nobody approved ({kind}). Nothing was spent on it.")
            self._left[kind] -= n


def check(approval: Approval | None, kind: str, n: int = 1) -> None:
    (approval or Approval()).take(kind, n)


class SetAside:
    """Files moved out of the way before the question, and put back unless the answer is yes.

    A list of what was there is written first, so a run that is killed can be undone by the next one.
    """

    FOLDER = ".set-aside"
    KEEP = {FOLDER, "usage.jsonl"}  # what was spent is never forgotten

    def __init__(self, job_dir: Path):
        self.job_dir = job_dir
        self.folder = job_dir / self.FOLDER
        self.put_back()  # left by a run that was killed at its question

    def start(self, names: list[str] | None) -> None:
        """names: the files and folders to move; None = everything."""
        if not self.job_dir.is_dir():
            return
        have = [p.name for p in self.job_dir.iterdir() if p.name not in self.KEEP and (names is None or p.name in names)]
        self.folder.mkdir()
        write_json(self.folder / "list.json", {"had": have, "names": names})
        (self.folder / "files").mkdir()
        for name in have:
            (self.job_dir / name).rename(self.folder / "files" / name)

    def put_back(self) -> None:
        if not self.folder.is_dir():
            return
        try:
            saved = read_json(self.folder / "list.json")
        except (FileNotFoundError, json.JSONDecodeError):
            saved = None  # stopped before anything was moved
        if saved:
            names = saved["names"]
            if names is None:
                names = [p.name for p in self.job_dir.iterdir() if p.name not in self.KEEP]
            for name in names:  # made since
                if name not in saved["had"]:
                    remove(self.job_dir / name)
            for name in saved["had"]:
                old = self.folder / "files" / name
                if old.exists():
                    remove(self.job_dir / name)
                    old.rename(self.job_dir / name)
        shutil.rmtree(self.folder)

    def drop(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


def remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)
