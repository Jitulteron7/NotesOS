"""Before/after check for screenshot changes: make notes for the same lesson two ways and put
them side by side, with what each version cost and how readable its screenshots are.

    # one lesson, two settings
    .venv/bin/python tests/quality/compare.py jobs/<job> --b max_frames_per_section=4

    # two captures of the same lesson (e.g. before and after an extension change)
    .venv/bin/python tests/quality/compare.py jobs/<old-capture> jobs/<new-capture>

Each side runs on a copy of the job's inputs (captions, transcript, screenshots, recorded sound) in
jobs/_compare/<name>/, so the real job and your notes/ folder are never touched. This makes real
Claude calls (one notes run per side); it shows the estimate and asks first unless --yes.
Open jobs/_compare/<name>/index.html to compare; your judgement decides, the numbers only point.
"""

from __future__ import annotations

import argparse
import html
import shutil
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from notesos import ocr, usage  # noqa: E402
from notesos.config import Config  # noqa: E402
from notesos.ingest import Source  # noqa: E402
from notesos.util import read_json  # noqa: E402

# Inputs copied into each side's work folder. Everything else (sections, frames, overview, usage)
# is worked out again, so each side really calls Claude.
INPUTS = ["source.json", "captions.json", "transcript.json", "frames_raw", "audio", "scenes.json"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job_a", type=Path)
    ap.add_argument("job_b", type=Path, nargs="?", help="second job (default: same as job_a)")
    ap.add_argument("--a", action="append", default=[], metavar="KEY=VALUE", help="setting for side A")
    ap.add_argument("--b", action="append", default=[], metavar="KEY=VALUE", help="setting for side B")
    ap.add_argument("-c", "--config", type=Path, default=ROOT / "config.yaml")
    ap.add_argument("--name", help="folder name under jobs/_compare (default: from the jobs)")
    ap.add_argument("--yes", action="store_true", help="don't ask before spending")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    job_b = args.job_b or args.job_a
    if job_b == args.job_a and not args.b and not args.a:
        sys.exit("Nothing to compare: give a second job, or settings with --a/--b")
    name = args.name or (args.job_a.name if job_b == args.job_a else f"{args.job_a.name}-vs-{job_b.name}")
    out = ROOT / "jobs" / "_compare" / name
    if out.exists():
        shutil.rmtree(out)

    sides = []
    for label, job, sets in (("A", args.job_a, args.a), ("B", job_b, args.b)):
        cfg = Config.load(args.config)
        cfg.update(dict(_setting(s) for s in sets))
        cfg.jobs_dir = out / label / "jobs"
        cfg.output_dir = out / label / "notes"
        cfg.cost_warn_usd = 0  # asked once below, for both sides
        cfg.batch = False
        sides.append({"label": label, "job": job, "sets": sets, "cfg": cfg})

    if not args.yes:
        print(f"This makes notes twice (two full Claude runs) for:\n  A: {_describe(sides[0])}\n  B: {_describe(sides[1])}")
        if input("Go ahead? [y/N] ").strip().lower() != "y":
            sys.exit("Stopped; nothing was spent.")

    for side in sides:
        print(f"\n== Side {side['label']}: {_describe(side)}")
        side["notes"] = _make(side)
        side["report"] = _report(side)

    page = out / "index.html"
    page.write_text(_page(name, sides))
    print(f"\nComparison: {page}")
    for s in sides:
        r = s["report"]
        print(f"  {s['label']}: {r['images']} screenshots in the notes, {r['words']} readable words in them, "
              f"{r['calls']} Claude calls, {r['usd']}")
    if not args.no_open:
        webbrowser.open(page.as_uri())


def _setting(s: str) -> tuple[str, object]:
    key, _, raw = s.partition("=")
    import yaml

    return key.strip(), yaml.safe_load(raw)


def _describe(side: dict) -> str:
    return f"{side['job']}" + (f" with {', '.join(side['sets'])}" if side["sets"] else "")


def _make(side: dict) -> Path:
    from notesos import pipeline
    from notesos.approval import Approval

    cfg, job = side["cfg"], side["job"]
    work = cfg.jobs_dir / job.name
    work.mkdir(parents=True)
    capture = read_json(job / "source.json").get("kind") == "capture"
    for item in INPUTS:
        if not capture and item in ("frames_raw", "scenes.json"):
            continue  # downloads and YouTube: screenshots are taken again from the video, with this side's settings
        src = job / item
        if src.is_dir():
            shutil.copytree(src, work / item)
        elif src.exists():
            shutil.copy2(src, work / item)
    side["work"] = work
    source = read_json(work / "source.json")
    if capture:
        return pipeline.run_captured(work, cfg, redo_notes=True, confirm=lambda *_: True)
    # Downloads and YouTube: reuse the transcript; frames are sampled again from the video file.
    src = Source(**source)
    segments = read_json(work / "transcript.json")
    return pipeline._make_notes(src, segments, cfg, work, Approval(lambda *_: True))


def _report(side: dict) -> dict:
    rows = usage.read(side["work"])
    t = usage.total(rows)
    images = []
    for p in sorted((Path(side["notes"]).parent / "images").glob("*.jpg")):
        with Image.open(p) as img:
            size = img.size
        images.append({"path": p, "size": size, "kb": p.stat().st_size // 1024, "words": _words(p)})
    return {
        "images": len(images), "list": images,
        "words": sum(i["words"] or 0 for i in images),
        "calls": t["calls"], "usd": f"${t['usd']:.2f}" if t["usd"] is not None else "price unknown",
    }


def _words(path: Path) -> int | None:
    """Words tesseract can read with confidence: a rough measure of how legible the text is."""
    return ocr.words(path)


def _page(name: str, sides: list[dict]) -> str:
    def col(s: dict) -> str:
        r = s["report"]
        rel = lambda p: Path(p).relative_to(ROOT / "jobs" / "_compare" / name).as_posix()  # noqa: E731
        shots = "".join(
            f'<figure><a href="{rel(i["path"])}"><img src="{rel(i["path"])}"></a><figcaption>'
            f'{i["size"][0]}×{i["size"][1]} · {i["kb"]} KB · {"?" if i["words"] is None else i["words"]} words'
            "</figcaption></figure>" for i in r["list"])
        return (f'<section><h2>{s["label"]}: {html.escape(_describe(s))}</h2>'
                f'<p class="facts">{r["images"]} screenshots in the notes · {r["words"]} readable words in them · '
                f'{r["calls"]} Claude calls · {r["usd"]}</p>'
                f'<details><summary>Screenshots</summary><div class="shots">{shots or "none"}</div></details>'
                f'<iframe src="{rel(s["notes"])}"></iframe></section>')

    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Compare: {html.escape(name)}</title>
<style>
:root{{color-scheme:light dark;font:15px/1.5 system-ui,sans-serif}}
body{{margin:0;padding:16px}} h1{{font-size:20px;margin:0 0 4px}} .note{{margin:0 0 12px;opacity:.75}}
main{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} h2{{font-size:16px;margin:0 0 4px;overflow-wrap:anywhere}}
.facts{{margin:0 0 8px}} iframe{{width:100%;height:80vh;border:1px solid #8884;border-radius:8px}}
.shots{{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;margin:8px 0}}
figure{{margin:0}} img{{width:100%;border-radius:4px}} figcaption{{font-size:12px;opacity:.75}}
</style>
<h1>Compare: {html.escape(name)}</h1>
<p class="note">Same lesson, two ways. Read both; the numbers only point at where to look.
"Readable words" is what tesseract reads with confidence in the screenshots that made it into the notes.</p>
<main>{col(sides[0])}{col(sides[1])}</main></html>"""


if __name__ == "__main__":
    main()
