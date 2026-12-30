"""What each model call cost: one line per call in <job>/usage.jsonl.

Claude prices are Anthropic's list prices per million tokens (Vertex AI bills separately and may differ);
other companies' come from the genai-prices list that ships with Pydantic AI. Override or add models with `prices:` in config.yaml, e.g. {claude-opus-5-5: [4, 20]}.
"""

from __future__ import annotations

import json
import threading
import time
from functools import lru_cache
from pathlib import Path
from statistics import median

# model -> (input, output) $ per million tokens
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}
CACHE_READ = {"claude-opus-5-5": 0.05, "claude-sonnet-5-5": 0.05}  # x input price; others 0.1
CACHE_WRITE = 1.25  # x input price (5-minute cache)
FILE = "usage.jsonl"

_lock = threading.Lock()


def price(model: str, prices: dict | None = None) -> tuple[float, float] | None:
    """(input, output) $ per million tokens: yours, then the table above, then the genai-prices list."""
    p = (prices or {}).get(model) or PRICES.get(model) or _listed(model)
    return (float(p[0]), float(p[1])) if p else None


@lru_cache(maxsize=None)
def _listed(model: str) -> tuple[float, float] | None:
    company, colon, name = model.partition(":")
    if not colon:
        company, name = "anthropic", model
    if company == "ollama":
        return (0.0, 0.0)  # runs on this computer
    from genai_prices import Usage, calc_price

    company = {"bedrock": "aws", "google-cloud": "google", "openai-chat": "openai"}.get(company, company)
    try:
        # A normal-sized call: some models charge more above a very long input.
        one = [float(calc_price(Usage(**{k: 1000}), model_ref=name, provider_id=company).total_price) * 1000
               for k in ("input_tokens", "output_tokens")]
    except Exception:  # noqa: BLE001 - not on the list
        return None
    return one[0], one[1]


def cost(model: str, input_tokens: int, output_tokens: int, cache_read: int = 0, cache_write: int = 0,
         prices: dict | None = None) -> float | None:
    """Dollars for one call, or None if the model's price is unknown."""
    p = price(model, prices)
    if p is None:
        return None
    inp, out = p
    read = CACHE_READ.get(model, 0.1)
    return (input_tokens * inp + output_tokens * out + cache_read * inp * read
            + cache_write * inp * CACHE_WRITE) / 1_000_000


def record(log_dir: Path | None, kind: str, model: str, usage, prices: dict | None = None,
           discount: float = 1.0, seconds: float | None = None, effort: str | None = None) -> dict:
    """Append one call's usage (an API `usage` object or a dict) to log_dir/usage.jsonl.
    discount: price multiplier (0.5 for the Batches API). seconds: how long the call took."""
    get = (lambda k: usage.get(k) or 0) if isinstance(usage, dict) else (lambda k: getattr(usage, k, 0) or 0)
    row = {
        "time": round(time.time(), 1), "kind": kind, "model": model,
        "input_tokens": get("input_tokens"), "output_tokens": get("output_tokens"),
        "cache_read": get("cache_read_input_tokens"), "cache_write": get("cache_creation_input_tokens"),
    }
    usd = cost(model, row["input_tokens"], row["output_tokens"], row["cache_read"], row["cache_write"], prices)
    row["usd"] = usd * discount if usd is not None else None
    if seconds is not None:
        row.update(seconds=round(seconds, 1), effort=effort)
    if discount != 1.0:
        row["batch"] = True
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        with _lock, open(log_dir / FILE, "a") as f:
            f.write(json.dumps(row) + "\n")
    return row


def read(log_dir: Path, since: float = 0) -> list[dict]:
    path = log_dir / FILE
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("time", 0) >= since:
            rows.append(row)
    return rows


def total(rows: list[dict]) -> dict:
    known = [r["usd"] for r in rows if r.get("usd") is not None]
    return {
        "calls": len(rows),
        "input_tokens": sum(r["input_tokens"] + r.get("cache_read", 0) + r.get("cache_write", 0) for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "usd": round(sum(known), 4) if known else (0.0 if not rows else None),
    }


def summary(rows: list[dict]) -> str:
    t = total(rows)
    if not t["calls"]:
        return "AI: no new calls (all cached)"
    usd = f"≈ ${t['usd']:.2f}" if t["usd"] is not None else "price unknown for this model"
    who = "Claude" if all(str(r.get("model", "")).startswith("claude") for r in rows) else "AI"
    return (f"{who}: {t['calls']} call{'s' if t['calls'] != 1 else ''} · {t['input_tokens'] / 1000:.0f}k in / "
            f"{t['output_tokens'] / 1000:.0f}k out · {usd}")


def average_cost(jobs_dir: Path, model: str, kind: str, least: int = 3) -> float | None:
    """Average $ of past full-price calls of this kind with this model; None before there are `least`."""
    costs = []
    for path in jobs_dir.glob(f"*/{FILE}"):
        costs += [r["usd"] for r in read(path.parent) if r.get("kind") == kind and r.get("usd")
                  and not r.get("batch") and r.get("model") == model]
    return sum(costs) / len(costs) if len(costs) >= least else None


def usual_seconds(jobs_dir: Path, model: str, effort: str, kind: str, least: int = 1) -> float | None:
    """The middle value of how long recent calls like this took; None before there are `least` of them."""
    rows = []
    for folder in (jobs_dir, jobs_dir / "_courses"):
        for path in folder.glob(f"*/{FILE}"):
            rows += [r for r in read(path.parent) if r.get("kind") == kind and r.get("seconds")
                     and r.get("model") == model and r.get("effort") == effort]
    if len(rows) < least:
        return None
    rows.sort(key=lambda r: r["time"])
    return median(r["seconds"] for r in rows[-20:])
