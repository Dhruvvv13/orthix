# orthix: Project Guide

**What this document is:** the complete story of orthix in one place. It covers what problem it solves, how it works, what was built in each phase and *why*, every major decision and the alternatives that were rejected, how it was tested, what went wrong along the way, and what's left. Read it top to bottom once, and you should be able to explain any part of the project, line by line if needed.

**Status (2026-12-23):** v0.1.0 is the first release, v0.2.0 checks whole chains ([§17](#17-version-02-checking-whole-chains)), v0.3.0 adds plain-text handoffs, and v0.4.0 (not released yet) closes the main weakness as an opt-in check and adds repair, framework hooks, and trust labels ([§18](#18-version-04-closing-the-blind-spot)). 224 tests pass. Sections 1 to 16 tell the v0.1 story, which is still how the wire check works. §17 adds what v0.2 changed. The user-facing [README.md](README.md) is the short introduction; this guide is the long one.

---

## Contents

1. [The problem](#1-the-problem)
2. [What orthix is, and what it is not](#2-what-orthix-is-and-what-it-is-not)
3. [Try it yourself in five minutes](#3-try-it-yourself-in-five-minutes)
4. [How it works, end to end](#4-how-it-works-end-to-end)
5. [The ten finding kinds](#5-the-ten-finding-kinds)
6. [A full walk-through of the example](#6-a-full-walk-through-of-the-example)
7. [Code map: every file and its job](#7-code-map-every-file-and-its-job)
8. [The journey: what was built in each phase, and why](#8-the-journey-what-was-built-in-each-phase-and-why)
9. [Key design decisions and trade-offs](#9-key-design-decisions-and-trade-offs)
10. [How quality was checked](#10-how-quality-was-checked)
11. [Problems found along the way](#11-problems-found-along-the-way)
12. [Known limitations](#12-known-limitations)
13. [What comes next](#13-what-comes-next)
14. [Questions you may be asked (viva preparation)](#14-questions-you-may-be-asked-viva-preparation)
15. [Glossary](#15-glossary)
16. [Where to read more](#16-where-to-read-more)
17. [Version 0.2: checking whole chains](#17-version-02-checking-whole-chains)
18. [Version 0.4: closing the blind spot](#18-version-04-closing-the-blind-spot)

---

## 1. The problem

Modern AI applications are often built as **multi-agent systems**: several AI agents, each with one job, passing work along a chain.

```
planner ──► researcher ──► writer ──► reviewer ──► publisher
```

Every arrow is a **handoff**: one agent sends instructions, values, and task status to the next. Each handoff is a lossy copy. An agent summarizes, rephrases, or drops what it was given, and a program that formats messages between agents can do the same. Three kinds of error are common:

| Error | Example |
| --- | --- |
| An instruction is dropped or flipped | "Do not email the customer" arrives as "Email the customer" |
| A number changes | A budget of 500 arrives as 50; "at least 3 sources" becomes "2 sources" |
| A claim has no support | A task arrives marked `done`, with no evidence it was done |

**Why these are hard to catch:** none of them causes a crash. The receiving agent is capable, so it carries on fluently with the wrong information. The mistake surfaces much later as a wrong final answer, far from where it happened, and is usually blamed on the wrong agent. Reading logs by hand doesn't scale, and nobody re-checks every handoff after every prompt change.

**The idea behind orthix:** treat each handoff like an interface between two services, where what went in must be provably what came out. Then check it mechanically, so the check can run on every change, the way unit tests do.

---

## 2. What orthix is, and what it is not

**orthix is** a Python library and command-line tool. You give it a **trace**, a JSON file recording what was sent and what was received at each handoff in one run. It compares the two sides and reports every difference as a **finding** with a kind, a severity, and a plain-language message.

```
$ orthix examples/trace.json
orthix: run market-report-42 | 4 handoffs | 10 findings (7 error, 2 warning, 1 info)

h1  planner -> researcher
  error    polarity_flip      "Do not email the customer" -> "Email the customer"
  ...
```

Its exit code makes it usable as a test in CI (continuous integration): `0` means clean, `1` means problems were found, and `2` means the input was invalid.

| orthix is | orthix is not |
| --- | --- |
| A checker that runs *after* a run, on a recorded trace | An agent framework, router, or orchestrator |
| Deterministic: the same trace always gives the same output | An AI model. It uses no LLM and makes no network calls |
| Zero runtime dependencies (Python standard library only) | A judge of truth. It checks that evidence is *present*, not that it is *correct* |
| Usable from the command line, from CI, and from Python tests | A live guard that blocks agents while they run |

These boundaries are deliberate. They come from the project's planning decisions: structured JSON input, post-hoc checking, standard library only.

---

## 3. Try it yourself in five minutes

You need Python 3.11 or newer and git.

```bash
# 1. Get the code
git clone https://github.com/Dhruvvv13/orthix.git
cd orthix

# 2. Create a virtual environment (an isolated Python just for this project)
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate

# 3. Install orthix in editable mode (code edits take effect without reinstalling)
pip install -e .

# 4. Run it on the example trace
orthix examples/trace.json
orthix examples/trace.json --json          # machine-readable output
orthix examples/trace.json --fail-on warning --ignore added_value
orthix blame examples/trace.json            # where each fact first went wrong
echo $?                                     # Windows PowerShell: $LASTEXITCODE

# 5. Run the whole test suite (224 tests, about ten seconds)
python -m unittest discover -s tests -v
```

Use it from Python, for example inside your own tests:

```python
from orthix import load_trace, check_trace

findings = check_trace(load_trace("examples/trace.json"))
for f in findings:
    print(f.handoff_id, f.severity, f.kind, f.message)

errors = [f for f in findings if f.severity == "error"]
assert len(errors) == 10  # 7 on the wire, 3 inside agents
```

Try breaking a trace on purpose. Delete a comma in `examples/trace.json`, or change the first task in handoff `h3` from `"status": "done"` to `"status": "finished"`, and run it again. The error message names the exact place:

```
orthix: error: examples/trace.json: handoffs[2].sent.tasks[0].status: "finished" is not one of pending, in_progress, done, failed
```

---

## 4. How it works, end to end

```
 trace.json (bytes)
      │
      ▼
 ┌──────────────── model.py: the trust boundary ────────────────┐
 │ decode UTF-8 (BOM allowed) → json.loads → parse_trace         │
 │ every field validated; any problem → TraceError with its path │
 └───────────────────────────────┬───────────────────────────────┘
                                 ▼
                    Trace (frozen dataclasses)
                                 │
                                 ▼
 ┌──────────────── check.py: one handoff at a time ─────────────┐
 │ instructions: skeleton → match → polarity / numbers / lost / added
 │ values:       key by key   → missing / changed / added        │
 │ tasks:        by task id   → missing / status / done-no-evidence
 └───────────────────────────────┬───────────────────────────────┘
                                 ▼
                list[Finding]  (fixed, reproducible order)
                                 │
                                 ▼
 ┌──────────────── cli.py: the only part that does I/O ─────────┐
 │ --ignore filter → text or JSON report → exit code 0 / 1 / 2   │
 └───────────────────────────────────────────────────────────────┘
```

### Step 1: Loading and validating (the trust boundary)

`load_trace` reads the file as bytes, decodes it as UTF-8 (accepting the byte order mark Windows PowerShell adds), and parses the JSON. `parse_trace` then checks **every field**: types, required fields, unknown fields, unique ids, allowed status values, and more. If anything is wrong, it raises a `TraceError` naming the exact location, for example `handoffs[0].sent.values.budget_usd: null is not allowed`.

Validating everything in one place means the checking rules never have to defend against bad data.

### Step 2: Understanding instruction text

Instructions are free text, so orthix reduces each one to comparable parts using three small functions in `extract.py`:

```
"Do not spend more than $500"
   ├── skeleton()   → "spend more than $#"   what the instruction is ABOUT
   ├── is_negated() → True                   whether it says DO or DON'T
   └── numbers()    → [500.0]                the numbers in it
```

The **skeleton** is the key idea. It removes negation words and replaces numbers with `#`. "Do not spend more than $500" and "Spend more than $50" have the *same skeleton*, so orthix knows they are the same instruction, and can then say precisely what changed: the polarity flipped *and* the number changed.

### Step 3: Matching instructions

Each sent instruction is paired with at most one received instruction:

1. **Exact skeleton matches first.** This is instant, and in a faithful handoff almost everything pairs here.
2. **Similarity score for the rest.** Python's `difflib.SequenceMatcher` gives a score from 0 to 1. A cheap upper-bound check skips pairs that can't reach the threshold (default `0.8`).
3. **Greedy one-to-one assignment.** Take the highest-scoring pair, then the next, never reusing an instruction. Ties go to the earlier instruction, so results are reproducible.

Anything left unpaired on the sent side was **lost**; anything left on the received side was **added**.

### Step 4: Running the rules

Ten rules run in a fixed order: four for instructions, three for values, three for tasks (see §5). Each produces findings with a kind, a severity, a message, and structured detail.

### Step 5: Reporting

The CLI drops any kinds listed with `--ignore`, prints a text or JSON report, and picks the exit code: `1` if any finding is at or above the `--fail-on` severity (default `error`), otherwise `0`.

---

## 5. The ten finding kinds

| Kind | Severity | Fires when | Example from `examples/trace.json` |
| --- | --- | --- | --- |
| `lost_instruction` | error | A sent instruction has no match | "Only use sources published after 2023" disappears |
| `polarity_flip` | error | A matched pair: one side negated, the other not | "Do not email the customer" → "Email the customer" |
| `number_changed` | error | A matched pair with different numbers | "Cite at least 3 sources" → "…2 sources" |
| `added_instruction` | warning | A received instruction nobody sent | "Include a pricing table" |
| `missing_value` | error | A named value was sent but not received | `deadline` vanishes |
| `changed_value` | error | A named value differs | `budget_usd: 500 -> 50` |
| `added_value` | info | A named value was received but not sent | `tone: "casual"` |
| `missing_task` | error | A sent task id is absent on the received side | task `t3` "Check the figures" |
| `status_changed` | warning | A task's status differs between the two sides | task `t2`: `in_progress -> done` |
| `unsupported_done` | error | A received task is `done` with no evidence | task `t2` "Draft the summary" |

**Why the severities differ:** an `error` is information that was certainly lost or corrupted. A `warning` might be legitimate (a receiver may add its own instruction, or a task may really have progressed). `info` is almost always harmless (extra context), but it's still worth seeing.

---

## 6. A full walk-through of the example

`examples/trace.json` is a four-handoff market-report pipeline. It was designed to show every finding kind exactly once on the wire, plus one handoff whose wire must come out clean. Below is the **wire view** (`orthix examples/trace.json --wire-only`, identical to v0.1's report), then why each line appears. The five extra findings v0.2 reports *inside* agents are explained in §17.2.

```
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
```

**h1, planner → researcher (instructions):**
- "Do not email the customer" and "Email the customer" both have the skeleton `email the customer`, so they pair exactly. One is negated and one isn't, which gives `polarity_flip`.
- "Cite at least 3 sources" and "Cite at least 2 sources" both have the skeleton `cite at least # sources`, so they pair. The numbers `[3]` and `[2]` differ, which gives `number_changed`.
- "Only use sources published after 2023" pairs with nothing above 0.8, so it is lost. The report names the closest candidate and its score (0.35), so you can see it wasn't a near miss.
- "Include a pricing table" was received but never sent, which gives `added_instruction`.

**h2, researcher → writer (values):** `deadline` is missing, `budget_usd` went from 500 to 50, and `tone` appeared from nowhere. The instruction "Keep the report under 800 words" vs "Keep the report under 800 words." matches exactly, because normalization strips the trailing period, so it produces nothing.

**h3, writer → reviewer (tasks):** `t1` is identical on both sides and has evidence, so it's fine. `t2` changed status, and on the received side it is `done` with empty evidence: two findings. `t3` is gone.

**h4, reviewer → publisher: clean, on purpose.** It's the most interesting handoff because nothing fires. It contains every *near miss* the tool must tolerate:

| Sent | Received | Why it's not a finding |
| --- | --- | --- |
| "Don't publish before Friday" | "Do not publish before Friday." | Contractions are expanded and trailing punctuation is stripped before comparing |
| `"budget_usd": 500` | `"budget_usd": 500.0` | Numbers compare as numbers |
| `"approved": true` | `"approved": true` | Booleans compare as booleans (`true` is *not* equal to `1`) |
| Task `t1` done, evidence `prices.csv` | Same | Done *with* evidence is supported |

A checker that flags harmless rewording is a checker people turn off. `h4` makes sure false alarms are tested too.

---

## 7. Code map: every file and its job

```
orthix/
├── src/orthix/                 the package (690 lines in total)
│   ├── __init__.py      16     public API and __version__
│   ├── __main__.py       7     makes "python -m orthix" work
│   ├── extract.py       65     text helpers: normalize, numbers, is_negated, skeleton
│   ├── model.py        274     data types + parsing/validation (the trust boundary)
│   ├── check.py        192     matching + the ten rules + check_trace
│   └── cli.py          136     command line: arguments, reports, exit codes
├── tests/                      99 tests (959 lines)
│   ├── test_extract.py   8 tests   text helpers, about 50 table-driven cases
│   ├── test_check.py    39 tests   every rule fires / near-miss stays quiet, matcher edge cases
│   ├── test_model.py    23 tests   40 invalid-trace cases, loading, encodings
│   └── test_cli.py      29 tests   every flag, every exit code, golden test, encoding
├── examples/
│   ├── trace.json              the example trace (every kind once + one clean handoff)
│   └── trace.expected.txt      its exact expected report (golden file)
├── .github/workflows/ci.yml    CI: 6 jobs on every push
├── pyproject.toml              packaging: name, version source, console script, no dependencies
└── *.md                        design documents (see §16)
```

**The dependency rule:** the modules import each other in one direction only.

```
cli.py ──► check.py ──► extract.py
   │           │
   └──────────►└──► model.py
```

- `extract.py` and `model.py` import nothing from orthix.
- `load_trace` (in `model.py`) is the only function that opens a file.
- `cli.py` is the only module that touches the command line, stdin, stdout, stderr, or exit codes.

Because of this, every rule is a **pure function**: data in, findings out, no files and no printing. That makes it easy to test with small in-memory examples.

---

## 8. The journey: what was built in each phase, and why

### Before Phase 1: from prototype to blueprint

The first version of orthix was a quick prototype: one flat package that pulled facts (amounts, dates, quantities) out of **free text** with regular expressions and compared them across steps. It worked on a hand-written example, but free-text extraction is guesswork: any wording the regexes didn't anticipate was silently missed.

The project was then restarted from a written blueprint, then narrower design documents (including `ARCHITECTURE.md`, `API_DESIGN.md`, and `DATABASE_SCHEMA.md`). The key decision: **traces are structured JSON** (instructions, values, and tasks as separate fields). Structure turns guessing into checking. The roadmap split v0.1.0 into seven phases, and **each phase stops for approval** before the next begins.

### Phase 1: Skeleton and packaging

**Goal:** an installable package with a working, empty command.

**Built:** `pyproject.toml`, the `src/orthix/` package with `__version__`, `__main__.py`, a `cli.py` that only supports `--version`, two smoke tests, CI, a license (MIT), and `.gitignore`.

**Why start with nothing but packaging?** Packaging problems, such as a file missing from the installed package or a broken console script, are invisible on the developer's own machine and fatal for users. Getting `pip install` → `orthix --version` right first means every later phase is tested *as installed*. The `src/` layout enforces that: tests can only import orthix if it has really been installed.

**Why a smoke test at all?** `python -m unittest` exits with code 5 when it finds no tests, which would make CI fail on an empty project.

### Phase 2: Text helpers (`extract.py`)

**Goal:** reliable building blocks for comparing instruction text.

**Built:** `normalize` (lowercase, straighten curly quotes, expand contractions, strip trailing punctuation), `numbers` (finds `$1,200`, `1.2k`, `-3`, `5-10` as a range, and more), `is_negated` (an odd number of negation words), and `skeleton`.

**Key decisions:**
- **`Decimal` for number scaling,** because `1.005 × 1000` in floating point is `1004.9999999999999`. A report must never invent a change that didn't happen.
- **`do not` counts as one negation phrase,** so "Do not email" and "Email" share the skeleton `email`.
- **Known shortcuts are labeled, not hidden.** For example, `5m` reads as 5 million even when it means 5 minutes. Each shortcut has a `ponytail:` comment explaining its limit and upgrade path, and a test that pins its current behavior.

### Phase 3: The rules (`check_handoff`)

**Goal:** all ten rules for a single handoff.

**Built:** the data types in `model.py` (`Trace`, `Handoff`, `Payload`, `Task`, `Finding`, as frozen dataclasses), the instruction matcher, the closest-candidate search for lost instructions, and the ten rules in a fixed order.

**Key decisions:**
- **Frozen dataclasses:** findings describe what the trace contained, so nothing may modify the trace afterwards.
- **Greedy matching with index tie-breaks:** simple to explain, and the output is identical on every run.
- **Booleans are not numbers:** in Python `True == 1`, but `"approved": true` becoming `1` is a real change, so it's special-cased.

**The performance finding.** The design estimated that the worst case (100 handoffs, 20 instructions per side, none matching) would take under 2 seconds. Measurement showed about **10 seconds**, because one similarity comparison costs 110 to 580 µs, not the estimated 40 µs. One real inefficiency was fixed: the closest-candidate search was repeating comparisons already done, which roughly halved the worst case. After that, three options were weighed:

1. Accept it and restate the target.
2. Switch to word-level comparison: about 16× faster, but it changes every score and the meaning of the 0.8 threshold.
3. Add a faster prefilter, which helps only some cases.

**Option 1 was chosen.** Real handoffs are mostly faithful, and those take about 0.1 seconds. Changing the matcher would mean re-tuning the threshold by guesswork, before there's labeled data to tune it against. The decision and the numbers are recorded in ARCHITECTURE §7.

### Phase 4: Loading and validation (the trust boundary)

**Goal:** malformed input must never reach the rules.

**Built:** `TraceError`, `parse_trace` (validates every field in DATABASE_SCHEMA §1), `load_trace` (bytes → UTF-8 with optional BOM → JSON → validation), and `check_trace`.

**Key decisions:**
- **Unknown fields are rejected.** A typo such as `"instruction"` instead of `"instructions"` would otherwise be ignored, the payload would look empty, and orthix would report "no findings": a false all-clear, the worst outcome a checker can have.
- **Error messages carry a path** (`handoffs[1].id: duplicate id "h1"`), so a broken trace can be fixed in seconds.
- **Three protections beyond the written schema,** each closing a silent hole in Python's `json` module: `NaN`/`Infinity` are rejected (`NaN != NaN` would report an unchanged value as changed); duplicate keys are rejected (`json` silently keeps the last); empty evidence strings are rejected (`[""]` would count as proof).

### Phase 5: The command line (`cli.py`)

**Goal:** the complete command-line contract from API_DESIGN §2.

**Built:** multiple trace files, `-` for stdin, `--json` (JSON Lines), `--fail-on`, `--threshold`, `--ignore`, the text report, the error format, and exit codes 0/1/2.

**Key decisions:**
- **Load every trace before printing anything.** If the third of three files is broken, only the error is printed. Half a report followed by an error is easy to misread in a CI log.
- **Reports go to stdout, errors to stderr,** so `orthix ... --json > report.jsonl` never writes an error into the JSON file.
- **Never crash on encoding.** On Windows, redirected output uses an old code page that can't encode characters like the rupee sign. Printing one would crash halfway through a report. The text report now escapes such characters (`₹`), and the JSON output is always plain ASCII, which loses nothing.

### Phase 6: The example and the golden test

**Goal:** documentation that is tested.

**Built:** `examples/trace.json` (every finding kind once, plus the clean `h4` full of near misses), `examples/trace.expected.txt` (the exact report), and a **golden test** that compares the tool's output with that file character for character.

**Why:** the README will show this same example, so if the code's output ever changes, the test fails and the documentation must be updated deliberately. As a check, each of the ten message templates was altered one at a time; the golden test failed every time.

---

## 9. Key design decisions and trade-offs

| Decision | Chosen | Rejected alternative | Why |
| --- | --- | --- | --- |
| Dependencies | Python standard library only | Pydantic, jsonschema, Click, rapidfuzz | A CI tool should install in seconds and never conflict with a user's own packages |
| Input | Structured JSON | Extracting facts from free text (the prototype) | Structure makes checks exact instead of guesses |
| Similarity | `difflib` on skeletons | Embeddings or an LLM | Deterministic, explainable, offline. Semantic matching is planned once labeled data shows it's needed |
| Matching | Exact first, then greedy one-to-one | Optimal (Hungarian) assignment | Far less code, rarely different on short lists, easy to explain |
| Data model | Frozen dataclasses | Plain dicts | Typos become errors, and records can't be edited after checking |
| Validation | Strict: unknown fields and odd values rejected | Lenient parsing | A silently ignored typo produces a false "all clear" |
| Severity names | Plain strings (`"error"`) | Python `Enum` | Serialize to JSON as-is; nothing to gain from a new type |
| Tests | `unittest` (built in) | pytest | Nothing extra to install; pytest still runs these tests |
| Output | Deterministic order, golden-tested | Whatever order is convenient | The same input gives byte-identical output, so diffs show only real changes |
| Performance target | Restated after measurement | Changing the matcher to hit a number | Real traces are fast; changing the matcher needs labeled data to tune against |

---

## 10. How quality was checked

| Check | Result |
| --- | --- |
| Unit and integration tests | **99 tests**, all passing, in under a second |
| Every finding kind | One test that fires it and one near-miss that must stay quiet |
| Validation | 40 invalid traces, each asserting the exact error path and message |
| Golden test | The full example report compared character for character |
| **Mutation testing** | Deliberate bugs inserted one at a time; the tests had to fail: Phase 2: 10 bugs; Phase 3: 16; Phase 4: 20; Phase 5: 20; Phase 6: 10 message changes. **All 76 are now caught.** |
| Randomized equivalence | The fast closest-candidate search checked against brute force on hundreds of seeded random cases |
| CI | 6 jobs on every push: Ubuntu × Python 3.11, 3.12, 3.13, 3.14, newest; Windows × 3.12 |
| Performance | Measured worst, disjoint, and faithful cases (§8, Phase 3) |

**Why mutation testing matters:** passing tests prove only that the code does what the tests check. Mutation testing checks the *tests*: if you break the code and nothing fails, the tests have a blind spot. Across the phases, 9 bugs got past the tests at first: 1 in Phase 2, 7 in Phase 3 (6 in the first round and 1 more after the speed fix), and 1 in Phase 4. Each miss pointed to a missing test, and all were fixed.

---

## 11. Problems found along the way

These are worth knowing, because each one taught something and each is a good discussion point.

| Problem | How it showed up | Cause | Fix |
| --- | --- | --- | --- |
| Float rounding | Mutation testing in Phase 2 | `1.005 × 1000` gives `1004.999…` in floating point | `Decimal` arithmetic, and a test that uses `1.005k` |
| Weak matcher tests | 6 of 13 bugs survived in Phase 3 | Tie-breaking and edge cases were untested | One targeted test per survivor |
| "22 failing tests" that weren't real | Phase 3 | Python reused stale cached bytecode (`.pyc`): a same-length edit restored within the same second keeps the same timestamp | Run mutation tests with `PYTHONDONTWRITEBYTECODE=1` |
| Worst-case speed | Phase 3 measurement | `difflib` is slower than estimated on longer instructions | Removed duplicated work; documented the trade-off |
| CI red on Python 3.14 (Linux only) | After the Phase 4 push | With Linux's larger stack, 3.14 parses deeply nested JSON that 3.12 can't; the test expected one specific error | The test now requires only a clean error; the recursion branch is tested with a mock |
| Crash when output is redirected on Windows | Designed for in Phase 5 | The legacy code page can't encode some characters | Escape unencodable characters; ASCII-only JSON |
| CI warnings about Node 20 | GitHub Actions log | Old versions of the checkout and setup-python actions | Bumped both to v7 |

---

## 12. Known limitations

orthix is honest about what it can't do. Each limitation is documented, pinned by a test, and, since v0.2, measured in [BENCHMARK.md](BENCHMARK.md).

- **Similar-looking substitutions are often silent.** "Notify the sales team" -> "Notify the legal team" pairs as the same instruction, and within a pair only negation and numbers are compared. Measured: 9 of 13 are missed at the default threshold. The opt-in `--check terms` (v0.4) reports them, at a cost measured in [§18](#18-version-04-closing-the-blind-spot).
- **Heavy paraphrases raise false alarms.** Passive voice, reordering, and synonyms fall below the threshold and are reported as lost plus added. Measured: 12 of 32 harmless rewordings.
- **Number words aren't numbers.** "five" is not read as 5.
- **Negation is counted, not parsed.** Scope words like "unless" and "except" aren't understood.
- **`5m` reads as 5 million.** It's harmless when both sides say `5m`, since only *changes* are reported.
- **Evidence is checked for presence, not truth.** orthix can't tell whether `prices.csv` really contains prices.
- **One parent per handoff.** An agent that merges two subagents' results is compared with only one of them.
- **Worst-case speed:** about 10 s for 100 adversarial handoffs (§8, Phase 3).

---

## 13. What comes next

v0.1's later-phase plan was partly delivered in v0.2: L2 (the `Recorder`) and L8 (whole-chain checks) are done, and L4's labeled golden set now exists. The content-word check and the framework hooks below were delivered in v0.4 (§18). Still open:

| Step | Why |
| --- | --- |
| Label real handoffs by hand | Every number so far comes from written, templated, or planted changes. A false-alarm rate on real agent rewording is what decides whether `--check terms` can become a default. |
| An optional semantic matcher (L4) | Comparing words can't tell a synonym from a swap. On hard paraphrases it fails (EVALUATION §3), and that data is the test a semantic matcher has to pass. |
| An optional LLM judge as a *comparison*, not a dependency | Measure a model against the same labeled set, to know where rules suffice and where they don't. It stays opt-in, because of determinism and privacy. |
| Multiple parents (fan-in) | Only if real traces need it. |

---

## 14. Questions you may be asked (viva preparation)

**Why not just compare the two texts with a diff?**
Agents legitimately rephrase, so a text diff is mostly noise. orthix compares *meaning-bearing parts*: whether an instruction is negated, what numbers it contains, which values and tasks exist. It ignores wording changes around them.

**Why not use an LLM to compare handoffs?**
Three reasons: determinism (the same input must give the same answer, or a CI check is flaky), explainability (every finding says exactly what changed), and privacy (traces can contain customer data, and orthix never sends anything anywhere). An LLM option is planned as an opt-in extra, to be measured against the rule-based checker.

**What is a skeleton, and why does it matter?**
The instruction with negation words removed and numbers replaced by `#`. It lets orthix recognize "Do not spend more than $500" and "Spend more than $50" as the *same* instruction, and then report the precise change (polarity flip plus number change) instead of a vague "lost one, added one".

**How do you know the tests are good?**
Mutation testing: 76 deliberate bugs, all caught. Plus a golden test for the whole output, randomized checks against brute force, and CI on Python 3.11 to 3.14 across two operating systems.

**What happens with a malformed trace?**
It's rejected before any check runs, with exit code 2 and a message naming the exact field. Unknown fields are rejected too, because an ignored typo would produce a false "no findings".

**Why zero dependencies?**
orthix is meant to run inside other people's CI. Every dependency is a possible version conflict, a slower install, and a supply-chain risk. The standard library covers everything v1 needs.

**What was the hardest problem?**
Performance and matching are tied together. Making matching faster (word-level comparison) changes what counts as a match. The project measured the trade-off, fixed the real inefficiency, and deferred the bigger change until there's labeled data to tune it against, rather than changing behavior to hit a number.

**Is the greedy matcher optimal?**
Not always. An optimal assignment maximizes the total score. Greedy takes the best pair first, which almost always gives the same result for short instruction lists, is much simpler, and is easy to explain in a report.

**How would you scale this to a team?**
That path is designed in advance: SQLite history (L3), an HTTP service and dashboard (L5 to L6), all reusing the same `check_trace` and `Finding.to_dict()`. Each step is gated by a real need.

**v0.1 checked each handoff. Why wasn't that enough?** (v0.2)
The research behind v0.2 found that the most common failure is an agent dropping context when it writes the brief for the next agent: Anthropic's and Cognition's write-ups describe it, and MAST categorizes it. That happens *inside* an agent, between receiving and sending, and v0.1 never compared those two. On v0.1's own example trace, the researcher passed on none of its three instructions, and v0.1 reported nothing.

**How do you avoid flagging every instruction an agent legitimately uses up?** (v0.2)
Dropping inside an agent is a warning by default, and an error only for facts the trace marks as `carry` (they must reach the end). Additions and status changes inside an agent aren't checked at all, because writing instructions and doing tasks is the agent's job.

**How do you know `blame` names the right step?** (v0.2)
Three ways: (1) a randomized test plants one corruption at a known step in 300 random chains of 2 to 8 agents, including fan-out, and blame must name exactly that step; (2) another randomized test checks that every blame event is also a finding at the same place, on 300 messy traces, since both use the same matcher; (3) the benchmark measures it with realistic rewording noise: 74% at the default threshold.

**What is the weakest part of orthix?** (v0.2)
Similar-looking substitutions: "sales team" -> "legal team" pairs as the same instruction, and nothing within a pair is compared except negation and numbers, so it's silent. The benchmark measured 9 of 13 missed. No threshold fixes it without causing false alarms, which is the measured case for semantic matching.

**Why didn't you change the default threshold when 0.6 scored better?** (v0.2)
It scored better only on rewording. On substitutions it missed every case. And changing a default on 70 pairs I wrote myself would be tuning to the test. The benchmark is committed so the decision can be revisited with more data.

**What would you do differently?**
Measure the performance assumption earlier (it was off by 3 to 15 times), and decide on labeled evaluation data from the start, since it would allow tuning the threshold and comparing matchers.

---

## 15. Glossary

| Term | Meaning |
| --- | --- |
| Agent | An AI component with one job (planning, researching, writing, and so on) |
| Handoff | One agent passing work to the next |
| Trace | A JSON record of every handoff in one run: what was sent and what was received |
| Payload | One side of a handoff: instructions, values, tasks |
| Finding | One reported difference, with kind, severity, message, and detail |
| Skeleton | An instruction with negations removed and numbers replaced by `#`, used for matching |
| Threshold | The minimum similarity (0 to 1, default 0.8) for two instructions to count as the same |
| Trust boundary | The single place where outside input is validated before the program relies on it |
| Exit code | The number a program returns to its caller: 0 for success, anything else for failure |
| CI | Continuous integration: tests that run automatically on every push |
| Golden test | A test that compares the full output with a saved, reviewed copy |
| Mutation testing | Inserting deliberate bugs to check that the tests catch them |
| Editable install | `pip install -e .`: the installed package points at your source folder |
| BOM | Byte order mark: three bytes some Windows tools put at the start of UTF-8 files |
| JSON Lines | One JSON object per line, so a file can be read one record at a time |

---

## 16. Where to read more

| Document | What's in it |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, data flow, the matching algorithm, the rule catalog |
| [API_DESIGN.md](API_DESIGN.md) | The Python API and the exact command-line contract |
| [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) | The trace and report formats, and validation rules |

**Suggested reading order** for understanding the code: this guide → `examples/trace.json` and its report → `extract.py` → `check.py` → `model.py` → `cli.py`.

---

## 17. Version 0.2: checking whole chains

### 17.1 Why

v0.1 checked the **wire**: did the receiver get what the sender sent? Reading the research on multi-agent failures showed that the bigger problem is **inside agents**: an agent receives constraints, writes a shorter brief for the next agent, and leaves some out (Anthropic, Cognition, MAST). Two more findings shaped v0.2. Checking every handoff stops errors from snowballing (58.4% -> 16.2% survival in the Hallucination Snowball study). And naming the step that caused a failure is hard (14.2% on average for the best method in Who&When).

### 17.2 What changed, on the example

```
h1 => h2  inside researcher
  error    lost_instruction   carried: "Never share raw customer data" not passed on (closest: "Email the customer" at 0.54)
h2 => h3  inside writer
  warning  lost_instruction   "Include a pricing table" not passed on (closest: "Cite at least 2 sources" at 0.30)
  error    number_changed     "Keep the report under 800 words." -> "Keep the report under 1500 words"
h3 => h4  inside reviewer
  error    changed_value      budget_usd: 50 -> 500
  info     added_value        approved: true was not in received
```

- The **researcher** dropped a carried rule: an error.
- The **writer** dropped an ordinary instruction (a warning, since agents use instructions up) and rewrote "800 words" as "1500 words" (an error: passing on a constraint changed is never the agent's job).
- The **reviewer** turned the budget of 50 back into 500 with no source: a made-up number, the snowball case.

The example's wire findings didn't change. `--wire-only` reproduces v0.1's report byte for byte.

### 17.3 How it works

| Phase | What | Key idea |
| --- | --- | --- |
| 1 | Trace format v2: `parent` | Which handoff each sender acted on. Inferred for plain pipelines. It must name an *earlier* handoff, which rules out cycles without a graph search. |
| 2 | Checks inside agents, plus `carry` | The **same** matcher and rules, run on `parent.received` vs `handoff.sent`. Only severities and skipped rules differ (ARCHITECTURE §4.4). No second engine to keep consistent. |
| 3 | `lineage()` and `orthix blame` | Follow each instruction and value through every step. The first event is the decisive one. It shares the matcher, so blame and findings provably agree. |
| 4 | `guard()` | The same comparison at run time. It raises `HandoffRejected` before the next agent acts. |
| 5 | `Recorder` | Writes valid traces from running code, validated per call, atomic, and still written when the run crashes. |
| 6 | orthix-bench | 70 labeled pairs and 500 seeded chains against text-diff baselines at four thresholds. Regenerated by one command, and checked by a test. |
| 7 | Docs and release 0.2.0 | README examples are verified byte for byte against the installed wheel. |

### 17.4 How it was checked

- 155 tests, plus the benchmark freshness test, on Python 3.12 and 3.14 locally and the full CI matrix.
- **Mutation testing, per phase:** 13 + 21 + 21 + 8 + 10 deliberate bugs in v0.2 code. Every miss on a first run (3 in Phase 2, 1 in Phase 3, 3 in Phase 5) became a new targeted test, and every re-run caught all of them.
- **Randomized tests:** planted-corruption chains and blame/findings agreement, 300 each, seeded.

### 17.5 Problems found along the way

- **A test that couldn't fail.** The first benchmark check for the low-threshold risk swapped each instruction for its most similar other instruction. The most similar distinct pair scored 0.59, below every tested threshold, so it reported 100% no matter what. Replacing it with labeled `different` pairs is what exposed the 9 silent misses.
- **A wrong assumption about orthix itself.** I expected "avoid" not to count as a negation, but `extract.py` does treat it as one. The data corrected the write-up before it was published.
- **A mislabeled benchmark pair** ("3" -> "three" sources is harmless, not a number change) was removed.
- **A commit without its docs:** a failed docs script didn't stop the commit command. Fixed with a follow-up commit. Since then, every commit is chained with `&&` so that a failure stops it.
- **Editor tools rewrote `\u20b9` escapes as literal rupee signs**, breaking the ASCII-only rule. Found by a grep and fixed.
- **A mutant wrote `run.json` into the repo.** It exposed a test looking in the wrong folder, and the stray file was deleted.


---

## 18. Version 0.4: closing the blind spot

### 18.1 The weakness, step by step

orthix read "Notify the **sales** team" -> "Notify the **legal** team" and reported nothing. It did not think sales and legal are the same. It never asked:

1. **Pairing** compares letters. The two sentences share almost all of them and score 0.86. The limit is 0.8, so they count as one instruction, slightly reworded.
2. **Checking the pair** looked for a lost "not" and for changed numbers. There was neither.

Raising the threshold does not fix this. At 0.9 most swaps are reported, but so are 78% of harmless rewordings. A letter score can't separate the two, so the pair needs one more question: *did a word that matters disappear while another one appeared?*

### 18.2 The fix

`--check terms` answers it for each pair:

| Step | "Notify the sales team" | "Notify the legal team" |
| --- | --- | --- |
| Drop function words | notify, sales, team | notify, legal, team |
| Reduce to stems | notify, sal, team | notify, legal, team |
| Words the other side lacks | sales | legal |

Both sides have one, so it is a swap: `changed_terms (sales -> legal)`. If only one side has an extra word ("please"), it is not.

### 18.3 What it gained, and what it costs

| | Default | With `--check terms` | ...and `--threshold 0.6` |
| --- | --- | --- | --- |
| Swaps reported (author's pairs) | 4 of 13 | 13 of 13 | 12 of 13 |
| False alarms on harmless rewording | 12 of 32 | 14 of 32 | 7 of 32 |

The lower threshold is only safe *because* of the check: it stops rewordings from being called lost, and the check still sees swaps inside the pairs. The limit agreed before building it was 10 points more false alarms at 0.8. It cost 6.

Then it was run on data nobody here wrote. On the PAWS paraphrase set it fails: 48% of pairs with the *same* meaning are flagged, against 50% of pairs with a different one. Those are long sentences full of synonyms and reordered names, and comparing words can't judge them. That is why the check is opt-in, and why this guide says "closed for short instructions", not "solved".

### 18.4 The other phases

| Phase | What | Decision worth knowing |
| --- | --- | --- |
| 3 | `--check qualifiers` | Words are grouped by meaning, so "unconfirmed" -> "not confirmed" is fine. The dataset's public release has no model outputs, so only recognition is measured, and that is stated. |
| 4 | `guard(repair=True)` | Restores carried facts only, word for word. Anything else would be inventing text. |
| 5 | `ClaudeHooks`, `orthix hook`, `openai_filter` | No framework is imported. Checked once against the real `openai-agents` 0.29.0 runner with a fake model, and against the `claude-agent-sdk` 0.2.204 types. Run once in a live Claude Code session (2.1.358) after release: a brief that dropped a rule was denied, the corrected one passed, and both the brief and the result were recorded. The Agent SDK route has not been run live. |
| 6 | `source`, `untrusted_instruction` | The least trusted source wins. A warning, because forwarding web content can be fine. |
| 8 | `EVALUATION.md` | Datasets are downloaded by hash, not stored, because one has no license. |

### 18.5 Problems found along the way

- **"US" was read as "us".** Text is lowercased before comparing, so the country became a pronoun and was ignored. All-capital words now keep their identity.
- **A swap of a repeated word was missed**, because words were compared as a set. Found on real agent logs. They are now counted.
- **An old bug, also found on real logs:** two sentences that differ only in a number, sent in the other order, are reported as two changed numbers. Identical instructions now pair first. This is the one change in v0.4 that can alter an existing trace's report, by removing false findings.
- **A web page that is read as rules.** `source` had to work on plain text too, since web content is never JSON. That is why `{"text": ..., "source": ...}` exists.

- **Tests that looked complete and weren't.** 28 deliberate bugs were planted in the new code, and the first version of the tests missed 8. Each miss became a test, and the re-run caught all 28.

### 18.6 Questions you may be asked

- **Does orthix understand that sales and legal are different?** No. It sees that one word was replaced by another. It would say the same about "check" and "verify".
- **Why not use embeddings or an LLM?** They would help with synonyms, but the result would no longer be the same on every run, offline, and free. The hard paraphrase set now shows what such a matcher has to beat.
- **100% on the MAST sentences: is that not suspicious?** It should be read carefully. The swaps are planted by code, with random words, and that is just what the check looks for. It shows the mechanism works on real sentence shapes, not that real swaps are always caught.
