# Ask before making notes: plan

**Status (2026-12-30):** built and tested with made-up AI replies. One real run on 2026-12-30 (8-minute video, Sonnet 5.5): estimated $0.04–$0.06 and about 30 seconds, really $0.06 and 26 seconds; without a yes it stopped with nothing spent or changed.

Different from the plan: the cost estimate now uses past costs per kind of call. The old formula counted the summary as 0.3 of a section, but in six past Sonnet runs it cost 1–2.6 times as much, so short videos were estimated too low.

**Goal:** Notes OS never pays for AI work until the user has seen the cost and the time, and said yes. This holds for every way of making notes.

## The rules

1. **No yes, no spending.** No answer, a closed window or an error all count as "no".
2. **One yes covers exactly what was shown.** If the work, model or settings change afterwards, it asks again.
3. **Saying no loses nothing.** The download, transcript, captures and any older notes stay as they were.
4. **Nothing to pay for, nothing to ask.** Reopening or re-rendering finished notes doesn't ask.

## What the user sees

Numbers are examples.

```
  1 section to write
  Cost: about $0.05–$0.08 with claude-sonnet-5-5 (from your past runs; list prices)
  Time: about 30 seconds
  Enter start · m model · n not now ›
```

The question comes after the download and transcript, which cost no AI money, because only then is the number of sections known. A rough cost and time is still shown at the start, as soon as the video's length is known.

## Where it stands today

| Path | Asks today? | Gap |
|---|---|---|
| Terminal: `notesos`, `make`, `finish` | Yes, cost only | No time. Doesn't ask when only the overview or topic chapters are left to write |
| Scripts, or an AI app running the command | No | Goes ahead without asking |
| `--yes` | Skips the question | Shows the exact estimate only as a warning over the limit |
| Extension: lesson ends, user leaves it, "Make notes now", "Remake notes" | No | Starts straight away |
| Course summary: automatic, popup button, `notesos course` | No | Starts straight away |
| Batch sections that failed | No | Rewritten at full price without asking |

## How it works

```
free steps: download · transcript · screenshots · sections
        │
        ▼
   estimate (cost + time + an id for exactly this work)
        │
        ▼
   ask ── no ──► stop, everything saved
        │ yes
        ▼
   paid steps: sections · overview · topic chapters · course summary
```

- **One estimate for the whole run.** It covers the sections, the overview, topic chapters and a course summary if one is due, so one run asks once.
- **An estimate id.** This is a fingerprint of the requests to send, the model and the settings. A yes is only good for that id.
- **A lock on the paid call.** `llm._call` and the batch sender refuse to run without an approval. If a future feature forgets to ask, it fails with a clear message and spends nothing.
- **Each place only supplies the question.** The terminal shows a prompt, the extension shows buttons, and scripts pass `--yes`. The planned AI-app connector ([plugin plan](plugin-and-library-plan.md)) can use the same estimate and approval.

### Time estimate

- Save how long each call takes in `usage.jsonl`. Today it stores only when a call finished.
- Time = rounds of sections (sections ÷ calls in parallel, rounded up) × usual section time + overview time + any chapter or course call.
- The usual time is the middle value of recent calls with the same model and effort. Until there are some, use a starting value and say "rough guess".
- **The overview needs its own time.** It took 16–20 seconds in five past Sonnet runs.
- Show rounded values ("about 1 minute", "2–3 minutes"), never exact seconds.
- Batch shows "usually within an hour, at most 24 hours".

## Edge cases

### Losing work

| Case | What happens |
|---|---|
| **Remake, then "no"** | Today the old section notes are deleted *before* the question. They'll be set aside and put back on no, an error or Ctrl-C, and removed only once the new notes are finished |
| **`--fresh`, then "no"** | Same: today the whole job folder is deleted first, including its cost history. It'll be set aside and put back, and cost history is always kept |
| **Remake in the extension, then "Not now"** | The lesson goes back to "done" with its old notes. Today its link to them is cleared at the start |
| **A run fails halfway** | Finished sections are kept. The next run asks again, only for what is left |

### Asking wrongly, or not at all

| Case | What happens |
|---|---|
| Everything is already written | No question |
| Sections are done but the overview or chapters are missing | Asks, for that small part only |
| User changes the model or picks batch at the question | New estimate, asks again |
| Keys pressed during the download | Thrown away before the question, so a stray Enter can't approve it |
| Ctrl-C or closed input at the question | Counts as no |
| Output goes to a file, so the question can't be seen | Treated like a script: stops unless `--yes` |
| Several videos in one command | Asks for each one when it's ready. `a` says yes to all the rest; each estimate is still shown. "No" skips that video and moves on |
| User has walked away from the terminal | Waits, with one beep. Nothing is spent |
| Batch already sent, command run again | Doesn't ask twice: that work was approved and sent. The approval is saved with the batch |
| Some batch sections failed | Asks again, because the rest costs full price |

