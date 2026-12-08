"""After audio.js: transcribe the recorded pieces with Whisper and compare with a reference transcript.

    .venv/bin/python tests/extension/check_audio.py jobs/<cap-job> jobs/<job the clip was cut from>

For each line Whisper heard, finds the reference words spoken around the same video time. If the
pieces' times are right, most words match; a wrong offset or speed shows up as low overlap.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from notesos.config import Config  # noqa: E402
from notesos.ingest import load_capture  # noqa: E402
from notesos.transcribe import transcribe  # noqa: E402
from notesos.util import read_json  # noqa: E402

words = lambda t: set(re.findall(r"[a-z']{3,}", t.lower()))  # noqa: E731


def main() -> None:
    job, ref_job = Path(sys.argv[1]), Path(sys.argv[2])
    (job / "transcript.json").unlink(missing_ok=True)
    segs = transcribe(load_capture(job), Config.load(Path("config.yaml")), job)
    ref = read_json(ref_job / "transcript.json")
    scores = []
    for s in segs:
        near = " ".join(r["text"] for r in ref if r["end"] > s["start"] - 3 and r["start"] < s["end"] + 3)
        heard = words(s["text"])
        score = len(heard & words(near)) / max(1, len(heard))
        scores.append(score)
        print(f"{s['start']:6.1f}-{s['end']:6.1f}s  {score:4.0%}  {s['text'][:90]}")
    avg = sum(scores) / max(1, len(scores))
    print(f"\n{len(segs)} lines, average word match with the reference at the same time: {avg:.0%}")
    sys.exit(0 if segs and avg >= 0.6 else 1)


if __name__ == "__main__":
    main()
