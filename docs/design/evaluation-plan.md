# Evaluation plan

**Status (2026-12-29):** proposed, nothing built. To be built before [screenshot-selection-plan.md](screenshot-selection-plan.md), so that fix is the first change measured with it.

**Goal:** after any change, answer three questions with evidence: are the notes more or less accurate, did anything go missing, and what do they cost now?

## What exists, what's missing

`tests/quality/compare.py` makes notes twice for one job, with two **settings**, and shows them side by side with cost and readable words. Missing:

- comparing old **code** with new code
- any score for accuracy or completeness (its own help text says "your judgement decides")
- a fixed set of videos, and a history of results

The 119 unit tests check that the code works, not that the notes are good.

## Test videos

| Video | Kind | Length | Why |
|---|---|---|---|
| Vizuara, ontology and guardrails | shared screen + handwriting | 70 min | the one that lost its screenshots |
| Google engineers talk | slides + webcam + faces | 28 min | the one too-strict settings broke |
| IBM medallion | lightboard | 8 min | short: one Claude call |
| IBM cybersecurity 2027 | lightboard | 20 min | dense talk, little readable text |
| Coursera, state of AI adoption | browser capture | 16 min | the extension path; no video file |

All are already on this computer. The videos stay in `jobs/` (gitignored); only the checklists and scores go in git. So the evaluation runs here, not in GitHub CI.

## Checklists (the "right answers")

One file per video, `tests/quality/truth/<job>.yaml`:

- **facts:** 15–20 things the notes must contain, each with its time. *Example: "Plain prompting uses ~800 tokens per check (on screen), 62:25".*
- **screens:** 5–12 moments that must be captured, as time ranges. *Example: "SEPA nested boxes, 33:00–35:00".*
- **traps:** mistakes seen before that must not come back. *Example: "100 tokens per check"; "Priya messaged Nordic Cloud".*

I draft them from the video's captions and screenshots, **not from the notes**, so the notes aren't marking themselves. You check them: about 10 minutes per video. Until you have, reports are labelled "unchecked".

## Level 1 · Free check

`tests/quality/evaluate.py` with no options. Runs only the local steps on the 5 videos; no Claude calls.

| Measure | Better is |
|---|---|
| Must-have screens among the screenshots offered to Claude | higher |
| Chapters or 5-minute stretches with no screenshot | lower |
| Near-duplicate screenshots offered | lower |
| Images sent, and estimated cost | lower, if the rest holds |
| Time taken | lower |

- Videos run in parallel. Aim: about a minute, by starting from the screenshots already captured.
- `--recapture` also takes the screenshots again from the video, for changes to `scenes.py`. Slower.
- **Fails** if a must-have screen that was found before is now lost.

## Level 2 · Paid check

`evaluate.py --full`: makes the notes for real, then scores them. Shows the estimate and asks before spending.

1. **Accuracy.** A judge gets the notes, captions and the screenshots used. For each chapter it lists claims that are wrong or unsupported, with a quote and a time. Score: wrong claims per 1,000 words, split into serious (a wrong number, name or meaning) and minor.
2. **Completeness.** For each fact on the checklist: present, partly, or missing. For each trap: did it come back?
3. **Old against new.** The judge sees both versions as "1" and "2" without knowing which is new, then again with the order swapped. If its choice flips, that's a tie.
4. **Efficiency.** Dollars, tokens and time from the cost log, and the share of images sent that end up in the notes.

**The judge** is Opus 5.5; Sonnet 5.5 writes the notes. Screens win over captions when they disagree.

**Checking the judge first.** Before trusting it, run it on the first Vizuara notes, whose mistakes we know: ~100 instead of ~800 tokens, Priya messaging the wrong company, a rule's reason said to be missing. If it doesn't find them, fix the judge before using its scores.

## The verdict

For each video and overall: **better, same or worse**.

- **Worse** if there is any new serious mistake, a trap returns, or a fact or must-have screen is lost. A lower cost never makes up for it.
- **Better** if accuracy, completeness or screens improve and none gets worse. Same quality for less money also counts.
- **Same** otherwise.
- **Noise:** the same settings give slightly different notes each time. The first run makes the baseline twice for the two short IBM videos to see how much scores move by themselves; smaller differences count as "same". A close or "worse" result is run once more before it's believed.

## Old against new code

- `evaluate.py --save-baseline` stores the scores, notes and screenshots for the current commit in `jobs/_eval/<commit>/`, and the scores in `tests/quality/baseline.json` (in git).
- Every later run compares with that baseline, so the old version isn't paid for again.
- The result records the commit, settings, model and judge version. If the judge or a checklist changes, the saved baseline notes are scored again; scores from different judges are never compared.
- After you accept a change, its results become the new baseline.

## The report

`jobs/_eval/<run>/index.html`: the verdict on top, one row per video (old → new for each measure), then the exact wrong claims, missing facts and lost screens, with both versions' screenshots side by side. `tests/quality/history.csv` keeps one line per run to show the trend.

## Tools

Nothing new to install: Claude (already set up through Vertex), tesseract, pytest and the existing script. promptfoo, DeepEval and Langfuse were considered. They run prompts and judges well, but the screenshot checks, the video inputs and the cost log would still be our own code. Worth another look if several people start changing prompts often.

## Cost

Measured from your jobs' real sizes where possible; judge output is an estimate.

| | About |
|---|---|
| Level 1 | free |
| Making the 5 sets of notes | $1.10 |
| Accuracy judge (5 videos) | $1.20 |
| Completeness + old against new | $1–1.50 |
| **One full run** | **$3–4** |
| First baseline, with the noise check and judge check | $3–4, once |

`--full --only <video>` runs a single video: about $0.40 for a short one.

## Steps

1. **Checklists:** draft all 5; you check them.
2. **Level 1**, with the baseline saved from today's code. *Done when* it reports the missing Vizuara screens by itself.
3. **Judge**, tested on the first Vizuara notes. *Done when* it finds the known mistakes. About $0.50.
4. **Level 2**, the verdict and report. Save the full baseline.
5. **First real use:** the screenshot fix, step by step with Level 1, then one full run.

Unit tests cover the scoring and verdict rules with a fake judge, so they stay free and run in CI.

## Limits

- Five videos can't cover everything. When a video goes wrong in real use, add its mistake as a trap, or add the video.
- An AI judge can be wrong. It must quote its evidence, so you can check any finding.
- Tuning only to these five could hide problems elsewhere. Try one new video before each release.
- Today's Vizuara job was remade with special settings. The baseline must be made again with the normal settings, or the "before" would look better than it was.
