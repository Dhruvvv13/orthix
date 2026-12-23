# orthix: API Design

v1 exposes two interfaces: a **Python API** and a **CLI**. Both are public contracts and follow semantic versioning (0.x: breaking changes are allowed in minor releases, and are listed in the changelog). An HTTP API is sketched in §5 for later.

## 1. Python API

Everything public is importable from `orthix`. Anything else is private.

```python
from orthix import (
    load_trace, parse_trace, check_trace, check_handoff,
    Trace, Handoff, Payload, Task, Finding, TraceError,
    ERROR, WARNING, INFO,
)
```

| Function | Signature | Behavior |
| --- | --- | --- |
| `load_trace` | `(path: str \| os.PathLike) -> Trace` | Reads UTF-8 JSON and validates it. Raises `TraceError` (invalid JSON or schema) or `OSError` (file problems). |
| `parse_trace` | `(obj: dict, source: str = "<memory>") -> Trace` | Validates an already-parsed dict. For code that builds traces in memory. |
| `check_trace` | `(trace: Trace, *, threshold: float = 0.8, agents: bool = True, check=(), qualifiers=()) -> list[Finding]` | All findings for all handoffs, in stable order: on the wire and, unless `agents=False`, inside each agent (ARCHITECTURE §4.4). |
| `check_handoff` | `(handoff: Handoff, *, threshold: float = 0.8, check=(), qualifiers=()) -> list[Finding]` | Wire findings for one handoff. |
| `check_text` | `(sent: str, received: str, *, threshold: float = 0.8, check=(), qualifiers=()) -> list[Finding]` | Wire findings for two plain-text messages, read with `parse_text`. |
| `parse_text` | `(text: str) -> Payload` | The payload a plain-text message describes (DATABASE_SCHEMA §1.3). Never raises. |
| `lineage` | `(trace: Trace, *, threshold: float = 0.8, agents: bool = True, check=(), qualifiers=()) -> list[Fact]` | Every instruction and value, followed through the chain (ARCHITECTURE §4.5). `Fact.first` is the decisive `Event`: where it was first lost or changed. |
| `guard` | `(before, after, *, agent=None, carry=Carry(), fail_on="error", threshold=0.8, handoff_id="guard", check=(), qualifiers=(), repair=False) -> list[Finding]` | Checks one step **at run time**, before the next agent acts on it. Payloads are `Payload` objects, plain dicts in the trace format validated like a trace (`TraceError` with a path such as `after.values.budget_usd`), or plain-text strings. With `agent=None` it is a wire check (`sent`, `received`). With `agent="name"` it checks inside that agent (`what it received`, `what it is about to send`) with the agent rules and `carry`. Raises `HandoffRejected` if a finding is at or above `fail_on`, and otherwise returns the findings below it. With `repair=True` (needs a non-empty `carry`), carried facts that were dropped or changed are put back word for word first. It then returns `(Payload, findings before the repair)`, or raises with what is left. |
| `Recorder` | `(path=None, *, run_id="run", carry=None)`; `.handoff(frm, to, *, sent, received=None, parent=None, id=None) -> str`; `.trace`; `.save()` | Builds a valid trace from inside a running program. Each `handoff()` is validated at once (`TraceError` at the call site, and nothing is recorded). Payloads are copied when recorded. `received=None` means "got exactly what was sent". Used as a context manager it writes `path` atomically on exit, even when the block raises, because a crashed run's trace is the one most worth checking. `sent` and `received` may be plain-text strings. The version is 1 unless `parent` or `carry` is used (2), or a plain-text payload (3). |

| `integrations.ClaudeHooks` | `(rules, *, path=None, enforce=True, resume=False, **guard_options)`; `await hooks(input, tool_use_id, context)`; `.handle(input) -> dict`; `.recorder` | A Claude Agent SDK hook callback. Denies an `Agent` call whose prompt lost or changed anything in `rules`, and records briefs and results. Background results are recorded only when they arrive through `SubagentHandback`. |
| `integrations.openai_filter` | `(recorder, frm, to, *, rules=None, inner=None, **guard_options) -> input_filter` | An OpenAI Agents SDK `input_filter` around `inner`. Records the messages before and after it. With `rules`, raises `HandoffRejected` if one was lost. |

`check` takes the opt-in checks to run, `"qualifiers"` and `"terms"`, and `qualifiers` adds words to the first. An unknown name is a `ValueError`, so a typo never means "not checked". `Recorder.resume(path)` continues a saved trace, and `handoff(parent=False)` starts a new chain.

**Why a guard:** the Hallucination Snowball study found that checking at every handoff cut how many planted errors survived from 58.4% to 16.2%, compared with checking only at the end. `HandoffRejected.findings` lists every finding, which is the feedback to give the agent when retrying it. Runnable example: `examples/guard_demo.py`.

**Types**

