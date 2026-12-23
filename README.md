# orthix

Find where a multi-agent run lost or changed an instruction, and which agent did it.

When one AI agent hands work to another, things go missing on the way. "Do not email the customer" becomes "Email the customer", a budget of 500 becomes 50, a rule the planner set never reaches the writer, or a task is marked done with nothing to show for it. Every agent looks fine on its own, so nobody notices, and when the final answer is wrong, nobody can say which step broke it.

Research on multi-agent failures points the same way. Most failures come from coordination between agents rather than from any single model ([MAST, NeurIPS 2025](https://arxiv.org/abs/2503.13657)). Agents drop context when they re-delegate ([Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system), [Cognition](https://cognition.ai/blog/dont-build-multi-agents)). Checking every handoff stops errors from snowballing ([2026](https://arxiv.org/abs/2608.14588)). And finding the step that caused a failure is hard: the best method in [Who&When (ICML 2025)](https://arxiv.org/abs/2505.00212) found it only 14.2% of the time on average.

orthix reads a recorded trace of the handoffs and checks two things:
- **on the wire:** did the next agent receive what was sent?
- **inside each agent:** did it pass on what it received?

For every instruction and value, `orthix blame` names the step where it first went wrong. `orthix.guard` can stop a bad handoff at run time, before the next agent acts on it. It is a small Python library and command-line tool: no dependencies, no network, no LLM calls, and the same input always gives the same report.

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

The example is a market-report pipeline: planner -> researcher -> writer -> reviewer -> publisher. It contains one of every wire problem and the typical failures inside agents. Check it:

```console
$ orthix examples/trace.json
orthix: run market-report-42 | 4 handoffs | 15 findings (10 error, 3 warning, 2 info)

h1  planner -> researcher
  error    lost_instruction   "Only use sources published after 2023" not found in received (closest: "Cite at least 2 sources" at 0.35)
  error    polarity_flip      "Do not email the customer" -> "Email the customer"
  error    number_changed     "Cite at least 3 sources" -> "Cite at least 2 sources"
  warning  added_instruction  "Include a pricing table" was not in sent

h1 => h2  inside researcher
  error    lost_instruction   carried: "Never share raw customer data" not passed on (closest: "Email the customer" at 0.54)

h2  researcher -> writer
  error    missing_value      deadline: "2026-12-05" missing in received
  error    changed_value      budget_usd: 500 -> 50
  info     added_value        tone: "casual" was not in sent

h2 => h3  inside writer
  warning  lost_instruction   "Include a pricing table" not passed on (closest: "Cite at least 2 sources" at 0.30)
  error    number_changed     "Keep the report under 800 words." -> "Keep the report under 1500 words"

h3  writer -> reviewer
  error    missing_task       task t3 "Check the figures" missing in received
  warning  status_changed     task t2: in_progress -> done
  error    unsupported_done   task t2 "Draft the summary" is done with no evidence

h3 => h4  inside reviewer
  error    changed_value      budget_usd: 50 -> 500
  info     added_value        approved: true was not in received
$ echo $?
1
```

The report has two kinds of block:
- **`h2  researcher -> writer`** is the **wire**: what the researcher sent vs what the writer received.
- **`h1 => h2  inside researcher`** is **inside the agent**: what the researcher received at `h1` vs what it passed on at `h2`.

The researcher dropped "Never share raw customer data", which the trace marks as **carried** (it must reach the end), so the drop is an error. Dropping an ordinary instruction inside an agent is only a warning, because agents legitimately use instructions up. The wire of `h4` is clean: it contains harmless rewording that orthix deliberately ignores ("Don't publish before Friday" vs "Do not publish before Friday.", `500` vs `500.0`).

The commands in this README are written for a POSIX shell (bash, zsh, Git Bash). On PowerShell, use `$LASTEXITCODE` instead of `$?`.

## Which agent broke it: `orthix blame`

`orthix blame` follows every instruction and value through the chain. For each one that was lost, changed, or appeared from nowhere, it shows where it came from and every step where it changed. The first step listed is the one that went wrong first.

```console
$ orthix blame examples/trace.json
orthix blame: run market-report-42 | 13 facts | 8 changed or lost | 6 added after the start

"Do not email the customer"  sent by planner at h1
  h1  planner -> researcher    flipped: "Email the customer"

"Cite at least 3 sources"  sent by planner at h1
  h1  planner -> researcher    numbers changed: "Cite at least 2 sources"

"Only use sources published after 2023"  sent by planner at h1
  h1  planner -> researcher    lost

"Never share raw customer data"  sent by planner at h1, carried
  h1 => h2  inside researcher  lost

budget_usd: 500  sent by planner at h1, carried
  h2  researcher -> writer     changed: 50
  h3 => h4  inside reviewer    changed: 500

deadline: "2026-12-05"  sent by planner at h1
  h2  researcher -> writer     lost

"Include a pricing table"  added on the wire at h1 (planner -> researcher)
  h2 => h3  inside writer      lost

"Keep the report under 800 words"  added inside researcher at h2
  h2 => h3  inside writer      numbers changed: "Keep the report under 1500 words"

tone: "casual"  added on the wire at h2 (researcher -> writer)

"Don't publish before Friday"  added inside reviewer at h4

"Link the 3 sources"  added inside reviewer at h4

approved: true  added inside reviewer at h4
```

Read the budget: it went wrong on the wire at `h2` (500 became 50). The reviewer's 500 later is a second change with no source, not a fix. Blame always exits 0 unless the input is bad. It is a diagnosis; the check command is the gate.

## Stop it at run time: `orthix.guard`

`guard` checks one step before the next agent runs, and raises `HandoffRejected` if a finding is at or above `fail_on` (default `error`). Pass plain dicts in the trace format. With `agent=`, it checks what that agent received against what it is about to send:

```python
import orthix

CARRY = orthix.Carry(instructions=("Never share raw customer data",), values=("budget_usd",))
brief = {"instructions": ["Cite at least 2 sources", "Never share raw customer data"],
         "values": {"budget_usd": 500}}
handoff = {"instructions": ["Cite at least 2 sources"], "values": {"budget_usd": 500}}

try:
    orthix.guard(brief, handoff, agent="researcher", carry=CARRY)
except orthix.HandoffRejected as e:
    print(e)  # retry the researcher with e.findings as feedback
```

```text
handoff rejected:
  error lost_instruction: carried: "Never share raw customer data" not passed on (closest: "Cite at least 2 sources" at 0.35)
```

Without `agent=`, `guard(sent, received)` checks the wire. A runnable version is in [examples/guard_demo.py](https://github.com/Dhruvvv13/orthix/blob/main/examples/guard_demo.py).

## Record a trace: `orthix.Recorder`

```python
import orthix

with orthix.Recorder() as rec:  # Recorder("run.json") also writes the file on exit
    brief = {"instructions": ["Do not email the customer"], "values": {"budget_usd": 500}}
    h1 = rec.handoff("planner", "researcher", sent=brief)
    rec.handoff("researcher", "writer", sent={"values": {"budget_usd": 500}}, parent=h1)

for f in orthix.check_trace(rec.trace):
    print(f.where, f.severity, f.kind, f.message)
```

```text
agent warning lost_instruction "Do not email the customer" not passed on
```

Each `handoff()` is validated immediately, so a mistake raises where it was made. `received` defaults to `sent` (an in-process handoff). The file is written atomically, and is written even if the run crashes, because a crashed run's trace is the one most worth checking.

## Check plain-text messages: `orthix check-text`

Most agents pass prose, not JSON. `check-text` compares two plain-text messages:

```text
$ cat sent.txt
Do not email the customer. Cite at least 3 sources.
- Keep the report under 800 words
budget_usd: 500
$ orthix check-text sent.txt received.txt
orthix: run text | 1 handoff | 3 findings (3 error)

h1  sent -> received
  error    polarity_flip   "Do not email the customer" -> "Email the customer"
  error    number_changed  "Cite at least 3 sources" -> "Cite at least 2 sources"
  error    changed_value   budget_usd: 500 -> 50
```

Each sentence or bullet becomes an instruction, and a `key: value` line becomes a value when the value is a number, `true`/`false`, or at most three words. Headings and short labels such as `Constraints:` are skipped. From Python, use `orthix.check_text(sent, received)`. `guard` and `Recorder` also accept plain text, and a `"version": 3` trace may give any `sent` or `received` as a string ([examples/trace_text.json](https://github.com/Dhruvvv13/orthix/blob/main/examples/trace_text.json)). Tasks still need the JSON form.

## Check a summary: `orthix compaction`

When a long context is summarized to save space, rules can disappear. `compaction` compares the original text with its summary. Give several summaries in order and each one is compared with the one before it:

```console
$ cd examples/compaction
$ orthix compaction before.txt pass1.txt pass2.txt pass3.txt --carry rules.txt
orthix: run compaction | 4 handoffs | 4 findings (2 error, 2 warning)

before => pass1  inside compactor
  warning  lost_instruction  "Use a formal tone" not passed on (closest: "Don't email the customer" at 0.46)

pass1 => pass2  inside compactor
  error    number_changed    "Cite at least 3 sources" -> "Cite at least 2 sources"

pass2 => pass3  inside compactor
  error    lost_instruction  carried: "Never share raw customer data" not passed on (closest: "Do not email the customer" at 0.54)
  warning  missing_value     region: "EU" not passed on
$ echo $?
1
```

`--carry FILE` lists the rules and `key: value` lines that every summary must keep. Dropping one of them is an error; dropping anything else is a warning, because summaries are meant to drop things. Without `--carry`, a lost rule is therefore only a warning (use `--fail-on warning` to fail on any loss). A changed number, value, or "not" is always an error. New sentences are not reported. If the rules file doesn't match the original text, orthix exits with 2 instead of giving a falsely clean report.

`--blame` follows each fact from the original and shows which pass lost it. The exit code stays the same:

```console
$ orthix compaction before.txt pass1.txt pass2.txt pass3.txt --carry rules.txt --blame
orthix blame: run compaction | 7 facts | 4 changed or lost | 0 added after the start

"Never share raw customer data"  sent by source at before, carried
  pass2 => pass3  inside compactor   lost

"Cite at least 3 sources"  sent by source at before
  pass1 => pass2  inside compactor   numbers changed: "Cite at least 2 sources"

"Use a formal tone"  sent by source at before
  before => pass1  inside compactor  lost

region: "EU"  sent by source at before
  pass2 => pass3  inside compactor   lost
$ cd ../..
```

Text is read as in `check-text`, and `--json`, `--threshold`, `--fail-on`, and `--ignore` work the same way. A summary that rephrases a rule heavily, or merges several into one sentence, can be reported as having lost it.

## Writing a trace

A trace is a JSON file. Each handoff says who sent it, who received it, and what was in it on each side:

```json
{
  "version": 2,
  "run_id": "demo-1",
  "carry": {"instructions": ["Do not email the customer"], "values": ["budget_usd"]},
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
| `version` | `1` or `2`. Version 2 allows `carry` and `parent`, and version 1 files keep working. |
| `run_id` | Optional name for the run. Defaults to the file name without `.json`. |
| `carry` | Version 2, optional: instructions and value keys that must survive every agent. Dropping one inside an agent is an error, not a warning. |
| `handoffs[].id`, `from`, `to` | A unique id for the handoff, and the two agents' names. |
| `handoffs[].parent` | Version 2, optional: the id of the earlier handoff the sender acted on. A plain pipeline (`a -> b`, `b -> c`) doesn't need it, because orthix infers it. Fan-out to parallel agents does. |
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

| Kind | On the wire | Inside an agent | Fires when |
| --- | --- | --- | --- |
| `lost_instruction` | error | warning (error if carried) | An instruction has no close match on the other side. |
| `polarity_flip` | error | error | A matched instruction gained or lost a "not" ("Do not email" -> "Email"). |
| `number_changed` | error | error | A matched instruction's numbers changed ("3 sources" -> "2 sources"). |
| `added_instruction` | warning | not checked | A received instruction was never sent. Inside an agent, writing instructions is its job. |
| `missing_value` | error | warning (error if carried) | A value is missing on the other side. |
| `changed_value` | error | error | A value changed (`500` -> `50`). `500` and `500.0` are equal; `true` never equals `1`. |
| `added_value` | info | info | A value appeared that wasn't there before. |
| `missing_task` | error | warning | A task is missing on the other side. |
| `status_changed` | warning | not checked | A task's status changed. Inside an agent, doing tasks is its job. |
| `unsupported_done` | error | not checked | A received task is `done` with no evidence. |

Instructions are matched by text similarity, after ignoring case, punctuation, contractions ("don't" = "do not"), negation words, and numbers. That is why rewording passes, while a dropped "not" or a changed number is still caught. Two instructions count as the same when their similarity is at least 0.8 (change it with `--threshold`). How well this works, including where it fails, is measured in the next section.

## How well it works

[BENCHMARK.md](https://github.com/Dhruvvv13/orthix/blob/main/BENCHMARK.md) is regenerated by `python bench/run.py` from 70 hand-labeled instruction pairs and 500 seeded agent chains. A test fails if it goes stale. At the default threshold:

| | orthix | Text diff |
| --- | --- | --- |
| Flips and number changes caught, with the right kind | 100% (25/25) | 100%, but it can't say what changed |
| False alarms on harmless rewording | 38% (12/32) | 94 to 100% |
| Similar-looking substitutions caught ("sales team" -> "legal team") | **31% (4/13)** | 100% |
| Blame names the step that first went wrong (chains with rewording noise) | 74% | n/a |

The bold line is the main weakness, and it is silent. Once two instructions are paired, only negation and numbers are compared. No threshold fixes both rows: lowering it cuts false alarms but misses every substitution. That makes this labeled set the acceptance test for the next step, semantic matching.

## Options and exit codes

| Option | Effect |
| --- | --- |
| `TRACE ...` | One or more trace files, or `-` to read one from stdin. |
| `--json` | Print one compact JSON report per trace (JSON Lines), for other tools to read. |
| `--fail-on {error,warning,info}` | Lowest severity that makes the exit code 1. Default: `error`. |
| `--threshold FLOAT` | How similar two instructions must be to count as the same, in (0, 1]. Default: `0.8`. |
| `--wire-only` | Check only sent vs received in each handoff, as orthix 0.1 did. Use it for traces whose `sent` records only what changed. |
| `--ignore KIND` | Drop findings of this kind. Can be repeated. |

`orthix blame` takes `TRACE ...`, `--json`, `--threshold`, and `--wire-only`.

| Exit code | Meaning |
| --- | --- |
| `0` | No findings at or above `--fail-on` (blame: always, unless the input is bad). |
| `1` | At least one finding at or above `--fail-on`. |
| `2` | Bad command-line arguments, or a trace that can't be read or is invalid. Nothing is printed to stdout. |

With `--json`, each finding also carries `where` (`wire` or `agent`) and a `detail` object with the raw data:

```console
$ echo '{"version": 1, "handoffs": [{"id": "h1", "from": "a", "to": "b", "sent": {"values": {"budget_usd": 500}}, "received": {"values": {"budget_usd": 50}}}]}' | orthix - --json
{"version":1,"run_id":"stdin","summary":{"handoffs":1,"findings":1,"error":1,"warning":0,"info":0},"findings":[{"handoff_id":"h1","from":"a","to":"b","where":"wire","kind":"changed_value","severity":"error","message":"budget_usd: 500 -> 50","detail":{"key":"budget_usd","sent":500,"received":50}}]}
```

## Use it in CI

Have your agent pipeline write a trace file (for example with `Recorder`), then fail the build when a handoff loses something. In GitHub Actions:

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
        print(finding.handoff_id, finding.where, finding.kind)
```

```text
h1 wire lost_instruction
h1 wire polarity_flip
h1 wire number_changed
h2 agent lost_instruction
h2 wire missing_value
h2 wire changed_value
h3 agent number_changed
h3 wire missing_task
h3 wire unsupported_done
h4 agent changed_value
```

The public API is `load_trace`, `parse_trace`, `check_trace`, `check_handoff`, `lineage`, `guard`, and `Recorder`, plus the types they use. Invalid input raises `TraceError` (a `ValueError`) with the exact path. The full API is in [API_DESIGN.md](https://github.com/Dhruvvv13/orthix/blob/main/API_DESIGN.md).

## Limitations

orthix compares text; it does not understand it. Known gaps, measured in [BENCHMARK.md](https://github.com/Dhruvvv13/orthix/blob/main/BENCHMARK.md) where possible:

- **Similar-looking substitutions are often silent.** "Notify the sales team" -> "Notify the legal team" pairs as the same instruction, and within a pair only negation and numbers are compared.
- **Heavy paraphrases raise false alarms.** Passive voice, reordered clauses, and synonyms can fall below the threshold and show up as one lost and one added instruction.
- **Plain text is read line by line.** A `key: value` pair counts only on its own line, a sentence splits only before a capital letter or digit, and an abbreviation such as "Mr. Smith" splits a sentence.
- **Numbers written as words** ("five") are not detected as numbers.
- **Negation is a simple count.** An odd number of negation words means "negated", so "email no one except the manager" or "unless approved" can be misread.
- **Units are not understood.** "500 USD" vs "500 EUR" only lowers the similarity score. Put amounts in `values` instead.
- **Evidence is checked for presence, not truth.** A `done` task with `"evidence": ["report.pdf"]` passes even if the file doesn't exist.
- **One parent per handoff.** When an agent merges the results of two subagents, it is compared with only one of them.
- **Speed.** A typical trace takes well under a second. The worst case measured (100 handoffs, each with 20 shuffled, unrelated instructions on both sides) takes about 10 seconds.

## Project documents

| File | What it covers |
| --- | --- |
| [PROJECT_GUIDE.md](https://github.com/Dhruvvv13/orthix/blob/main/PROJECT_GUIDE.md) | The whole project explained: how it works, why each decision was made, and how it was tested. |
| [BENCHMARK.md](https://github.com/Dhruvvv13/orthix/blob/main/BENCHMARK.md) | Measured accuracy, and every case orthix gets wrong. |
| [ARCHITECTURE.md](https://github.com/Dhruvvv13/orthix/blob/main/ARCHITECTURE.md) | Modules, data flow, the matching algorithm, the checks inside agents, and lineage. |
| [API_DESIGN.md](https://github.com/Dhruvvv13/orthix/blob/main/API_DESIGN.md) | The Python API, CLI, report formats, and finding messages. |
| [DATABASE_SCHEMA.md](https://github.com/Dhruvvv13/orthix/blob/main/DATABASE_SCHEMA.md) | The trace and report formats and their validation rules. |
| [CHANGELOG.md](https://github.com/Dhruvvv13/orthix/blob/main/CHANGELOG.md) | What changed in each release. |

## Running the tests

From a clone of the repository:

```bash
python -m pip install -e .
python -m unittest discover -s tests
python bench/run.py --check
```

## License

MIT. See [LICENSE](https://github.com/Dhruvvv13/orthix/blob/main/LICENSE).
