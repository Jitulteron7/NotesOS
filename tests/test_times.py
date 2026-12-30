"""Times inside the notes become links, and each model gets its own screenshot instruction."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PIL import Image

from notesos import llm
from notesos.config import Config
from notesos.render import _link_times

URL = "https://www.youtube.com/watch?v=x"
VIDEO = SimpleNamespace(url=URL, duration=7431)


def link(label: str, seconds: int) -> str:
    return f"[{label}]({URL}&t={seconds}s)"


@pytest.mark.parametrize("text, expected", [
    ("### Setup [2:46]", f"### Setup {link('2:46', 166)}"),
    ("### Setup [108:17]", f"### Setup {link('1:48:17', 6497)}"),
    ("### Setup [1:48:17]", f"### Setup {link('1:48:17', 6497)}"),
    ("### Setup (0:21)", f"### Setup {link('0:21', 21)}"),
    ("### Code [49:29, 51:54]", f"### Code {link('49:29', 2969)}, {link('51:54', 3114)}"),
])
def test_times_become_links(text, expected):
    assert _link_times(VIDEO, text) == expected


@pytest.mark.parametrize("text", [
    "The class starts at (9:30) sharp.",  # parentheses in prose can be a clock time
    "Already [2:46](https://example.com)",
    "Past the end [300:00]",
    "```python\nx = a[1:30]\n# [2:46]\n```",
    "Use `a[1:30]` here",
])
def test_other_text_is_left_alone(text):
    assert _link_times(VIDEO, text) == text


def test_files_without_a_youtube_link_get_the_same_format():
    assert _link_times(SimpleNamespace(url=None, duration=7431), "### Setup [108:17]") == "### Setup [1:48:17]"


def test_screenshot_instruction_by_model(tmp_path):
    src = SimpleNamespace(title="T", duration=60)
    sec = {"index": 0, "start": 0, "end": 60, "segments": []}
    path = tmp_path / "f.jpg"
    Image.new("RGB", (64, 36)).save(path)
    frame = {"id": "f1", "start": 0, "on_screen": 5, "path": str(path)}

    def text(model: str) -> str:
        return " ".join(b.get("text", "") for b in llm._section_content(src, sec, [frame], Config(model=model)))

    assert "it is fine to choose none" in text("claude-sonnet-5-5")
    assert "it is fine to choose none" not in text("claude-sonnet-5-6")
