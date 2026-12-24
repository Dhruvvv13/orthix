# orthix in brief

A one-page summary of the project. For the full story, see [PROJECT_GUIDE.md](PROJECT_GUIDE.md).

## The problem

In a multi-agent AI system, agents pass work to each other. Things get lost or changed on the way: "Do not email the customer" becomes "Email the customer", a budget of 500 becomes 50, or a task is marked done with no proof. Each agent looks fine on its own, so nobody notices.

## What orthix does

orthix reads a **trace** (a JSON file recording what each agent sent and what the next one received) and reports every difference that matters:

```console
$ pip install orthix
$ orthix examples/trace.json
h1  planner -> researcher
  error    polarity_flip      "Do not email the customer" -> "Email the customer"
  error    number_changed     "Cite at least 3 sources" -> "Cite at least 2 sources"
...
```

By default it finds 10 kinds of problems: lost, flipped, renumbered, or added **instructions**; missing, changed, or added **values**; and missing tasks, changed task statuses, or tasks marked **done without evidence**. Harmless rewording ("Don't" vs "Do not.", `500` vs `500.0`) is ignored.

It also checks whether each agent passed on what it received, and:

- `orthix blame` names the step where each fact first went wrong.
- `orthix check-text` compares two plain-text messages.
- `orthix compaction` checks whether summaries of a context kept its rules.
- `orthix.guard` stops a bad handoff before the next agent acts, and can restore carried facts.
- `orthix.Recorder` writes a trace from a running program.
- `orthix.integrations` checks subagent briefs in Claude, and handoffs in the OpenAI Agents SDK.
- Opt-in checks (`--check terms`, `--check qualifiers`) report swapped words and dropped qualifiers. Payloads marked as tool or web content are watched for instructions that spread.

It is pure Python with **no dependencies**, no network, and no AI calls, so the same input always gives the same report.

## How it works

| Module | Job |
| --- | --- |
| `model.py` | Reads the trace and validates it strictly. Any mistake is rejected with its exact location, so a typo can't produce a falsely clean report. |
| `extract.py` | Text helpers: normalise text, find numbers, detect negation ("not", "don't"), and build a "skeleton" of each instruction with those removed. |
| `check.py` | Pairs each sent instruction with its received version (by skeleton similarity), then runs the rules. Also holds `guard`. |
| `lineage.py` | Follows each fact through the chain, for `orthix blame`. |
| `text.py` | Turns plain text into instructions and values. |
| `recorder.py` | Records a trace from a running program. |
| `integrations.py` | Claude hooks and the OpenAI Agents SDK filter. |
| `cli.py` | The `orthix` command: a text or JSON report, and exit codes (0 clean, 1 problems found, 2 bad input) so it can fail a CI build. |

The key idea: instructions are matched with the negation and numbers **removed**, so "Do not email" and "Email" pair up, and the difference is then reported as a flip instead of one lost and one added instruction.

## How it was built

Version 0.1.0 was built in seven phases, each approved before the next began:

| Phase | Built |
| --- | --- |
| 1 | Project skeleton, packaging, CI |
| 2 | Text helpers (`extract.py`) |
| 3 | Matching and the 10 rules (`check.py`) |
| 4 | Trace loading and strict validation (`model.py`) |
| 5 | The command-line tool (`cli.py`) |
| 6 | Example trace and a "golden" test of the full output |
| 7 | README, release check, and publishing |

Later versions added whole-chain checks and blame (0.2.0), plain text (0.3.0), and compaction, repair, integrations, and trust labels (0.4.0). See [CHANGELOG.md](CHANGELOG.md).

## How it was tested

- **224 automated tests**, run on Python 3.11 to 3.14 on Linux and on Windows for every push.
- **Mutation testing:** small bugs were planted in the code on purpose to check that the tests catch them. Bugs that slipped through got new tests.
- **Golden test:** the full report for the example trace must match a saved copy character for character.
- **Accuracy:** measured on a hand-labeled benchmark ([BENCHMARK.md](BENCHMARK.md)) and four third-party datasets ([EVALUATION.md](EVALUATION.md)), including where it does badly.
- **README check:** every command in the README was run against the installed package and its output compared exactly.

## Result

- Published on PyPI as **orthix 0.4.0**: `pip install orthix`
- Public repo with tagged releases: https://github.com/Dhruvvv13/orthix

## Limitations

It compares text rather than understanding it: paraphrases ("3+ sources" vs "three references") can be missed, numbers written as words aren't detected, and evidence is checked for presence, not truth. There is no false-alarm rate yet for rewording by real agents.
