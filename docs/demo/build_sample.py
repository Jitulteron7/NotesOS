"""Build the sample notes in docs/demo/sample-notes/ (linked from the README).

Everything here is made up: an invented lecture, text written for this demo, slides drawn with
Pillow. It runs the real renderer (notesos.render), so the output is what a real run produces.
No Claude calls and no downloads. Run it after changing the templates:

    .venv/bin/python docs/demo/build_sample.py
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from notesos.ingest import Source
from notesos.render import render

HERE = Path(__file__).resolve().parent
W, H = 1280, 720
BLUE, DARK, INK, MUTED, LIGHT = "#2563eb", "#0f172a", "#1e293b", "#64748b", "#eef2ff"

FONT_DIRS = ["/System/Library/Fonts/Supplemental", "/Library/Fonts", "/usr/share/fonts/truetype/dejavu",
             "/usr/share/fonts/truetype/liberation"]


def font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    names = (["Courier New Bold.ttf", "DejaVuSansMono-Bold.ttf"] if bold else ["Courier New.ttf", "DejaVuSansMono.ttf"]) \
        if mono else (["Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"] if bold
                      else ["Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"])
    for d in FONT_DIRS:
        for n in names:
            if (Path(d) / n).exists():
                return ImageFont.truetype(str(Path(d) / n), size)
    return ImageFont.load_default(size)


def canvas(bg: str = "white") -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), bg)
    return img, ImageDraw.Draw(img)


def arrow(d: ImageDraw.ImageDraw, x1: int, y1: int, x2: int, y2: int, color: str = MUTED) -> None:
    d.line([(x1, y1), (x2, y2)], fill=color, width=4)
    if y1 == y2:
        d.polygon([(x2, y2), (x2 - 16, y2 - 10), (x2 - 16, y2 + 10)], fill=color)
    elif y2 < y1:  # pointing up
        d.polygon([(x2, y2), (x2 - 10, y2 + 16), (x2 + 10, y2 + 16)], fill=color)
    else:  # pointing down
        d.polygon([(x2, y2), (x2 - 10, y2 - 16), (x2 + 10, y2 - 16)], fill=color)


def slide_title(path: Path) -> None:
    img, d = canvas(DARK)
    d.rectangle([0, 0, 24, H], fill=BLUE)
    d.text((100, 230), "Retrieval-Augmented", font=font(88, True), fill="white")
    d.text((100, 335), "Generation", font=font(88, True), fill="#93c5fd")
    d.text((104, 470), "Giving language models an open book", font=font(36), fill="#cbd5e1")
    d.text((104, 620), "Demo lecture · made up for the Notes OS sample", font=font(24), fill="#64748b")
    img.save(path, quality=92)


def slide_pipeline(path: Path) -> None:
    img, d = canvas()
    d.text((70, 50), "The retrieval pipeline", font=font(52, True), fill=INK)
    d.rectangle([70, 118, 190, 124], fill=BLUE)
    boxes = ["Question", "Embed", "Vector\nsearch", "Top-k\npassages", "LLM +\nprompt", "Answer"]
    bw, bh, gap, y = 150, 120, 40, 250
    x = 70
    for i, label in enumerate(boxes):
        fill = BLUE if i in (0, 5) else LIGHT
        ink = "white" if i in (0, 5) else INK
        d.rounded_rectangle([x, y, x + bw, y + bh], radius=18, fill=fill, outline=BLUE, width=3)
        d.multiline_text((x + bw / 2, y + bh / 2), label, font=font(26, True), fill=ink, anchor="mm", align="center")
        if i < len(boxes) - 1:
            arrow(d, x + bw + 4, y + bh // 2, x + bw + gap - 2, y + bh // 2)
        x += bw + gap
    sx = 70 + 2 * (bw + gap)
    d.rounded_rectangle([sx - 20, 470, sx + bw + 20, 570], radius=18, fill="#fef3c7", outline="#d97706", width=3)
    d.multiline_text((sx + bw / 2, 520), "Document\nstore", font=font(26, True), fill="#92400e", anchor="mm", align="center")
    arrow(d, sx + bw // 2, 466, sx + bw // 2, y + bh + 4, "#d97706")
    d.text((70, 640), "Index once offline  ·  retrieve on every question", font=font(26), fill=MUTED)
    img.save(path, quality=92)


def slide_code(path: Path) -> None:
    img, d = canvas("#0b1220")
    d.text((70, 44), "Indexing and answering, in code", font=font(44, True), fill="white")
    lines = [
        ("# index once, ahead of time", "#64748b"),
        ("chunks  = split(doc, size=500, overlap=50)", "#e2e8f0"),
        ("vectors = embed(chunks)", "#e2e8f0"),
        ("index.add(vectors, chunks)", "#e2e8f0"),
        ("", ""),
        ("# on every question", "#64748b"),
        ("hits   = index.search(embed(question), k=4)", "#e2e8f0"),
        ("prompt = build_prompt(question, hits)", "#e2e8f0"),
        ("answer = llm(prompt)", "#86efac"),
    ]
    d.rounded_rectangle([60, 130, W - 60, 660], radius=20, fill="#111a2e", outline="#1e3a5f", width=2)
    y = 165
    for text, color in lines:
        if text:
            d.text((100, y), text, font=font(32, mono=True), fill=color)
        y += 54
    img.save(path, quality=92)


def slide_chunks(path: Path) -> None:
    img, d = canvas()
    d.text((70, 50), "Chunk size changes answer quality", font=font(50, True), fill=INK)
    d.text((70, 122), "Illustrative numbers from the demo lecture", font=font(26), fill=MUTED)
    sizes = [("100", 52), ("250", 71), ("500", 84), ("1000", 76), ("2000", 58)]
    x0, base, bar_w, gap = 140, 640, 140, 60
    d.line([(100, 200), (100, base)], fill="#cbd5e1", width=3)
    d.line([(100, base), (W - 80, base)], fill="#cbd5e1", width=3)
    for i, (label, score) in enumerate(sizes):
        x = x0 + i * (bar_w + gap)
        top = base - int(score * 4.6)
        d.rounded_rectangle([x, top, x + bar_w, base], radius=10, fill=BLUE if label == "500" else "#93c5fd")
        d.text((x + bar_w / 2, top - 28), f"{score}%", font=font(28, True), fill=INK, anchor="mm")
        d.text((x + bar_w / 2, base + 30), f"{label} tokens", font=font(24), fill=MUTED, anchor="mm")
    img.save(path, quality=92)


FRAMES = [
    ("f001", slide_title, 12, "Title slide: giving language models an open book"),
    ("f002", slide_pipeline, 246, "The retrieval pipeline from question to answer"),
    ("f003", slide_code, 532, "Indexing and answering in a few lines"),
    ("f004", slide_chunks, 610, "Answer quality by chunk size (illustrative)"),
]

CHAPTERS = [
    {
        "title": "Why models need outside knowledge", "start": 0,
        "markdown": """A language model only knows what was in its training data, and that data stops at a cutoff date. Ask it about last week's release notes or your company's refund policy and it either admits it doesn't know or, worse, makes something up.

