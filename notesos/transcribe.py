"""Timestamped transcript: YouTube captions when available, Whisper otherwise."""

from __future__ import annotations

import json
from pathlib import Path

from .config import Config
from .ingest import Source
from .progress import task
from .util import log, read_json, run, write_json

# A segment is {"start": float, "end": float, "text": str}


def transcribe(src: Source, cfg: Config, job_dir: Path) -> list[dict]:
    cache = job_dir / "transcript.json"
    if cache.exists():
        return read_json(cache)

    segments: list[dict] = []
    if src.kind == "capture":
        segments = _from_capture(job_dir / "captions.json")
        if not segments:
            segments = _from_captured_audio(job_dir / "audio", cfg)
        if not segments:
            raise RuntimeError("No captions or audio were captured for this lesson, so there is no transcript yet.")
    elif src.captions_path:
        segments = _from_json3(Path(src.captions_path))
    if not segments:
        segments = _whisper(Path(src.video_path), cfg, job_dir)
    if not segments:
        raise RuntimeError("The transcript is empty. Is there speech in this video?")

    write_json(cache, segments)
    log(f"Transcript ready: {len(segments)} segments")
    return segments


def _from_json3(path: Path) -> list[dict]:
    """Parse YouTube json3 captions into sentence-ish segments."""
    data = json.loads(path.read_text())
    out: list[dict] = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs:
            continue
        text = "".join(s.get("utf8", "") for s in segs).replace("\n", " ").strip()
        if not text:
            continue
        start = ev.get("tStartMs", 0) / 1000
        end = start + ev.get("dDurationMs", 0) / 1000
        out.append({"start": start, "end": end, "text": text})
    return _merge_short(out)


def _from_capture(path: Path) -> list[dict]:
    """Captions sent by the browser extension. Rewatching can send the same line twice; keep one."""
    if not path.exists():
        return []
    seen: dict[tuple[int, str], dict] = {}
    for c in read_json(path):
        text = " ".join(str(c.get("text", "")).split())
        if not text:
            continue
        start = float(c["start"])
        end = float(c.get("end") or start)
        seen.setdefault((round(start * 10), text), {"start": start, "end": max(end, start), "text": text})
    return _merge_short(sorted(seen.values(), key=lambda c: c["start"]))


def _merge_short(segments: list[dict], target_chars: int = 200) -> list[dict]:
    """Auto-captions come in tiny fragments; join them into readable lines."""
    merged: list[dict] = []
    for seg in segments:
        if merged and len(merged[-1]["text"]) < target_chars and seg["start"] - merged[-1]["end"] < 2.0:
            merged[-1]["text"] += " " + seg["text"]
            merged[-1]["end"] = max(merged[-1]["end"], seg["end"])
        else:
            merged.append(dict(seg))
    return merged


def _from_captured_audio(audio_dir: Path, cfg: Config) -> list[dict]:
    """Tab audio recorded by the extension when the lesson had no captions.

    Each piece starts at a known video time `t` and was played at `rate`, so a Whisper time `s`
    inside it is video time t + s * rate. Rewatched parts give overlapping pieces; the first piece
    (in video order) that covers a moment wins.
    """
    pieces = []
    for meta in sorted(audio_dir.glob("a*.json")):
        webm = meta.with_suffix(".webm")
        if webm.exists():
            m = read_json(meta)
            pieces.append((float(m["t"]), float(m.get("rate") or 1.0), webm))
    if not pieces:
        return []
    pieces.sort(key=lambda p: p[0])
    log(f"No captions; transcribing {len(pieces)} recorded audio piece(s) with Whisper ({cfg.whisper_model})")
    model = _model(cfg)
    covered: list[tuple[float, float]] = []
    out: list[dict] = []
    for t, rate, webm in pieces:
        wav = webm.with_suffix(".wav")
        if not wav.exists():
            run(["ffmpeg", "-y", "-v", "error", "-i", str(webm), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
        samples = _load_wav(wav)
        if len(samples) < 16000 // 2:  # under half a second
            continue
        span = (t, t + len(samples) / 16000 * rate)
        segs, _ = model.transcribe(samples, language=cfg.language, vad_filter=True)
        for seg in segs:
            start, end = t + seg.start * rate, t + seg.end * rate
            mid = (start + end) / 2
            text = seg.text.strip()
            if text and not any(a <= mid < b for a, b in covered):
                out.append({"start": start, "end": end, "text": text})
        covered.append(span)
    out.sort(key=lambda s: s["start"])
    return _merge_short(out)


def _model(cfg: Config):
    import logging

    import ctranslate2
    from faster_whisper import WhisperModel

    ctranslate2.set_log_level(logging.ERROR)  # its tips are printed straight to the terminal, over the progress

    return WhisperModel(cfg.whisper_model, device="auto", compute_type="int8")


def _whisper(video: Path, cfg: Config, job_dir: Path) -> list[dict]:
    audio = job_dir / "audio.wav"
    if not audio.exists():
        with task("Extracting audio"):
            run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(audio)])

    log(f"No captions; transcribing with Whisper ({cfg.whisper_model}), which takes a while for long videos")
    with task(f"Loading Whisper ({cfg.whisper_model})"):
        model = _model(cfg)
    with task("Transcribing", unit="s") as t:
        # Pass decoded samples rather than a path: faster-whisper's own decoder (PyAV) breaks across versions.
        segments, info = model.transcribe(_load_wav(audio), language=cfg.language, vad_filter=True)
        t.update(total=info.duration)
        out = []
        for seg in segments:
            out.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
            t.update(seg.end, note=f"transcribed up to {int(seg.end // 60)} min" if len(out) % 50 == 0 else None)
        t.finish(f"Transcribed with Whisper (language: {info.language})")
    return _merge_short(out)


def _load_wav(path: Path):
    """16 kHz mono 16-bit WAV (as written by ffmpeg above) -> float32 numpy array."""
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
