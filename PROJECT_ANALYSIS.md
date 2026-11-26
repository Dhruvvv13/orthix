# orthix: Project Analysis

Status: **final blueprint, awaiting approval.** No implementation yet.
Related: [TECH_STACK](TECH_STACK.md) · [ARCHITECTURE](ARCHITECTURE.md) · [DATABASE_SCHEMA](DATABASE_SCHEMA.md) · [API_DESIGN](API_DESIGN.md) · [DEVELOPMENT_ROADMAP](DEVELOPMENT_ROADMAP.md)

## Decisions this blueprint is built on

| Question | Decision |
| --- | --- |
| Scope | Lean v1 (Python library + CLI, stdlib only). Service, database, LLM, and dashboard come later, each added only when a stated trigger is met. |
| Input | Structured JSON required. No free-text extraction in v1. |
| Mode | Post-hoc audit of recorded traces, plus a CI gate through exit codes. orthix never runs in the live agent path. |
| Users | The author and open-source developers. Installed with `pip`, run locally. No auth, no hosting. |

These replace the larger plan in `BLUEPRINT.md`. That plan stays useful as the long-term vision; see "Later" in the roadmap.

---

## 1. What orthix does and the problem it solves

Multi-agent systems pass work along a chain: a planner hands a task to a researcher, the researcher hands findings to a writer, and so on. Each handoff is a lossy copy. Three kinds of error are common:

- **Dropped or flipped instructions.** "Do not email the customer" arrives as "Email the customer", or doesn't arrive at all.
- **Changed numbers.** A budget of 500 becomes 50. A limit of "at least 3 sources" becomes "2 sources".
- **Unsupported claims.** A task is reported `done` with no evidence that it was done.

These errors cause no crash. They show up later as a wrong final result, far from where they happened, and are hard to trace back.

orthix reads a recorded trace of the handoffs in one run. For each handoff it compares what was **sent** with what was **received**, and reports every difference as a finding with a kind, a severity, and an explanation. With a non-zero exit code on errors, it works as a regression test in CI.

**Outcome:** a developer can point at the exact handoff where information was lost, and can stop that regression from coming back.

## 2. Features

### Core (v1)

| # | Feature | Notes |
| --- | --- | --- |
| F1 | Load and validate a trace file (JSON) | Error messages name the path: `handoffs[2].sent.tasks[0].status: must be one of ...` |
| F2 | Instruction matching | Pairs each sent instruction with its closest received instruction. Uses a skeleton that ignores negation words and numbers, so the pair can still be matched when those change. |
| F3 | Lost instruction check | A sent instruction with no match. |
| F4 | Polarity flip check | A matched pair where one side is negated and the other is not. |
| F5 | Number change check | A matched pair whose numbers differ ("500" vs "50"). |
| F6 | Added instruction check | A received instruction with no source in what was sent. |
| F7 | Named value checks | `values` entries that are missing, changed, or added. |
| F8 | Task checks | Tasks that are missing, have changed status, or are marked `done` with no evidence. |
| F9 | Findings with severity | `error`, `warning`, `info`. Each has a kind, a message, and structured detail. |
| F10 | Text report | Grouped by handoff, readable in a terminal. |
| F11 | JSON report | Stable, versioned format for other tools. |
| F12 | Exit codes | `0` clean, `1` findings at or above `--fail-on`, `2` bad input or usage. |
| F13 | Options | `--threshold` (match similarity), `--fail-on`, `--ignore KIND`. |
| F14 | Python library | `load_trace`, `check_trace`, `check_handoff`, for use inside pytest suites. |

### Optional (later, each behind a trigger; see roadmap)

- Config in `pyproject.toml` (`[tool.orthix]`) instead of repeating flags.
- Published JSON Schema for the trace format, so other languages can validate.
- Recording helpers: a small `Recorder` to build a trace from inside agent code.
- Framework adapters (LangGraph, CrewAI, OpenAI Agents SDK).
- History in SQLite: compare runs over time and see which agent pairs lose the most.
- Semantic matching (embeddings) for paraphrased instructions.
- Free-text extraction with an LLM.
- HTTP service for teams; read-only dashboard.
- GitHub Action wrapper.

### Not planned

- Running, routing, or orchestrating agents. orthix is a checker.
- Blocking agents at runtime (live gate).
- Judging whether evidence is *correct*. orthix checks that evidence is present.

## 3. User workflow

### A. First use, local

1. `pip install orthix`
2. The developer records a run as `trace.json`. In v1 they write the JSON from their agent code; the format is in [DATABASE_SCHEMA](DATABASE_SCHEMA.md).
3. `orthix trace.json`
4. They read the report:
   ```
   orthix: run demo-1 | 2 handoffs | 3 findings (2 error, 1 warning)

   h1  planner -> researcher
     error    polarity_flip     "Do not email the customer" -> "Email the customer"
     error    changed_value     budget_usd: 500 -> 50

   h2  researcher -> writer
     warning  unsupported_done  task t2 "Collect sources" is done with no evidence
   ```
5. They fix the prompt or code that builds the handoff, re-record, and rerun until the report is clean.

### B. Regression test in CI

1. They commit a known-good trace (or a test that produces one) to the repo.
2. CI runs `orthix traces/*.json --fail-on error`.
3. A change that drops an instruction makes the command exit `1`, and the build fails.

### C. Inside a test suite

```python
from orthix import load_trace, check_trace

def test_handoffs_are_faithful():
    findings = check_trace(load_trace("traces/happy_path.json"))
    assert [f for f in findings if f.severity == "error"] == []
```

### D. Machine-readable output

`orthix trace.json --json > report.json`, then any tool reads the stable report format.

## 4. Scope boundaries and assumptions

1. Agents, or the developer's harness, produce structured JSON. orthix does not parse prose.
2. One trace file is one run. Handoffs are listed in order.
3. Each handoff is checked on its own. Checking across the whole chain (for example, an instruction from h1 lost by h3) is deferred.
4. Python 3.11+ is available on the developer's machine and in CI.
5. Traces fit in memory (up to tens of MB). Streaming is not needed.
6. English is assumed for the negation word list.

## 5. Success criteria for v1

- Every finding kind has passing positive and negative tests.
- The example trace in `examples/` reproduces the documented report exactly (golden test).
- `pip install .` in a clean venv gives a working `orthix` command with zero runtime dependencies.
- A trace of 100 handoffs with up to 20 instructions per side checks in under 2 seconds, even in the worst case (see ARCHITECTURE §7).
- Every README snippet runs as written.