- `Finding` has fields `handoff_id`, `kind`, `severity`, `message`, `detail`, `where` (`"wire"` or `"agent"`), and a method `to_dict()`. That method gives the report entry without `from`/`to`, which the CLI adds from the handoff.
- Severity constants are `ERROR = "error"`, `WARNING = "warning"`, `INFO = "info"`. They are plain strings, so `f.severity == "error"` works.
- `TraceError(ValueError)` carries `.path` (for example `handoffs[0].sent.values.budget_usd`) and `.source` (file name). `str(e)` gives `trace.json: handoffs[0].sent.values.budget_usd: null is not allowed`.
- `threshold` must satisfy `0 < threshold <= 1`. Otherwise `ValueError` is raised.

**Not in the v1 API (on purpose):** a rule registry, custom rule plugins, matcher injection, and async functions. They are added when a user needs them.

## 2. CLI

```
orthix [-h] [--version] [--json] [--fail-on {error,warning,info}]
       [--threshold FLOAT] [--wire-only] [--ignore KIND]
       [--check {qualifiers,terms}] [--qualifier WORD] TRACE [TRACE ...]
```

| Argument | Default | Meaning |
| --- | --- | --- |
| `TRACE` | required | One or more trace file paths. `-` reads stdin, and may appear at most once. |
| `--json` | off | Machine-readable report: one compact JSON object per trace, one per line (JSON Lines), even for a single trace. |
| `--fail-on` | `error` | Lowest severity that makes the exit code `1`. |
| `--threshold` | `0.8` | Instruction match similarity, in (0, 1]. |
| `--wire-only` | off | Check only `sent` vs `received` in each handoff, as v0.1 did. For traces whose `sent` records only what changed. |
| `--ignore KIND` | none | Drop findings of this kind. Can be repeated. An unknown kind is a usage error (exit `2`), so a typo fails loudly. |
| `--check` | none | Turn on an opt-in check. Can be repeated. Also accepted by `check-text`, `compaction`, `blame`, and `hook`. |
| `--qualifier WORD` | none | A further word for `--check qualifiers`. A usage error without that check. |
| `--version` | — | Prints `orthix X.Y.Z`. |

Also runnable as `python -m orthix ...`.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | All traces valid, and no finding at or above `--fail-on`. |
| `1` | At least one finding at or above `--fail-on`. |
| `2` | Usage error, unreadable file, invalid JSON, or invalid trace. Every trace is loaded and validated before anything is checked or printed. On the first bad file orthix prints only the error, so a partial result is never mistaken for a clean one. |

### `orthix check-text`

```
orthix check-text [-h] [--json] [--threshold FLOAT] [--fail-on {error,warning,info}] [--ignore KIND] SENT RECEIVED
```

Checks two plain-text files (`-` for stdin, at most once) as one handoff `h1` from `sent` to `received` in run `text`. Output, `--json`, and exit codes are those of `orthix TRACE`.

### `orthix compaction`

```
orthix compaction [-h] [--carry FILE] [--blame] [--json] [--threshold FLOAT]
                  [--fail-on {error,warning,info}] [--ignore KIND] BEFORE AFTER [AFTER ...]
```

Checks plain-text summaries of a context (`-` for stdin, at most once). The texts become a chain in run `compaction`, with handoffs `before`, `pass1`, `pass2`, ..., and each summary is checked with the inside-an-agent rules against the text before it. `--carry` reads a text file whose instructions and value keys are the `carry` list. It is an error (exit `2`) if that file is empty or doesn't match BEFORE. `--blame` prints the `orthix blame` output instead of the findings; `--fail-on` and `--ignore` still decide the exit code.

### `orthix hook`

```
orthix hook [-h] --rules FILE [--trace FILE] [--threshold FLOAT] [--check CHECK] [--qualifier WORD]
```

A Claude Code command hook: one hook event as JSON on stdin. For `PreToolUse` on `Agent` it prints a `permissionDecision: "deny"` object if the brief lost a rule, and nothing otherwise. For `PostToolUse` with `--trace` it adds the brief and the result to the trace file, with a `.lock` file so that parallel subagents don't overwrite each other. Bad rules, options, or input exit `2`, which blocks the brief instead of letting it through unchecked.

### `orthix blame`

```
orthix blame [-h] [--json] [--threshold FLOAT] [--wire-only] TRACE [TRACE ...]
```

Follows every instruction and value through the chain and prints, for each one that was lost, changed, or appeared after the start, where it came from and every step where it changed. Facts that went through untouched are counted, not listed. It always exits `0` (it is a diagnosis, not a gate) unless the input is bad (`2`). A trace file literally named `blame` can still be checked as `./blame`.

```
"Never share raw customer data"  sent by planner at h1, carried
  h1 => h2  inside researcher  lost

budget_usd: 500  sent by planner at h1, carried
  h2  researcher -> writer     changed: 50
  h3 => h4  inside reviewer    changed: 500
```