### Wrong numbers

| Case | What happens |
|---|---|
| Model with no known price | Says "price unknown", shows the Claude Opus figure as a comparison, and needs a typed `y` |
| Free local model (Ollama) | Shows "Free" and still asks, because it can take long |
| First run, or a new model | Says "rough guess" |
| Over `cost_warn_usd` | Needs a typed `y`, as today. In the extension, the amount is shown in red and needs a second click |
| Vertex AI | Says that Google bills separately and may differ, as today |
| Retries or a busy service | Can cost or take more than shown, so it's always "about". The real cost is shown at the end, as today |
| No captions | Says that the sound is transcribed on this computer first: free, but it can take several minutes |

### Extension and server

| Case | What happens |
|---|---|
| Question left open | Doesn't hold up other lessons. The server saves the estimate and stops; a yes starts it again from the saved steps |
| User moves to the next lesson or closes the tab | The lesson waits in the popup as "Ready to make", with a mark on the extension icon |
| Many lessons waiting | Waiting lessons are listed first, with **Make all (N)** and the total cost and time. The popup shows only 6 recent lessons today, so they could otherwise be hidden |
| More of the lesson is captured, or note settings change, while waiting | The old estimate no longer counts. A new one is made and shown |
| Double click, or the popup open in two windows | Starts once |
| Computer or server restarts while waiting | Still waiting afterwards, because it's saved on disk |
| **New extension with an old server** | An old server would start without asking. The extension checks first and says "update Notes OS" instead |
| **Old extension with a new server** | The server never starts without a yes. The lesson waits until the extension is reloaded |

### Course book

| Case | What happens |
|---|---|
| A lesson will trigger a new course summary | Its cost is a line in that lesson's question: "Includes a new course summary" |
| Two lessons finish together, so a summary comes due unexpectedly | Not paid for. The book keeps its old summary and the popup offers "Refresh course summary" |
| "Refresh course summary" or `notesos course` | Shows cost and time, then asks. The cost comes from the length of the lesson summaries, since it grows with the course |
| Nothing changed since the last summary | No question; the book is rebuilt for free |

## Build steps

| Step | What | Main files |
|---|---|---|
| 1 | Estimate for the whole run with time and id, call times saved, the lock on paid calls, safe remake and `--fresh` | `llm.py`, `usage.py`, `pipeline.py`, `batch.py`, new `approval.py` |
| 2 | Terminal question with time, yes to all, scripts stop without `--yes` | `ask.py`, `cli.py`, `shell.py` |
| 3 | Server: prepare → waiting → approved or not now | `server.py` |
| 4 | Extension: question on the page, waiting lessons in the popup, Make all | `content.js`, `popup.js`, `background.js` |
| 5 | Course summary asks | `course.py`, `server.py`, `cli.py` |
| 6 | Docs and changelog | README, `docs/cli.md`, `config.example.yaml` |

All steps ship together: with the lock on, the server can't make notes until step 3 is done.

**For scripts:** without `--yes`, the command prints the estimate, saves the free work and ends with exit code 3, so a script or AI app can tell "needs a yes" from a failure. Declining in a terminal isn't an error (exit code 0).

## How it's tested

- **Every path, with fake AI replies (free):** one test per row in the edge-case tables where it can be automated. Each checks that no AI call was made before the yes.
- **The lock:** calling the AI without an approval must fail, for normal calls and batches.
- **Nothing lost:** compare the job folder and notes before a remake and after saying no. They must be identical.
- **Extension:** the existing browser tests, extended with yes, not now, leaving the page, and old/new version pairs.
- **One real run at the end (about $0.06, asked first):** compare the estimated cost and time with the real ones.

**Done when** every path in "Where it stands today" asks, all tests pass, and the real run lands within or close to the range shown.

## Choices made here

| Question | Choice | Why |
|---|---|---|
| Does `--yes` stay? | Yes, and it now always prints the estimate | Typing it is the user's yes, and scripts need a way |
| Can the extension make notes automatically again, as an option? | No | It would break the "always ask" rule. **Make all** keeps it quick |
| Stop a run that costs more than estimated? | Not in this plan | Stopping halfway leaves unfinished notes. Better to first see how close the estimates are |

**What changes for existing users:** scripts that run `notesos` without `--yes` will stop at the question, and lessons captured in the browser wait for a click.
