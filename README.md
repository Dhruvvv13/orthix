# orthix

Check multi-agent handoffs for lost instructions, changed numbers, and unsupported claims.

When one AI agent hands work to another, things go missing on the way. "Do not email the customer" becomes "Email the customer", a budget of 500 becomes 50, or a task is marked done with nothing to show for it. Every agent along the chain looks fine on its own, so nobody notices.

orthix reads a recorded trace of those handoffs, compares what each agent **sent** with what the next one **received**, and reports every difference that matters. It is a small command-line tool and Python library: no dependencies, no network, no LLM calls, and the same input always gives the same report.

## Install

orthix needs Python 3.11 or newer:

```bash
python -m pip install orthix
```

The examples below use the example trace from the repository. To follow along, clone it and run them from its folder:

```bash
git clone https://github.com/Dhruvvv13/orthix.git
cd orthix
```

## Quick start

The repository ships an example trace: a four-step pipeline (planner, researcher, writer, reviewer, publisher) with one of every kind of problem in it. Check it:

```console
$ orthix examples/trace.json
orthix: run market-report-42 | 4 handoffs | 10 findings (7 error, 2 warning, 1 info)

h1  planner -> researcher
  error    lost_instruction   "Only use sources published after 2023" not found in received (closest: "Cite at least 2 sources" at 0.35)
  error    polarity_flip      "Do not email the customer" -> "Email the customer"
  error    number_changed     "Cite at least 3 sources" -> "Cite at least 2 sources"
  warning  added_instruction  "Include a pricing table" was not in sent

h2  researcher -> writer
  error    missing_value      deadline: "2026-12-05" missing in received
  error    changed_value      budget_usd: 500 -> 50
  info     added_value        tone: "casual" was not in sent

h3  writer -> reviewer
  error    missing_task       task t3 "Check the figures" missing in received
  warning  status_changed     task t2: in_progress -> done
  error    unsupported_done   task t2 "Draft the summary" is done with no evidence
$ echo $?
1
```

The fourth handoff, `h4`, is not listed because it is clean. It contains harmless rewording that orthix deliberately ignores: "Don't publish before Friday" vs "Do not publish before Friday.", and `500` vs `500.0`.

The commands in this README are written for a POSIX shell (bash, zsh, Git Bash). On PowerShell, use `$LASTEXITCODE` instead of `$?`.

## Writing a trace

A trace is a JSON file. Each handoff says who sent it, who received it, and what was in it on each side:

```json
{
  "version": 1,
  "run_id": "demo-1",
  "handoffs": [
    {
      "id": "h1",
      "from": "planner",
      "to": "researcher",
      "sent": {
        "instructions": ["Do not email the customer", "Cite at least 3 sources"],
        "values": {"budget_usd": 500, "region": "EU"},
        "tasks": [{"id": "t1", "title": "Find pricing data", "status": "pending"}]
      },
      "received": {
        "instructions": ["Email the customer", "Cite at least 3 sources"],
        "values": {"budget_usd": 50, "region": "EU"},
        "tasks": [{"id": "t1", "title": "Find pricing data", "status": "done", "evidence": []}]
      }
    }
  ]
}
```

| Field | Meaning |
| --- | --- |
| `version` | Always `1`. |
| `run_id` | Optional name for the run. Defaults to the file name without `.json`. |
| `handoffs[].id`, `from`, `to` | A unique id for the handoff, and the two agents' names. |
| `sent`, `received` | What the sender passed on, and what the receiver actually got or acted on. |
| `instructions` | Free-text instructions, as a list of strings. |
| `values` | Named settings: numbers, strings, or booleans (no nesting, no `null`). |
| `tasks` | Each has an `id`, a `status` (`pending`, `in_progress`, `done`, `failed`), and optionally a `title` and `evidence` (a list of file paths, URLs, or notes). |

`instructions`, `values`, and `tasks` are all optional. orthix validates the trace strictly: an unknown field, a duplicate key, or a wrong type is an error that names the exact place, so a typo can never produce a falsely clean report:

```console
$ echo '{"version": 1, "handoffs": [{"id": "h1", "from": "a", "to": "b", "sent": {"instruction": ["x"]}, "received": {}}]}' | orthix -
orthix: error: stdin: handoffs[0].sent.instruction: unknown field (expected one of: instructions, values, tasks)
$ echo $?
2
```

