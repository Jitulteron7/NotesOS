"""Half-price section notes through Anthropic's Message Batches API (`notesos --batch`).

Batches run asynchronously at 50% of the normal token price; most finish within an hour, all
within 24 hours. Vertex AI's Claude docs offer no batch API, so batch mode always talks to Anthropic
directly: it needs ANTHROPIC_API_KEY (or `ant auth login`), whatever `provider` says.

The batch id is saved in <job>/batch.json, so stopping Notes OS and running the same command again
picks the same batch back up instead of paying for a new one. Sections that fail in the batch are
returned missing; the caller writes them with normal calls.
"""

from __future__ import annotations

import time
from pathlib import Path

import anthropic
from pydantic import BaseModel

from . import usage
from .approval import Approval, check
from .config import Config
from .progress import task
from .util import log, read_json, write_json

STATE = "batch.json"
BATCH_DISCOUNT = 0.5


NO_KEY = ("Batch mode uses Anthropic's API directly (Vertex AI's Claude docs offer no batch API). "
          "Run `notesos setup` to add an API key or sign in, or run without --batch.")


def make_batch_client():
    from .keys import anthropic_client, has_credential

    try:
        client = anthropic_client(max_retries=4)
    except anthropic.AnthropicError as e:
        raise RuntimeError(NO_KEY) from e
    if not has_credential(client):
        raise RuntimeError(NO_KEY)
    return client


def sent_before(job_dir: Path, ids: list[str]) -> dict[str, int] | None:
    """If exactly these sections were already sent as a batch: what else its yes covered (the overview)."""
    path = job_dir / STATE
    state = read_json(path) if path.exists() else {}
    if sorted(state.get("ids", [])) != sorted(ids):
        return None
    return state.get("approved", {"overview": 1, "chapters": 1})  # sent by a version that didn't note it


def run_batch(job_dir: Path, requests: list[tuple[str, str, list[dict], type[BaseModel]]], cfg: Config,
              client=None, sleep=time.sleep, approval: Approval | None = None) -> dict[str, BaseModel]:
    """requests: (custom_id, system, content, schema). Returns {custom_id: parsed reply} for the ones
    that succeeded; waits for the batch to finish. Sending one needs `approval`; picking one up again doesn't."""
    from .llm import NotesError, _params, _parse

    client = client or make_batch_client()
    schemas = {cid: schema for cid, _, _, schema in requests}
    state_file = job_dir / STATE
    state = read_json(state_file) if state_file.exists() else None
    if state and sorted(state.get("ids", [])) == sorted(schemas):
        batch_id = state["id"]
        log(f"Resuming batch {batch_id} ({len(schemas)} section(s))")
    else:
        check(approval, "section", len(requests))
        try:
            batch = client.messages.batches.create(requests=[
                {"custom_id": cid, "params": _params(cfg, system, content, schema, 16000)}
                for cid, system, content, schema in requests
            ])
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, TypeError) as e:
            # TypeError: the SDK found no API key or login at all
            raise RuntimeError(NO_KEY) from e
        batch_id = batch.id
        write_json(state_file, {"id": batch_id, "ids": sorted(schemas), "approved": approval.left()})
        log(f"Sent {len(schemas)} section(s) as batch {batch_id} at half price. Most batches finish within "
            "an hour (at most 24 h); you can stop with Ctrl-C and run the same command again later.")

    last = None
    with task("Waiting for the batch", total=len(schemas)) as bar:
        while True:
            batch = client.messages.batches.retrieve(batch_id)
            if batch.processing_status == "ended":
                break
            c = batch.request_counts
            n = c.succeeded + c.errored + c.canceled + c.expired
            progress = f"{n}/{len(schemas)} done"
            bar.update(n, note=f"batch: {progress}" if progress != last else None)
            last = progress
            sleep(cfg.batch_poll_seconds)
        bar.finish("Batch finished")

    out: dict[str, BaseModel] = {}
    for item in client.messages.batches.results(batch_id):
        cid, result = item.custom_id, item.result
        if cid not in schemas:
            continue
        if result.type != "succeeded":
            log(f"  batch: section {cid} {result.type}")
            continue
        msg = result.message
        kind = "lesson" if schemas[cid].__name__ == "LessonNotes" else "section"
        usage.record(job_dir, kind, cfg.model, msg.usage, cfg.prices, discount=BATCH_DISCOUNT)
        try:
            parsed, err = _parse(msg, schemas[cid])
        except NotesError as e:  # refusal: the normal call will say so too
            parsed, err = None, str(e)
        if parsed is None:
            log(f"  batch: section {cid} not usable ({err})")
            continue
        out[cid] = parsed
    state_file.unlink(missing_ok=True)
    return out
