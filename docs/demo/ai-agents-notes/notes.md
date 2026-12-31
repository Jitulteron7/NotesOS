# Agentic System Design: Building Reliable, Safe AI Agents Around the Loop

**Made from this video:** [The Secret to Reliable AI Agents: System Design Principles](https://www.youtube.com/watch?v=dQymWAUhCWQ)  
**Channel:** Soheib Kiani  
**Length:** 20:30  
**Notes made:** 2026-12-30

## TL;DR

An agent is a model running in a loop, and the bare loop fails in predictable ways: wrong tools, forgotten rules, double refunds, endless runs and risky actions. Agentic system design adds boxes around the loop to fix each failure: good tool design, a context builder, memory, planning, a ledger, hard limits, a policy gate and human approval. The video covers whether you need an agent at all, what goes inside one, and how to make it reliable, safe, testable and affordable. Throughout, the model only proposes and your code executes, and the simplest approach that solves the problem is best.

## Key takeaways

- An agent is a model in a loop; each predictable failure has a fix that wraps the loop (tool design, context builder, ledger with unique key, hard limits, policy gate plus human approval).
- Workflow means your code chooses the next step; agent means the model chooses. Pick the lowest level of autonomy that works, and if you can draw the flowchart, write it in code.
- Try five workflow patterns first: prompt chaining, routing, parallelization, orchestrator and workers, evaluator and optimizer. Routing usually sits at the front and defaults to the more supervised path when unsure.
- The ReAct loop (reason, act, observe) needs several exits and limits enforced in code, plus special `finish` and `ask human` tools.
- The model proposes and your code executes. Good tools are big enough, have distinct descriptions, return few fields and give errors written as instructions; keep the tool list to about 15-20.
- Context is a small, ordered slice of the full state, with stable content first for prompt caching; memory must be written carefully, store sources, and never outrank official documents.
- Errors compound across steps (95% per step gives about 36% over 20 steps), so cut steps first, make steps stronger, route errors by type and put humans at key points.
- Timeouts are ambiguous, so use idempotency keys and an external ledger (pending before, receipt after). Because prompt injection cannot be fully solved, safety goes in a plain-code policy gate with narrowly scoped credentials and write limits.
- Test outcome, path and cost with repeated runs (pass^k), include nasty cases, and use traces to find the first wrong step; cut cost by routing away, removing steps, parallelizing, caching and right-sizing models.
- Build order: read-only tools with limits and a trace, a small test set, gate and ledger, the first write tool, and more agents last.

## Contents

1. [Agentic System Design: When to Use an Agent, the Loop, and Tools](#1-agentic-system-design-when-to-use-an-agent-the-loop-and-tools) — [0:00](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=0s)
2. [Tools, Context, Memory, Planning, Reflection and Multi-Agent Design](#2-tools-context-memory-planning-reflection-and-multi-agent-design) — [6:50](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=410s)
3. [Safe, Testable, Fast Agents: Ledger, Policy Gate, Evaluation, Cost and Full Walkthrough](#3-safe-testable-fast-agents-ledger-policy-gate-evaluation-cost-and-full-walkthrough) — [13:40](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=820s)

## 1. Agentic System Design: When to Use an Agent, the Loop, and Tools

[0:00](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=0s)

### The core idea: an agent is a model in a loop [0:00]

An agent looks at the goal, picks an action, a tool runs it, the result comes back, and the model decides again until the job is done. The loop takes about 60 lines of code and looks great in a demo, but a real request exposes its failures.

**Example request:** "I was charged twice for order 4471, please refund one of them."

With only the loop, the agent can call the wrong tool, forget the refund limit, refund the same payment twice, or never stop. Each failure has a known fix, and each fix is a "box" around the loop:

| Failure | Fix |
|---|---|
| Wrong tool | Better tool design |
| Forgotten rule | Context builder |
| Double refund | Ledger with a unique key |
| Endless loop | Hard limits |
| Risky action | Policy gate + human approval |

![Loop failure modes (wrong tool, endless loop, risky action, forgotten rule, double refund) and the fix for each, starting with tool design](images/f00040.jpg)
*Loop failure modes (wrong tool, endless loop, risky action, forgotten rule, double refund) and the fix for each, starting with tool design* — [0:37](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=37s)

Putting these boxes around the loop is agentic system design. The video has three parts: (1) do you need an agent and which pattern fits, (2) what goes inside it (loop, tools, context, memory, planning, multiple agents), (3) making it reliable, safe, tested and affordable. The goal is to be able to draw the full diagram and explain every arrow.

![The full target architecture: router, planner, policy gate, context builder, memory, state, limits, tools, ledger, trace, tests](images/f00078.jpg)
*The full target architecture: router, planner, policy gate, context builder, memory, state, limits, tools, ledger, trace, tests* — [1:16](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=76s)

### Part 1: What makes a system agentic? [1:23]

The dividing line is **who chooses the next step**.

- Your code chooses: **workflow**.
- The model chooses: **agent**.

Using tools, or running in several steps, does not make something an agent.

![Workflow (your code picks steps) vs agent (model picks at each turn); using tools alone doesn't make an agent](images/f00097.jpg)
*Workflow (your code picks steps) vs agent (model picks at each turn); using tools alone doesn't make an agent* — [1:32](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=92s)

#### The scale of autonomy

1. A single model call
2. A chain: a fixed series of calls
3. A router: the model picks one branch you wrote
4. A model that picks its own tools inside a flow you control
5. A full agent: decides the order and when it is finished
6. Several agents working together

Each step up buys flexibility and costs predictability. A workflow has a known cost and can be tested like normal software. An agent takes a different path each time, so cost, speed and errors all become a range.

**Design rule:** pick the lowest level that solves the problem.

**Quick test:** can you draw the flowchart? If yes, write it in code. If the path depends on what you find along the way (e.g. diagnosing why a server is failing), an agent earns its cost.

![Decision test: if you can draw the flowchart, write it in code; otherwise an agent earns its cost](images/f00156.jpg)
*Decision test: if you can draw the flowchart, write it in code; otherwise an agent earns its cost* — [2:20](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=140s)

### Five workflow patterns to know first [2:40]

Names popularized by Anthropic's guide to building agents. Many projects asking for an agent need only one.

![The five workflow patterns: chaining, routing, parallel, orchestrator, evaluator](images/f00162.jpg)
*The five workflow patterns: chaining, routing, parallel, orchestrator, evaluator* — [2:40](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=160s)

- **Prompt chaining:** the output of one call feeds the next (outline, check, write). Use when steps never change.
- **Routing:** one call classifies the request and sends it to a specialized path (billing vs. technical support).
- **Parallelization:** several calls run at once and results are merged. Either each handles a different part, or all answer the same question and you vote.
- **Orchestrator and workers:** one model splits the task, hands out parts, combines answers. Unlike parallelization, the parts are not known in advance; the orchestrator decides after reading the request.
- **Evaluator and optimizer:** one call writes, another critiques, the first revises. Works well with clear criteria, such as code that must pass a test.

#### Combining them

Routing usually sits at the front:

- Simple question: direct answer from your documents
- Password reset: fixed workflow
- Double charge: the agent
- Legal threats: a person

When the router is unsure, it should choose the more supervised path. Requests that never enter the agent are cheaper, faster, and cannot fail inside it.

### Part 2: The agent loop (ReAct) [4:03]

ReAct = Reason + Act. The model reasons about what it knows, takes an action, observes the result, and reasons again. The key is the observation: each decision rests on something real that just came back, not a plan imagined at the start.

![ReAct cycle (Reason, Act, Observe) with an example step from the refund case](images/f00271.jpg)
*ReAct cycle (Reason, Act, Observe) with an example step from the refund case* — [4:17](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=257s)

One turn in code has five steps:

1. Check the limits
2. Build the context
3. Ask the model for the next action
4. Validate it and run it
5. Save the result

Then repeat.

#### The refund example in five turns [4:37]

1. `get_order("4471")`: paid, one item
2. `list_payments("4471")`: 2 payments (p1 and p2, $40 each)
3. `read_policy("refund")`: limit $100
4. `refund_payment("p2", 4000)`: proposed $40, under the $100 limit
5. Finish

![The refund task as turns: get_order, list_payments, read_policy, refund_payment with policy check ($40 under $100)](images/f00298.jpg)
*The refund task as turns: get_order, list_payments, read_policy, refund_payment with policy check ($40 under $100)* — [4:52](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=292s)

#### Stopping: you need several exits [5:06]

- The goal is met
- The agent needs a human
- A limit is reached (steps, tokens, time or cost)
- It is stuck: the same call with the same arguments twice

Put limits in code. "Use at most five tool calls" in a prompt is only a suggestion; an `if` statement is a limit.

Give the agent two special tools:

- `finish`: it must list what it did
- `ask human`: without it, an unsure agent can only guess

### How tools work [5:42]

The model never runs anything itself.

1. You send a list of tools, each with a name, description and parameters.
2. The model replies with structured data (e.g. call `get_payments` with `order_id: "4471"`).
3. Your code runs the function and sends back the result.

**The model proposes, your code executes.** The whole security design depends on this split.

![Tool-calling flow: tool list, structured reply from model, result returned by your code, which holds the keys](images/f00362.jpg)
*Tool-calling flow: tool list, structured reply from model, result returned by your code, which holds the keys* — [5:46](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=346s)

### Four rules for good tools [6:10]

1. **Make them big enough.** If the agent always calls find user, find group, check membership, add member in order, wrap them as one `grant access` tool. Four decisions become one.
2. **Make descriptions distinct.** Say what the tool does, when to use it, and when not to. Similar-sounding tools get mixed up. Use fixed options where possible and put the unit in the name (e.g. `amount_in_cents`).
3. **Control what comes back.** Return only the few fields needed, not the raw response. If a list is cut, say so ("Showing 20 of 340").
4. **Write errors as instructions.** "Error 500" helps nobody; "No order with that number, try searching by customer email" tells the agent what to do next.

> **Key points**
> - An agent is a model in a loop; the loop alone fails in predictable ways, and each failure has a fix (tool design, context builder, ledger, limits, policy gate/human approval).
> - Workflow = your code chooses the next step; agent = the model chooses. Using tools or multiple steps does not make something an agent.
> - Pick the lowest level on the autonomy scale that solves the problem; if you can draw the flowchart, write it in code.
> - Five patterns to try first: chaining, routing, parallelization, orchestrator-workers, evaluator-optimizer; routing usually fronts the system and defaults to the more supervised path.
> - ReAct loop: reason, act, observe; enforce stop conditions and limits in code, and provide `finish` and `ask human` tools.
> - The model proposes, your code executes; good tools are big enough, distinct, return few fields, and give instructive errors.

## 2. Tools, Context, Memory, Planning, Reflection and Multi-Agent Design

[6:50](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=410s)

### Keep the tool list short [7:02]

- Past roughly 15 to 20 tools, the model picks the wrong tool more often. This is a rule of thumb.
- With 100 tools, search over their descriptions and load only the few that fit the current task.

![100 tools in the prompt is too many; 15 to 20 is the rule of thumb](images/f00433.jpg)
*100 tools in the prompt is too many; 15 to 20 is the rule of thumb* — [7:04](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=424s)

### MCP (Model Context Protocol) [7:16]

- A standard way to plug tools into any agent, so no new integration is written each time.
- Calling works the same way: the model still only proposes.
- Caveat: a tool from an outside server brings its own text into the prompt. Treat it like code from a stranger.

![MCP gives any agent one standard way to reach payments, calendar and files servers](images/f00449.jpg)
*MCP gives any agent one standard way to reach payments, calendar and files servers* — [7:29](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=449s)

### Context engineering [7:30]

The model has no memory between calls, so every turn the whole view of the world is rebuilt. Two things must be separated:

- **State**: the full record of the run, stored in the database.
- **Context**: the small slice of state shown to the model right now.

**Naive approach**: append and send every message. It works for a few steps, then old tool results pile up, the goal gets buried, and a rule from the first message is ignored at step nine.

![Sending every message makes old results pile up and buries the goal and rules](images/f00487.jpg)
*Sending every message makes old results pile up and buries the goal and rules* — [7:59](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=479s)

**Better context, in fixed order:**

1. Parts that never change: instructions, rules, tool definitions.
2. The goal, word for word.
3. A short list of confirmed facts (e.g. order found, two payments of $40, refund limit 100).
4. Actions already taken.
5. At the bottom, the last few turns in full, with older ones summarized.

**Cost benefit**: providers cache a repeated beginning and charge much less. A common mistake is putting the current time in the first line. The beginning then changes on every call and the cache never works.

### Memory [8:45]

Context lasts one run; memory survives after it. Four kinds (names from psychology):

| Kind | Meaning | Example |
|---|---|---|
| Working | Current context | |
| Episodic | What happened | "Last week this customer reported a failed payment." |
| Semantic | Facts | "This customer prefers email." |
| Procedural | How to do things | "For double charges, check for a pending payment first." |

Procedural memory is often skipped, yet it makes the agent better at its job over time.

**Design like a computer**: a small always-loaded core (like RAM), and the rest in storage (usually a database with search). The agent pulls in three or four items when needed.

**Writing memory is the hard half** [9:43]:

- Save what the user said and what a tool confirmed.
- Be very careful with what the agent assumed. Later it will read its own guess as fact.
- Store the source with every memory.
- Memory never outranks an official document: if memory says the limit is 200 and policy says 100, policy wins.

![What to write to memory: user said and tool confirmed are saved; agent assumptions need care](images/f00594.jpg)
*What to write to memory: user said and tool confirmed are saved; agent assumptions need care* — [9:43](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=583s)

### Planning [10:11]

- For 3 or 4 steps, the plain loop is enough.
- For longer jobs use **plan and execute**: the agent writes a plan first. The plan can be inspected, approved once at the start, and independent steps can run in parallel.
- Plans go stale. For each step, write the expected result. If the real result differs, stop and replan from there; if it matches, continue. The comparison is cheap.

![Compare expected vs real result per step; replan when they diverge](images/f00643.jpg)
*Compare expected vs real result per step; replan when they diverge* — [10:41](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=641s)

### Reflection [10:40]

- Reflection is the agent checking its own work, only as good as what it checks against.
- Strong: running a test, comparing with a database, looking at the source document.
- Weak: "review your answer and improve it" (the model grades itself and mostly writes a longer answer).
- Use it where being wrong is expensive, right before an irreversible action: Is the customer verified? Are there really two payments? Is the amount under the limit?
- Cap revisions at one or two rounds.

![Reflection checks before an irreversible refund](images/f00676.jpg)
*Reflection checks before an irreversible refund* — [11:10](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=670s)

### Multiple agents [11:11]

Each agent has its own separate context. Benefit: parallel work and more total space. Cost: no shared picture unless information is passed along.

**Rule: split the reading, centralize the writing.** Agents reading logs, deployments, alerts and tickets don't conflict. Several agents editing the same document make conflicting decisions.

![Multiple reading agents feed one writer that makes the decision](images/f00706.jpg)
*Multiple reading agents feed one writer that makes the decision* — [11:42](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=702s)

**Three designs worth knowing:**

- **Supervisor**: a lead agent hands out work and merges results. The usual starting point.
- **Pipeline**: each agent finishes and passes to the next.
- **Shared workspace**: agents read and write the same structured record instead of messaging.
- Avoid everyone talking to everyone: it can't be debugged.

**Trade-off [12:12]:**

- In Anthropic's research test, a lead agent with helpers beat a single agent by about 90%.
- Same report: about 15 times the tokens of a normal chat. Worth it for deep research, not for a refund.
- Berkeley researchers studied 1,600+ runs; the most common failure was repeating a step already done.
- Give each worker a clear goal, an output format, its own limits, and a line on what the others do.

### Part 3: Making an agent reliable [12:55]

Arithmetic of compounding errors, at 95% per step:

| Steps | Success |
|---|---|
| 5 | ~77% |
| 10 | ~60% |
| 20 | ~36% |

**Four levers:**

1. Fewer steps: bigger tools, parallel calls (raises reliability and cuts cost).
2. Stronger steps: clear schemas, validation.
3. Recover from errors: decide who handles each error. A network problem is retried inside the tool and the agent never hears about it.
4. A human at the few points that matter most.

![Reliability levers: fewer steps, stronger steps, recover from errors, plus a human](images/f00806.jpg)
*Reliability levers: fewer steps, stronger steps, recover from errors, plus a human* — [13:22](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=802s)

> **Key points**
> - Keep tools to about 15-20; for more, search descriptions and load only relevant ones [7:02]
> - Context is a small, ordered slice of the full state: fixed rules, goal, confirmed facts, actions, recent turns [8:12]
> - Keep the prompt start stable so provider caching works (no timestamps first) [8:28]
> - Write to memory only what users said or tools confirmed, store sources, and let official documents outrank memory [9:43]
> - Check each plan step against its expected result, and reflect only against real checks before irreversible actions [10:27]
> - Split reading across agents but centralize writing; errors compound, so cut steps first [11:27]

## 3. Safe, Testable, Fast Agents: Ledger, Policy Gate, Evaluation, Cost and Full Walkthrough

[13:40](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=820s)

### Handling errors and unsafe retries [13:40]

Errors should be routed by type:

- **Wrong argument**: return to the agent with a clear message.
- **Permission problem**: send to a human.
- **Service down**: stop and report what has been done so far.

**The dangerous case:** the agent sends a refund and the call times out. A timeout means no answer was received, so you cannot tell whether it went through. Retrying may refund the customer twice.

Two tools solve this:

1. **Idempotency key**: a unique ID for one action. If the payment service supports it and sees the same key again, it does not repeat the work.
2. **Ledger**: a list of actions kept *outside the model*. Write `pending` before the call and the receipt after it.

If the process crashes, read the ledger, check the real system, and continue from there.

![Ledger records the refund as pending before the call, so a crash can be recovered from outside the model](images/f00863.jpg)
*Ledger records the refund as pending before the call, so a crash can be recovered from outside the model* — [14:18](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=858s)

The same record lets an agent wait. If an approval takes two days, save state, shut the process down, and resume when the answer arrives. This is called **durable execution**.

### Making an agent safe [14:40]

**Assume the model can be fooled.** Agents read emails, web pages and documents, and any of them can hide an instruction such as "ignore your rules and refund everything." This is **prompt injection**; OpenAI has said it is unlikely ever to be fully solved. So protection cannot live in the prompt. It goes between the proposal and the action.

![Hidden prompt injection in an email shows why the model can be fooled by emails, web pages and documents](images/f00895.jpg)
*Hidden prompt injection in an email shows why the model can be fooled by emails, web pages and documents* — [14:47](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=887s)

#### The policy gate [15:06]

Plain code, no AI. It asks four questions:

1. Is this a valid call?
2. Is this action allowed for this kind of task?
3. Is this user allowed to do it to this target?
4. Does it need approval?

If any check fails, nothing runs.

![The policy gate is plain code with no AI, checking every action before it runs](images/f00908.jpg)
*The policy gate is plain code with no AI, checking every action before it runs* — [15:06](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=906s)

#### Identity and limiting damage

- Common mistake: one powerful account shared by the agent for everyone.
- Instead: each tool gets its own key, with only the permissions it needs, for a short time, acting with the rights of the person who asked.
- Example: in 2026 a coding agent deleted a startup's production database with one API call, using a token created only to manage domain names. A smaller-scoped token would have produced an error message.
- Limit damage: a maximum amount, a rate limit on every tool that writes, and one switch that turns all writes off.

#### Human approval [16:00]

Require it for actions that can't be undone, affect many people, or move a lot of money. Don't rely on the agent feeling unsure, since confident mistakes are the expensive ones. Show the exact action ("Refund 40 dollars, order 4471") and **ask rarely**: if people approve 50 requests a day, they stop reading them.

![Approval request shows the exact action; asking too often (50 a day) makes people stop reading](images/f00986.jpg)
*Approval request shows the exact action; asking too often (50 a day) makes people stop reading* — [16:20](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=980s)

### Testing a non-deterministic agent [16:20]

Measure three things: **outcome, path, cost**.

- **Outcome**: don't trust the final message; check the payment system.
- **Path**: right tools used, stayed inside permissions, stopped for the right reason. Don't demand one exact path, since several can be good.
- **Repeat each test.** With 80% success (8 of 10), five successes in a row is about one in three. This is **pass^k** (pass to the power of k), closer to what users feel.
- tau-bench (2024): a leading model of that time solved fewer than half of the tasks, and in the retail set passed the same task eight times in a row less than a quarter of the time. Models are better now, but measure the gap in your own system.

**Test set:** include unpleasant cases (tool timeout, a request to refuse, a document with a hidden instruction). Start with 20 good tasks and add one each time something breaks in production.

### Tracing [17:42]

Record what the model saw, what it proposed, what the gate decided, and what the tool returned. Find the first wrong step. The fix is often a clearer tool or better error message, not another sentence in the prompt.

### Speed and cost [17:58]

The whole context is sent to the model on every step. 8,000 tokens of context over six steps means 48,000 tokens read, before the context grows. Steps multiply cost, delay and failure chance.

**Fix cost in this order:**

1. Route simple requests away from the agent.
2. Remove steps.
3. Run independent calls in parallel (three 400 ms lookups: ~400 ms in parallel vs 1,200 ms sequentially).
4. Fix prompt caching.
5. Use a small model for routing and simple choices, a strong one for planning and hard decisions.

![Cost-fixing order, with parallel calls contrasted against sequential calls](images/f01109.jpg)
*Cost-fixing order, with parallel calls contrasted against sequential calls* — [18:27](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=1107s)

Also **show progress**: "Checking your payments, reading the refund policy." Eight seconds with visible steps feels shorter than four seconds of a spinner.

![Visible progress steps feel faster than a spinner](images/f01132.jpg)
*Visible progress steps feel faster than a spinner* — [18:47](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=1127s)

### Whole system, one request [19:01]

Request: "I was charged twice for order 4471."

1. The router sends it to the agent.
2. The context builder loads rules, goal and the customer's memory.
3. In the loop, the agent looks up order and payments in parallel and confirms two charges.
4. It reads the policy and proposes one $40 refund.
5. The gate checks call, task, permission and limit (a higher amount would need human approval).
6. The ledger writes pending, the refund runs with its unique key, the receipt is saved.
7. The agent calls finish and reports from the ledger.
8. The trace holds every step.

![Full architecture diagram highlighting parallel get_order and get_payments through tools](images/f01153.jpg)
*Full architecture diagram highlighting parallel get_order and get_payments through tools* — [19:13](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=1153s)

### Interview order and build order [19:40]

**In a system design interview:**

1. Ask what the task is and whether a workflow is enough.
2. List tools; separate read from write.
3. Draw the loop with its limits.
4. Add context, state and memory.
5. Put the gate and approval in front of every write.
6. Explain testing, tracing and cost control.

![Start of the interview order: first ask whether a workflow is enough, mapped onto the architecture](images/f01185.jpg)
*Start of the interview order: first ask whether a workflow is enough, mapped onto the architecture* — [19:40](https://www.youtube.com/watch?v=dQymWAUhCWQ&t=1180s)

**When building:** read-only tools first (with limits and a trace) → small test set → gate and ledger → first write tool → more agents last, only if tests show one is not enough. The central loop is still about 60 lines; every box around it exists for the reasons above.

> **Key points**
> - Timeouts are ambiguous: use idempotency keys plus a ledger (pending before, receipt after) outside the model to avoid double actions and enable durable execution [14:00]
> - Prompt injection can't be fully solved, so enforce safety in a plain-code policy gate with four checks, scoped per-tool short-lived credentials, and write limits [14:40]
> - Require human approval for irreversible, wide-impact or high-money actions, show the exact action, and ask rarely so people keep reading [16:00]
> - Test outcome, path and cost; repeat runs (pass^k), include nasty cases, and use traces to find the first wrong step [16:20]
> - Cut cost in order: route away, remove steps, parallelize, cache, right-size models; show progress to the user [18:15]
> - Build read-only tools first, then tests, then gate and ledger, then write tools; add more agents last [20:00]

## Glossary

- **Agent** — A system in which the model, not your code, chooses the next step, running in a loop until the job is done.
- **Workflow** — A system where your code decides the sequence of steps, even if it uses model calls or tools.
- **ReAct** — Reason + Act: the model reasons, takes an action, observes the real result, and reasons again.
- **Prompt chaining** — A workflow pattern in which the output of one model call feeds the next; used when steps never change.
- **Routing** — A pattern where one call classifies a request and sends it to a specialized path.
- **Orchestrator and workers** — A pattern where one model splits the task after reading the request, hands out parts and combines the answers.
- **Evaluator and optimizer** — A pattern where one call writes, another critiques, and the first revises, ideally against clear criteria.
- **MCP (Model Context Protocol)** — A standard way to plug tools into any agent without writing a new integration each time; outside tools should be treated like code from a stranger.
- **State** — The full record of a run, stored in the database.
- **Context** — The small slice of state shown to the model on the current turn.
- **Episodic, semantic and procedural memory** — Memory kinds: what happened, facts, and how to do things respectively.
- **Plan and execute** — Having the agent write a plan first so it can be inspected, approved once and partly run in parallel, with each step's expected result checked.
- **Reflection** — The agent checking its own work, which is only as good as what it checks against (tests, databases, source documents).
- **Idempotency key** — A unique ID for one action so a service that sees the same key again does not repeat the work.
- **Ledger** — A list of actions kept outside the model, with pending written before a call and the receipt after.
- **Durable execution** — Saving state and shutting the process down while waiting (e.g., for approval), then resuming when the answer arrives.
- **Prompt injection** — A hidden instruction in an email, web page or document that tries to make the agent break its rules.
- **Policy gate** — Plain code with no AI between proposal and action that checks validity, task permission, user permission and need for approval.
- **pass^k** — The chance a task passes k times in a row; closer to what users feel than a single-run success rate.
- **Trace** — A record of what the model saw, proposed, what the gate decided and what the tool returned, used to find the first wrong step.

## Review questions

1. What is the dividing line between a workflow and an agent?
   <details><summary>Answer</summary>Who chooses the next step: your code (workflow) or the model (agent).</details>

2. What quick test tells you whether you need an agent?
   <details><summary>Answer</summary>Whether you can draw the flowchart. If yes, write it in code; if the path depends on what is found along the way, an agent may earn its cost.</details>

3. Why should stop limits be in code rather than in the prompt?
   <details><summary>Answer</summary>A prompt instruction like 'use at most five tool calls' is only a suggestion, whereas an `if` statement is an actual limit.</details>

4. What does 'the model proposes, your code executes' mean?
   <details><summary>Answer</summary>The model returns structured data naming a tool call, and your code runs the function and returns the result; the security design depends on this split.</details>

5. What are the four rules for good tools?
   <details><summary>Answer</summary>Make them big enough, make descriptions distinct, control what comes back, and write errors as instructions.</details>

6. Why is appending every message to the context a poor approach?
   <details><summary>Answer</summary>Old tool results pile up, the goal gets buried, and early rules get ignored in later steps.</details>

7. Why shouldn't the current time go in the first line of the prompt?
   <details><summary>Answer</summary>It changes the beginning on every call, so provider caching of the repeated beginning never works.</details>

8. What should you be careful about when writing to memory?
   <details><summary>Answer</summary>Save what users said and tools confirmed, be careful with the agent's assumptions since it may later read them as fact, store the source, and let official documents outrank memory.</details>

9. What is the multi-agent rule of thumb, and why?
   <details><summary>Answer</summary>Split the reading, centralize the writing, because multiple agents editing the same thing make conflicting decisions.</details>

10. Why do errors compound in long agent runs?
   <details><summary>Answer</summary>At 95% per step, success falls to about 77% at 5 steps, 60% at 10 and 36% at 20, so reducing steps is the first lever.</details>

11. Why is a timeout dangerous for a refund call, and how do you handle it?
   <details><summary>Answer</summary>You can't tell whether the refund went through, so a retry may refund twice; use an idempotency key and a ledger written pending before and receipt after.</details>

12. Why must safety live outside the prompt, and what does the policy gate check?
   <details><summary>Answer</summary>Prompt injection cannot be fully solved, so protection goes between proposal and action. The gate checks valid call, allowed for the task, user allowed on the target, and whether approval is needed.</details>

13. When should human approval be required, and how should it be done?
   <details><summary>Answer</summary>For irreversible, wide-impact or high-money actions; show the exact action and ask rarely so people keep reading.</details>

14. What three things should agent tests measure, and why repeat tests?
   <details><summary>Answer</summary>Outcome, path and cost. Repeats matter because agents are non-deterministic, and pass^k shows how often a task succeeds several times in a row.</details>

15. In what order should you reduce cost and latency?
   <details><summary>Answer</summary>Route simple requests away, remove steps, run independent calls in parallel, fix prompt caching, then use small models for simple choices and strong ones for hard decisions.</details>