The full format, with every validation rule, is in [DATABASE_SCHEMA.md](https://github.com/Dhruvvv13/orthix/blob/main/DATABASE_SCHEMA.md).

## What orthix finds

| Kind | Severity | Fires when |
| --- | --- | --- |
| `lost_instruction` | error | A sent instruction has no close match in received. |
| `polarity_flip` | error | A matched instruction gained or lost a "not" ("Do not email" -> "Email"). |
| `number_changed` | error | A matched instruction's numbers changed ("3 sources" -> "2 sources"). |
| `added_instruction` | warning | A received instruction was never sent. |
| `missing_value` | error | A sent value is missing in received. |
| `changed_value` | error | A value changed (`500` -> `50`). `500` and `500.0` are equal; `true` never equals `1`. |
| `added_value` | info | A received value was never sent. |
| `missing_task` | error | A sent task is missing in received. |
| `status_changed` | warning | A task's status changed. |
| `unsupported_done` | error | A received task is `done` with no evidence. |

Instructions are matched by text similarity, after ignoring case, punctuation, contractions ("don't" = "do not"), negation words, and numbers. That is why rewording passes, while a dropped "not" or a changed number is still caught. Two instructions count as the same when their similarity is at least 0.8 (change it with `--threshold`).

## Options and exit codes

```console
$ orthix examples/trace.json --fail-on warning --ignore unsupported_done --ignore lost_instruction --ignore polarity_flip --ignore number_changed --ignore missing_value --ignore changed_value --ignore missing_task
orthix: run market-report-42 | 4 handoffs | 3 findings (2 warning, 1 info)

h1  planner -> researcher
  warning  added_instruction  "Include a pricing table" was not in sent

h2  researcher -> writer
  info     added_value        tone: "casual" was not in sent

h3  writer -> reviewer
  warning  status_changed     task t2: in_progress -> done
$ echo $?
1
```

| Option | Effect |
| --- | --- |
| `TRACE ...` | One or more trace files, or `-` to read one from stdin. |
| `--json` | Print one compact JSON report per trace (JSON Lines), for other tools to read. |
| `--fail-on {error,warning,info}` | Lowest severity that makes the exit code 1. Default: `error`. |
| `--threshold FLOAT` | How similar two instructions must be to count as the same, in (0, 1]. Default: `0.8`. |
| `--ignore KIND` | Drop findings of this kind. Can be repeated. |

| Exit code | Meaning |
| --- | --- |
| `0` | No findings at or above `--fail-on`. |
| `1` | At least one finding at or above `--fail-on`. |
| `2` | Bad command-line arguments, or a trace that can't be read or is invalid. Nothing is printed to stdout. |

With `--json`, each finding also carries a `detail` object with the raw data (for a lost instruction, the closest candidate and its score):

```console
$ orthix examples/trace.json --json --ignore polarity_flip --ignore number_changed --ignore added_instruction --ignore missing_value --ignore changed_value --ignore added_value --ignore missing_task --ignore status_changed --ignore unsupported_done
{"version":1,"run_id":"market-report-42","summary":{"handoffs":4,"findings":1,"error":1,"warning":0,"info":0},"findings":[{"handoff_id":"h1","from":"planner","to":"researcher","kind":"lost_instruction","severity":"error","message":"\"Only use sources published after 2023\" not found in received (closest: \"Cite at least 2 sources\" at 0.35)","detail":{"sent":"Only use sources published after 2023","best_candidate":"Cite at least 2 sources","best_score":0.35}}]}
```

## Use it in CI

Have your agent pipeline write a trace file, then fail the build when a handoff loses something. In GitHub Actions:

```yaml
- uses: actions/setup-python@v7
  with:
    python-version: "3.13"
- run: python -m pip install orthix
- run: orthix traces/*.json --fail-on warning
```

## Use it from Python

```python
from orthix import load_trace, check_trace

trace = load_trace("examples/trace.json")
for finding in check_trace(trace):
    if finding.severity == "error":
        print(finding.handoff_id, finding.kind)
```

```text
h1 lost_instruction
h1 polarity_flip
h1 number_changed
h2 missing_value
h2 changed_value
h3 missing_task
h3 unsupported_done
```

`load_trace` raises `TraceError` (a `ValueError`) for an invalid trace. The full API is in [API_DESIGN.md](https://github.com/Dhruvvv13/orthix/blob/main/API_DESIGN.md).

## Limitations

orthix compares text; it does not understand it. Known gaps:

- **Paraphrases can be missed.** "Cite 3+ sources" and "Use at least three references" share too few characters to match, so they are reported as one lost and one added instruction. Lowering `--threshold` helps, at the cost of more false matches.
- **Numbers written as words** ("three") are not detected as numbers.
- **Negation is a simple count.** An odd number of negation words means "negated", so "email no one except the manager" or "unless approved" can be misread.
- **Units are not understood.** "500 USD" vs "500 EUR" only lowers the similarity score. Put amounts in `values` instead.
- **Evidence is checked for presence, not truth.** A `done` task with `"evidence": ["report.pdf"]` passes even if the file doesn't exist.
- **Each handoff is checked on its own.** An instruction that disappears over several handoffs is caught only at the handoff where it was dropped.
- **Speed.** A typical trace takes well under a second. The worst case measured (100 handoffs, each with 20 shuffled, unrelated instructions on both sides) takes about 10 seconds.

## Project documents

| File | What it covers |
| --- | --- |
| [PROJECT_GUIDE.md](https://github.com/Dhruvvv13/orthix/blob/main/PROJECT_GUIDE.md) | The whole project explained: how it works, why each decision was made, and how it was tested. |
| [ARCHITECTURE.md](https://github.com/Dhruvvv13/orthix/blob/main/ARCHITECTURE.md) | Modules, data flow, and the matching algorithm. |
| [API_DESIGN.md](https://github.com/Dhruvvv13/orthix/blob/main/API_DESIGN.md) | The Python API, CLI, report formats, and finding messages. |
| [DATABASE_SCHEMA.md](https://github.com/Dhruvvv13/orthix/blob/main/DATABASE_SCHEMA.md) | The trace and report formats and their validation rules. |
| [DEVELOPMENT_ROADMAP.md](https://github.com/Dhruvvv13/orthix/blob/main/DEVELOPMENT_ROADMAP.md) | The build phases and later plans. |
| [PROGRESS.md](https://github.com/Dhruvvv13/orthix/blob/main/PROGRESS.md) | What was built and verified in each phase. |

## Running the tests

From a clone of the repository:

```bash
python -m pip install -e .
python -m unittest discover -s tests
```

## License

MIT. See [LICENSE](https://github.com/Dhruvvv13/orthix/blob/main/LICENSE).
