# What it costs

Every AI call is logged with its tokens and price in `jobs/<id>/usage.jsonl`. Each run ends with a line like `Claude: 3 calls · 41k in / 9k out · ≈ $0.35`, and the extension popup shows each lesson's cost.

```bash
notesos cost                      # every job, plus the total
notesos cost cap-1a2b3c4d5e6f     # one job
notesos cost "machine learning"   # one course (its lessons and course book)
```

Claude prices are Anthropic's list prices; Vertex AI bills separately and may differ. Other companies' prices come from the list that ships with Pydantic AI. Set `prices:` in config.yaml for other rates.

**You always say yes first.** Downloading, the transcript and the screenshots are free, so they're done first. Then Notes OS shows the cost and the time, and waits:

```
  10 sections to write · 3 already done · then the summary
  Cost: about $0.42–$0.68 with claude-sonnet-5-5 (from your past runs; list prices)
  Time: about 1–2 minutes
  Enter start · b batch, half price (usually done within an hour) · m model · n not now ›
```

- `n` spends nothing and keeps everything done so far. Remaking notes keeps the old ones until you say yes.
- `m` lists the models with this video's price on each. `b` appears when an Anthropic API key (or `ant auth login`) is available. With several videos, `a` says yes to all of them.
- Above `cost_warn_usd` (default $5), or when the model's price isn't known, Enter alone doesn't start: type `y`.
- Scripts and piped commands can't answer, so they show the estimate and stop with exit code 3. Add `--yes` to go ahead.
- In the extension, the same question appears on the lesson page. If you leave without answering, the lesson waits in the popup, where **Make all** says yes to every waiting lesson.
- If anything changes before your yes (more captured, another model or note setting), you get a new estimate.

**Half price for videos you don't need right away:** `notesos <url or file> --batch` sends all sections as one batch to Anthropic's Message Batches API at 50% of the normal price. Most batches finish within an hour (at most 24 hours). You can stop with Ctrl-C and run the same command later: it picks the same batch up again. Vertex AI's Claude docs offer no batch API, so this needs an Anthropic API key or `ant auth login` (`notesos setup`), billed by Anthropic rather than Google Cloud. Normal runs keep using `provider`. Lessons from the extension never use batch.

The course book is rebuilt after every finished lesson for free. A new course summary is due only when the course has grown a lot (5 more lessons, or 50% more); its cost is then part of that lesson's question. You can also ask for one with **Refresh course summary** in the popup or `notesos course`; both show the cost first.
