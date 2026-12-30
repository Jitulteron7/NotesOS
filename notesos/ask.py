"""The cost screen: shown in the terminal before Claude writes the notes (see llm.write_sections).

    10 sections to write · 3 already done
    About $0.90–1.40 with claude-sonnet-5-5 (from your past runs; list prices)
    Enter start · b batch, half price · m model · n cancel

Returns True to go ahead, False to stop, or settings to change ({"model": ...} or {"batch": True}),
after which the plan is worked out again and shown again.
"""

from __future__ import annotations

from .config import Config
from .llm import CostPlan, cost_plan

# Shown in the model menu, best first. Any other model works with --model (company:model if not Claude).
MODELS = [
    ("claude-opus-5-5", "best notes"),
    ("claude-sonnet-5-5", "very good, about half the price"),
    ("claude-haiku-5-5", "cheapest, for quick summaries"),
]


def money(x: float) -> str:
    return f"${x:.2f}" if x < 100 else f"${x:,.0f}"


def describe(plan: CostPlan) -> list[str]:
    reused = plan.sections - plan.todo
    lines = [f"{plan.todo} section{'s' if plan.todo != 1 else ''} to write"
             + (f" · {reused} already done" if reused else "")]
    basis = ("from your past runs" if plan.from_history else "a guess until you've made a few notes" if plan.priced
             else "no price known for this model, so this uses Claude Opus prices")
    bill = "; Vertex AI bills separately" if plan.vertex else ""
    lines.append(f"About {money(plan.low)}–{money(plan.high)} with {plan.model}"
                 + (" as a batch (half price)" if plan.batch else "") + f" ({basis}; list prices{bill})")
    if plan.over_limit:
        lines.append(f"That's over your {money(plan.limit)} limit (cost_warn_usd in the settings).")
    return lines


def cost_screen(plan: CostPlan, cfg: Config, ask=input, say=print, batch_ready=None) -> bool | dict:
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
    keys = ["y start" if plan.over_limit else "Enter start"]
    can_batch = not plan.batch and cfg.is_claude and batch_ready()
    if can_batch:
        keys.append("b batch, half price (usually done within an hour)")
    keys += ["m model", "n cancel"]
    while True:
        answer = ask("  " + " · ".join(keys) + " › ").strip().lower()
        if answer in ("y", "yes") or (answer == "" and not plan.over_limit):
            return True
        if answer in ("n", "no", "q"):
            return False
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
        p = cost_plan(plan.sections, plan.todo, cfg.model_copy(update={"model": model}))
        here = " (current)" if model == cfg.model else ""
        rows.append(model)
        say(f"    {i}. {model:<20} {money(p.low)}–{money(p.high)}  {what}{here}")
    answer = ask("    Model number (Enter to keep) › ").strip()
    if answer.isdigit() and 1 <= int(answer) <= len(rows):
        return rows[int(answer) - 1]
    return None