{{frame:f001}}

**Retrieval-augmented generation (RAG)** gives the model an open book. Before it answers, the system looks up relevant passages and pastes them into the prompt, so the model answers *from those passages* instead of from memory.

The speaker names two benefits:

- **Freshness.** Update the document store and the answers change. No retraining.
- **Traceability.** Every answer can point at the passages it was based on, so a reader can check it.""",
        "key_points": ["Models only know their training data, which has a cutoff",
                       "RAG looks up passages first and answers from them",
                       "Updating documents updates answers without retraining"],
        "frames": ["f001"],
    },
    {
        "title": "The retrieval pipeline", "start": 215,
        "markdown": """Retrieval has two phases. Indexing happens once, offline. Retrieval happens on every question.

{{frame:f002}}

1. **Embed the question.** An embedding model turns the question into a vector, a list of numbers that places it near texts with a similar meaning.
2. **Search the vector store.** Find the stored passages whose vectors are closest to the question's.
3. **Keep the top *k*.** Four to eight passages is typical. More adds noise and cost.
4. **Build the prompt.** Put the passages first, then the question, and tell the model to answer only from them.
5. **Answer, with sources.** Return the answer along with which passages were used.

> The most common mistake is skipping step 4's instruction. Without "answer only from the passages", models happily fall back on memory.""",
        "key_points": ["Index once offline, retrieve on every question",
                       "Embeddings place similar meanings close together",
                       "Tell the model to answer only from the passages"],
        "frames": ["f002"],
    },
    {
        "title": "Chunking and embeddings", "start": 505,
        "markdown": """Documents are split into **chunks** before they are embedded. The split decides what the search can find.

{{frame:f003}}

- **Small chunks** (about 100 tokens) match precisely but lose the surrounding context.
- **Large chunks** (2,000 tokens) keep context but dilute the match with unrelated text.
- **Overlap** of 10% repeats the end of one chunk at the start of the next, so a sentence cut in half is still found.

{{frame:f004}}

In the speaker's test, about 500 tokens gave the best answers. Treat that as a starting point and measure on your own documents.""",
        "key_points": ["Chunk size trades precision against context",
                       "Overlap keeps sentences that were cut at a boundary",
                       "About 500 tokens is a starting point; measure on your own data"],
        "frames": ["f003", "f004"],
    },
    {
        "title": "Checking the answers", "start": 745,
        "markdown": """A RAG system can fail in the search or in the answer, so test them separately.

| What to check | How | Failure looks like |
|---|---|---|
| **Retrieval hit rate** | For 50 known questions, is the right passage in the top *k*? | The answer is missing from the passages shown to the model |
| **Faithfulness** | Does every claim in the answer appear in the passages? | A confident answer that no passage supports |
| **Freshness** | Change a document, ask again | The old answer comes back |

Start with the hit rate. If the right passage isn't retrieved, no prompt can fix it.""",
        "key_points": ["Test the search and the answer separately",
                       "Start with retrieval hit rate on questions you know",
                       "If the right passage isn't retrieved, prompt changes won't help"],
        "frames": [],
    },
]

