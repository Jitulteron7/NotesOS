"""The question before anything is paid for (see approval.py): what is left to write, its cost and its time.

    10 sections to write · 3 already done · then the summary
    Cost: about $0.90–$1.40 with claude-sonnet-5-5 (from your past runs; list prices)
    Time: about 1–2 minutes
    Enter start · b batch, half price · m model · n not now

The terminal shows it with `cost_screen`, which returns True to go ahead, False to stop, or settings to
change ({"model": ...} or {"batch": True}), after which the plan is worked out and shown again. The
server sends the same lines to the extension (`as_dict`).
"""

from __future__ import annotations

from .config import Config
from .llm import CostPlan, with_model

# Shown in the model menu, best first. Any other model works with --model (company:model if not Claude).
MODELS = [
    ("claude-opus-5-5", "best notes"),
    ("claude-sonnet-5-5", "very good, about half the price"),
    ("claude-haiku-5-5", "cheapest, for quick summaries"),
]


def money(x: float) -> str:
    return f"${x:.2f}" if x < 100 else f"${x:,.0f}"


def cost_text(plan: CostPlan) -> str:
    if plan.free:
        return "free"
    if plan.high < 0.01:
        return "under $0.01"
    return f"about {money(plan.low)}–{money(plan.high)}"


def time_text(plan: CostPlan) -> str:
    if plan.batch and "section" in plan.calls:
        return "usually within an hour, at most 24 hours"
    return "about " + _span(plan.secs_low, plan.secs_high)


def _span(low: float, high: float) -> str:
    if high <= 90:
        return f"{max(10, round((low + high) / 2 / 10) * 10)} seconds"
    a, b = max(1, round(low / 60)), max(1, round(high / 60))
    return f"{a}–{b} minutes" if a != b else f"{b} minute{'s' if b != 1 else ''}"


EXTRAS = {"overview": "the summary", "chapters": "chapters by topic", "course": "a new course summary"}


def describe(plan: CostPlan) -> list[str]:
    reused = plan.sections - plan.todo
    parts = []
    if plan.todo:
        parts.append(f"{plan.todo} section{'s' if plan.todo != 1 else ''} to write")
        if reused:
            parts.append(f"{reused} already done")
    extras = [what for kind, what in EXTRAS.items() if kind in plan.calls]
    if extras:
        parts.append(("then " if plan.todo else "Left to write: ") + " and ".join(
            [", ".join(extras[:-1]), extras[-1]] if len(extras) > 1 else extras))

    if plan.free:
        cost = f"Cost: free with {plan.model} (it runs on this computer)"
    elif not plan.priced:
        cost = (f"Cost: unknown, no price is known for {plan.model}. "
                f"Claude Opus would be {cost_text(plan)}. Add its price under `prices:` in the settings.")
    else:
        basis = "from your past runs" if plan.from_history else "a guess until you've made a few notes"
        bill = "; Vertex AI bills separately" if plan.vertex else ""
        cost = (f"Cost: {cost_text(plan)} with {plan.model}" + (" as a batch (half price)" if plan.batch else "")
                + f" ({basis}; list prices{bill})")
    rough = "" if plan.time_from_history or plan.batch else " (rough guess until you've made a few notes)"
    lines = [" · ".join(parts), cost, f"Time: {time_text(plan)}{rough}"]
    if plan.over_limit:
        lines.append(f"That's over your {money(plan.limit)} limit (cost_warn_usd in the settings).")
    return lines


def as_dict(plan: CostPlan) -> dict:
    """For the extension. `id` comes back with the yes, so a yes is only good for what was shown."""
    return {
        "id": plan.id, "model": plan.model, "lines": describe(plan), "cost": cost_text(plan) if plan.priced else "cost unknown",
        "time": time_text(plan), "low": plan.low, "high": plan.high, "secs_low": plan.secs_low,
        "secs_high": plan.secs_high, "careful": plan.careful, "course": "course" in plan.calls,
    }


def cost_screen(plan: CostPlan, cfg: Config, ask=input, say=print, batch_ready=None, more: bool = False) -> bool | dict:
    """more: other videos come after this one; "a" (returned as {"all": True}) says yes to them too."""
    from .batch import make_batch_client

    if batch_ready is None:
        def batch_ready() -> bool:
            try:
                make_batch_client()
                return True
            except RuntimeError:
                return False

    say("")
    for line in describe(plan):
        say("  " + line)
    keys = ["y start" if plan.careful else "Enter start"]
    if more:
        keys.append("a yes to all the videos")
    can_batch = not plan.batch and plan.todo and cfg.is_claude and batch_ready()
    if can_batch:
        keys.append("b batch, half price (usually done within an hour)")
    keys += ["m model", "n not now"]
    while True:
        try:
            answer = ask("  " + " · ".join(keys) + " › ").strip().lower()
        except EOFError:
            return False
        if answer in ("y", "yes") or (answer == "" and not plan.careful):
            return True
        if answer in ("n", "no", "q"):
            return False
        if answer == "a" and more:
            return {"all": True}
        if answer == "b" and can_batch:
            return {"batch": True}
        if answer == "m":
            choice = pick_model(plan, cfg, ask, say)
            if choice and choice != cfg.model:
                return {"model": choice}
            continue
        say("  Type " + (" or ".join(k.split()[0] for k in keys)) + ".")


def pick_model(plan: CostPlan, cfg: Config, ask=input, say=print) -> str | None:
    rows = []
    for i, (model, what) in enumerate(MODELS, 1):
        p = with_model(plan, model, cfg)
        here = " (current)" if model == cfg.model else ""
        rows.append(model)
        say(f"    {i}. {model:<20} {money(p.low)}–{money(p.high)}  {what}{here}")
    answer = ask("    Model number (Enter to keep) › ").strip()
    if answer.isdigit() and 1 <= int(answer) <= len(rows):
        return rows[int(answer) - 1]
    return None
