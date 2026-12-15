# orthix v0.2.0: Research and Roadmap

Status: **all 7 phases built** (2026-12-15), each committed as `v2 phase N` and pushed, with no runtime dependency added. The phase-by-phase record is in [PROGRESS.md](PROGRESS.md), and the measured results are in [BENCHMARK.md](BENCHMARK.md). Approved with the roadmap: D1 (`warning` by default, plus `carry`) and D2 (`version: 2` only for the new fields).

## 1. What the research says goes wrong between agents

Sources were read on 2026-12-15. Numbers come from the papers themselves. Most of the 2026 work is preprints, so it is cited as evidence, not as settled fact.

| # | Failure | Evidence | Can a deterministic checker see it? |
| --- | --- | --- | --- |
| F1 | **The agent drops context when it re-delegates.** An agent receives constraints, then writes a shorter brief for the next agent and leaves some out. | Cognition, *Don't Build Multi-Agents* (2025, revisited 2026): subagents with only their slice of the task misread it. Anthropic, *How we built our multi-agent research system* (2025): terse lead-agent briefs made subagents misread tasks and repeat each other's work, and each brief needs an objective, an output format, tools, and boundaries. MAST 1.4 *Loss of conversation history*, 2.4 *Information withholding*. | **Yes, if the trace records it. v1 never looks.** |
| F2 | **The message changes in transit** (a flipped negation, a changed number, a dropped item). | MAST 2.5 *Ignored other agent's input*. | **Yes. This is what v1 does.** |
| F3 | **Errors snowball down a chain.** A wrong value enters at one step and every later agent builds on it. | *Hallucination Snowball* (arXiv 2608.14588, ICML 2026 workshop): in a 4-agent pipeline, 23.7% of injected hallucinations reached the final output undetected, and **checking at every handoff cut survival from 58.4% to 16.2%** compared with checking only at the end. | **Partly: we can see where a fact first appears or first changes.** |
| F4 | **Nobody can say which agent caused the failure.** | *Which Agent Causes Task Failures and When?* (ICML 2025, Who&When): the best method found the decisive error step only **8.77%** of the time, and o1 and R1 were not practically usable. | **Yes, for the failures in F1–F3: the first hop where a fact diverges is a deterministic answer.** |
| F5 | **Instructions appear with no source** (a downstream agent invents a rule, or a tool result injects one). | *Prompt Infection* (arXiv 2410.07283): injections spread from agent to agent through trusted channels. Its proposed defence is to tag where each message came from. | **Partly: we can flag any instruction with no ancestor upstream and name the agent that introduced it. Whether it is malicious is out of scope.** |
| F6 | **A task is reported done when it isn't.** | MAST 3.1 *Premature termination*, 3.2–3.3 *verification failures*. | Presence of evidence: yes (v1). Truth of evidence: no. |
| F7 | **Paraphrases defeat text matching** ("3+ sources" vs "three references"). | Known v1 limitation. | Not without a semantic matcher, and that needs labeled data first (L4). |
| F8 | **Nobody records traces.** | v1 roadmap risk table: adoption = High/High. OpenTelemetry GenAI conventions are still at *Development* status (the GenAI spec moved to its own repo in 2026, which has no release yet), so there is no stable standard to read from. | Not a detection problem. It is an integration problem. |

### The gap v1 leaves, shown on our own example

v1 compares `sent` with `received` **inside** one handoff: the wire. It never compares what an agent **received** with what that agent **sent next**: the agent itself. F1 and F3 happen there, and the research says that is where most of the damage is done.

On `examples/trace.json`, which v1 reports in full:

| Agent | Received | Sent next | v1 says |
| --- | --- | --- | --- |
| researcher | 3 instructions (h1) | none of them (h2) | nothing |
| writer | `budget_usd: 50` (h2) | no values (h3) | nothing |
| reviewer | no values (h3) | `budget_usd: 500` (h4): out of nowhere | nothing |

v2 makes orthix check **custody**: the whole chain, not only the hops between agents.

## 2. Positioning

> **orthix finds where a fact was lost or changed in a multi-agent run and names the agent responsible, deterministically, with no model calls.**

- LLM judges reach 8.77% step accuracy on Who&When. orthix doesn't compete on free-text traces. It gives an exact answer for the failure classes it can define, and v2 measures how often those classes occur (Phase 6).
- It complements tracing tools (Langfuse, Datadog, OTel): they show what happened, and orthix says which part was wrong.

## 3. Phases

Each phase lists its "done when". Sizes: S ≈ 0.5 day, M ≈ 1–2 days.

### Phase 1: Trace format v2 (S)
- Optional `parent` on a handoff: the id of the handoff whose `received` this handoff's sender acted on. That makes fan-out to parallel subagents (as in Anthropic's research system) a tree, not a list.
- If `parent` is missing and the previous handoff's `to` equals this one's `from`, it is inferred. Otherwise the handoff is a root.
- `version: 1` traces keep working unchanged. `version: 2` allows `parent`. Cycles, unknown parents, and a parent whose `to` ≠ this `from` are rejected with a path, as in v1.
- **Done when:** every v1 test still passes, and every new validation error has an exact-path test.