The first event is the decisive one: the budget went wrong on the wire at h2, and the reviewer's 500 later is a second, separate change with no source, not a fix. The full output for the example is `examples/trace.blame.expected.txt`. `--json` prints `{"version": 1, "run_id": ..., "facts": [...]}`. Each fact has `kind`, `key`, `value`, `handoff_id`, `where` (`root`, `wire`, `agent`), `carried`, and `events`, and each event has `handoff_id`, `where`, `change` (`lost`, `flipped`, `renumbered`, `changed`, and with the opt-in checks `unqualified` or `swapped`), `before`, and `after`.

A report-only run (never fail) isn't a flag. CI configs already handle that, for example GitHub Actions' `continue-on-error: true`.

### Text report

```
orthix: run demo-1 | 1 handoff | 4 findings (3 error, 1 warning)

h1  planner -> researcher
  error    polarity_flip     "Do not email the customer" -> "Email the customer"
  error    changed_value     budget_usd: 500 -> 50
  warning  status_changed    task t1: pending -> done
  error    unsupported_done  task t1 "Find pricing data" is done with no evidence
```

- Agent findings get their own block before the handoff's wire block, headed `{parent} => {id}  inside {agent}`, for example `h1 => h2  inside researcher` (see `examples/trace.expected.txt`).
- Header format: `orthix: run {run_id} | {n} handoff(s) | {k} finding(s) ({counts})`. Counts list only non-zero severities, in the order error, warning, info.
- Handoffs with no findings are left out of the text report. A clean trace prints `orthix: run demo-1 | 1 handoff | no findings`.
- Severity and kind columns are padded for alignment. There is no color in v1. Long instruction text is shown in full (no truncation), because a cut-off instruction hides the very change being reported.
- With several traces, reports are separated by a blank line. Within a report, each handoff block is preceded by a blank line.
- The severity column is padded to 7 characters (`warning`). The kind column is padded to the longest kind in that report.
- Output encoding: when output is redirected, Windows writes in the legacy code page (for example cp1252), which cannot encode text such as the rupee sign. The text report escapes such characters (`\u20b9`) instead of crashing. JSON output is always pure ASCII, which is lossless, so it never has this problem.

### Error output (stderr, exit 2)

Usage errors (an unknown `--ignore` kind, `--threshold` outside (0, 1], `-` given twice, a missing `TRACE`) come from argparse: a usage line, then `orthix: error: ...`. Input errors print one line and nothing else:

```
orthix: error: trace.json: line 4 column 12: Expecting ',' delimiter
orthix: error: trace.json: handoffs[1].id: duplicate id "h1"
orthix: error: missing.json: No such file or directory
```

## 3. Finding messages

| Kind | Message template |
| --- | --- |
| `lost_instruction` | `"{sent}" not found in received (closest: "{best}" at {score:.2f})`; the closest part is omitted when nothing was received |
| `polarity_flip` | `"{sent}" -> "{received}"` |
| `number_changed` | `"{sent}" -> "{received}"` |
| `added_instruction` | `"{received}" was not in sent` |
| `missing_value` | `{key}: {sent} missing in received` |
| `changed_value` | `{key}: {sent} -> {received}` |
| `added_value` | `{key}: {received} was not in sent` |
| `missing_task` | `task {id} "{title}" missing in received` |
| `status_changed` | `task {id}: {sent} -> {received}` |
| `unsupported_done` | `task {id} "{title}" is done with no evidence` |
| `qualifier_dropped` | `"{sent}" -> "{received}" (lost: {words})` |
| `changed_terms` | `"{sent}" -> "{received}" ({words} -> {words})` |
| `untrusted_instruction` | `"{received}" came from {source} content and was passed on` |

Values are rendered with `json.dumps`, so strings are quoted and numbers are not: `region: "EU" -> "US"`.

## 4. Stability promises (v0.x)

- Finding `kind` names, the report JSON keys, and the exit-code meanings are frozen from the first release. Changes require a major version bump.
- Message wording may change in minor releases. Tools should parse `kind` and `detail`, not `message`.

## 5. Later: HTTP API

Added only if teams need a shared service (roadmap phase L5). This is a sketch, not a commitment.

| Method and path | Purpose |
| --- | --- |
| `POST /v1/checks` | Body: a trace. Response: the report JSON. Stateless and stores nothing. |
| `POST /v1/runs` | Store a trace's findings in history. Returns a run id. |
| `GET /v1/runs?from_agent=&to_agent=&since=` | List stored runs with summaries. |
| `GET /v1/runs/{id}` | One run's report. |
| `PATCH /v1/findings/{id}` | Body: `{"review": "true_positive" \| "false_positive"}`. |
| `GET /v1/stats/pairs` | Findings per agent pair over time. |
| `GET /v1/health` | Liveness. |

Requirements if built: API keys hashed at rest, every query scoped by project, a 1 MB request limit, and a request schema identical to the trace format (one validator, shared with the CLI).