OVERVIEW = {
    "title": "How Retrieval-Augmented Generation Works",
    "tldr": ("Language models only know their training data, so RAG looks up relevant passages for each question and gives "
             "them to the model as an open book. The lecture walks through the pipeline, how chunk size and overlap change "
             "what the search can find, and how to test the search and the answer separately."),
    "key_takeaways": [
        "RAG answers from passages retrieved at question time instead of from the model's memory.",
        "Updating the document store updates the answers, with no retraining.",
        "Chunk size trades precision against context; about 500 tokens is a sensible starting point.",
        "Tell the model to answer only from the passages, or it will fall back on memory.",
        "Check retrieval hit rate first: a passage that isn't retrieved can't be fixed by a better prompt.",
    ],
    "glossary": [
        {"term": "RAG", "definition": "Retrieval-augmented generation: look up passages first, then answer from them."},
        {"term": "Embedding", "definition": "A vector of numbers that places a text near others with a similar meaning."},
        {"term": "Vector store", "definition": "A database that finds the stored vectors closest to a query vector."},
        {"term": "Chunk", "definition": "A piece of a document, sized for embedding and retrieval."},
        {"term": "Top-k", "definition": "The k closest passages the search returns for a question."},
        {"term": "Faithfulness", "definition": "Whether every claim in an answer is supported by the retrieved passages."},
    ],
    "review_questions": [
        {"question": "Why does RAG not need retraining when a document changes?",
         "answer": "The document is looked up at question time, so a change to the store changes the next answer."},
        {"question": "What goes wrong with very small chunks? With very large ones?",
         "answer": "Small chunks lose context; large chunks dilute the match with unrelated text."},
        {"question": "Why is the 'answer only from the passages' instruction important?",
         "answer": "Without it the model may fall back on memory and ignore the retrieved passages."},
        {"question": "Which should you measure first, retrieval or answers, and why?",
         "answer": "Retrieval: if the right passage isn't found, no prompt change can fix the answer."},
    ],
}


def build() -> Path:
    out_root = HERE
    target = HERE / "sample-notes"
    shutil.rmtree(target, ignore_errors=True)
    with tempfile.TemporaryDirectory() as tmp:
        paths = {}
        for fid, draw, _, _ in FRAMES:
            p = Path(tmp) / f"{fid}.jpg"
            draw(p)
            paths[fid] = p
        times = {fid: t for fid, _, t, _ in FRAMES}
        captions = {fid: c for fid, _, _, c in FRAMES}
        chapters = []
        for number, c in enumerate(CHAPTERS, 1):
            section = {
                "title": c["title"], "start": c["start"], "notes_markdown": c["markdown"],
                "key_points": c["key_points"],
                "frames": [{"frame_id": f, "path": str(paths[f]), "time": times[f], "caption": captions[f]}
                           for f in c["frames"]],
            }
            chapters.append({"number": number, "title": c["title"], "start": c["start"], "sections": [section]})
        src = Source(job_id="sample", title="sample-notes", video_path="demo-lecture.mp4", duration=14 * 60 + 20,
                     channel="Notes OS demo")
        return render(src, chapters, OVERVIEW, out_root, ["book"])


if __name__ == "__main__":
    print(build())