### Phase 2: Custody check, inside the agent (M)
- For each edge parent → child, run the **same** matcher and rules on `parent.received` vs `child.sent`. No new matching engine: findings reuse the 10 kinds, tagged `where: "agent"` (new) or `where: "wire"` (v1).
- Severity inside an agent is lower by default (agents may legitimately consume an instruction). See decision D1.
- **Done when:** the example above reports the three gaps in the table; a pass-through agent reports nothing; the golden file is updated and reviewed line by line.

### Phase 3: Lineage and attribution (M)
- Follow each instruction and value from its root through every edge. For each one, report the **first hop** where it was lost or changed, and whether the agent or the wire is to blame.
- **Unsourced facts (F3, F5):** an instruction or value with no ancestor gets `origin: <agent> at <handoff>`. That is where an invented number or an injected instruction entered.
- New CLI view: `orthix blame trace.json` prints one line per fact: `"Do not email the customer"  root h1 -> flipped at h1 (wire, planner->researcher)`.
- **Done when:** a seeded random test plants a single corruption at a known hop in generated chains of 2–8 agents (fan-out included), and `blame` names that exact hop every time.

### Phase 4: Runtime guard (S)
- `orthix.guard(sent, received, fail_on="error")` raises `HandoffRejected(findings)` before the next agent runs. That is the per-handoff verification the Snowball paper measured (58.4% → 16.2%). It is a thin wrapper over `check_handoff`.
- **Done when:** tests cover raise and pass at each `fail_on` level, and the README shows a 10-line example.

### Phase 5: `Recorder` (S)
- `with orthix.Recorder("run.json") as rec: rec.handoff(frm, to, sent=..., received=..., parent=...)` writes a valid v2 trace. Stdlib only. It validates through `parse_trace` before writing, so it can never write a trace orthix would reject.
- One framework adapter comes later, only once you choose the framework (D3).
- **Done when:** a round-trip test passes (record → load → same `Trace`), and an invalid record raises at the call site, not at check time.

### Phase 6: orthix-bench: measure it (M)
- A seeded generator corrupts clean chains in labeled ways: flip, renumber, drop, add, agent drop, unsourced value, and **paraphrase** (which should *not* fire) from a hand-written list of 50+ pairs.
- It reports precision and recall per kind, plus attribution accuracy (correct hop), as a table committed to `BENCHMARK.md`, regenerated by one command.
- This is the labeled set that L4 (semantic matching) has waited for since Phase 3 of v1.
- **Done when:** the numbers are reproducible bit for bit from a seed, and the known misses (the paraphrase list) appear in the table instead of being hidden.

### Phase 7: Docs and release 0.2.0 (S)
- README (custody, blame, guard, recorder), PROJECT_GUIDE §13 onward, LEARNING_NOTES, CHANGELOG. The README check and golden test are re-run, then the wheel goes to a clean venv. Publishing to PyPI happens only when you ask.

**Total:** about 7–9 working days, plus your review between phases.

## 4. Not in v0.2.0, and why

| Idea | Why it waits |
| --- | --- |
| LLM judge (`orthix[llm]`, Claude) | It breaks the determinism and privacy guarantees. Worth adding **only as an opt-in comparison against the Phase 6 bench**, which makes it a measurement, not a dependency. Proposed as v0.3 Phase 1. |
| Embedding matcher (L4) | **Phase 6 measured the need** (see [BENCHMARK.md](BENCHMARK.md)): at the default threshold, 38% of harmless rewordings raise a false alarm, and 9 of 13 similar-looking substitutions ("sales team" -> "legal team") pass silently. No threshold fixes both. That makes the corpus the acceptance test for L4, the first candidate for v0.3. |
| OTel / A2A import | The GenAI conventions are still at Development status and A2A carries free text. Pick this up once the conventions are stable or a user asks. |
| Dashboard, HTTP service (L5–L6) | No team users yet. |

## 5. Decisions for you

- **D1: Is an instruction dropped inside an agent an error or a warning?** Proposal: `warning` by default, plus an optional `"carry": true` on instructions or values that must reach the end of the chain (for example "Do not email the customer"), which makes dropping them an `error`. Without it, agents that legitimately use up an instruction become noise.
- **D2: Trace version.** Proposal: `version: 2` only for traces that use `parent` or `carry`, and v1 files keep validating unchanged.
- **D3: First framework adapter (later):** Claude Agent SDK, OpenAI Agents SDK, or LangGraph. Pick the one you or your evaluators actually use.

## Sources

- Cemri et al., *Why Do Multi-Agent LLM Systems Fail?* (MAST), NeurIPS 2025: https://arxiv.org/abs/2503.13657
- Anthropic, *How we built our multi-agent research system*: https://www.anthropic.com/engineering/multi-agent-research-system
- Cognition, *Don't Build Multi-Agents*: https://cognition.ai/blog/dont-build-multi-agents and follow-up https://cognition.ai/blog/multi-agents-working
- Zhang et al., *Which Agent Causes Task Failures and When?* (Who&When), ICML 2025: https://arxiv.org/abs/2505.00212
- *The Hallucination Snowball*: https://arxiv.org/abs/2608.14588
- Lee and Tiwari, *Prompt Infection*: https://arxiv.org/abs/2410.07283
- OpenTelemetry GenAI agent spans: https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans/
- A2A specification: https://google-a2a.github.io/A2A/specification
