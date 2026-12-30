"""For confirm.js: the real capture server with a made-up AI, plus a lesson page to capture. Costs nothing.

Everything is in a temporary folder. While the file `old` exists there, /health answers like a server from
before "always ask"; every AI call that is let through adds a line to `calls`.
"""

import functools
import http.server
import subprocess
import sys
import threading
import time
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from notesos import llm  # noqa: E402
from notesos import server as srv  # noqa: E402
from notesos.config import Config  # noqa: E402
from notesos.models import Reply  # noqa: E402

root, port, site_port = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])


def fake_ask(client, cfg, system, content, model, max_tokens):
    time.sleep(1)
    with open(root / "calls", "a") as f:
        f.write(model.__name__ + "\n")
    data = {"title": "Section", "notes_markdown": "Notes.", "key_points": ["a"], "frames": [], "lesson_title": "Lesson",
            "tldr": "Short.", "key_takeaways": ["t"], "glossary": [], "review_questions": []}
    return Reply(model.model_validate({k: v for k, v in data.items() if k in model.model_fields}),
                 usage={"input_tokens": 9000, "output_tokens": 2000})


llm.ask, llm.make_client = fake_ask, lambda cfg: None

site = root / "site"
site.mkdir()
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=5:duration=150",
                "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "300k", str(site / "clip.webm")], check=True)
stamp = "00:{:02d}:{:02d}.000".format
(site / "clip.vtt").write_text("WEBVTT\n\n" + "\n".join(
    f"{stamp(*divmod(t, 60))} --> {stamp(*divmod(t + 5, 60))}\nwords at {t}\n" for t in range(0, 150, 5)))
page = Path(__file__).with_name("page.html").read_text().replace("clip.mp4", "clip.webm")
for n in (1, 2, 3):
    (site / f"lesson{n}.html").write_text(page.replace("Lesson 1", f"Lesson {n}"))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


web = http.server.ThreadingHTTPServer(("127.0.0.1", site_port), functools.partial(Quiet, directory=str(site)))
threading.Thread(target=web.serve_forever, daemon=True).start()

cfg = Config(jobs_dir=root / "jobs", output_dir=root / "notes", smart_ranking=False, capture_port=port)
app = srv.create_app(cfg, "test-token", settings_path=root / "settings.json")


@app.middleware("http")
async def old_server(request, call_next):
    if request.url.path == "/health" and (root / "old").exists():
        return srv.JSONResponse({"ok": True, "app": "notesos", "authorized": True})
    return await call_next(request)


print("ready", flush=True)
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
