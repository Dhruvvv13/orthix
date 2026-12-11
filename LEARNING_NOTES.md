# orthix: Learning Notes

Concepts used while building orthix, each explained with the actual code from this repo. New sections are added at the end of every phase.

---

## Phase 1: Packaging a Python project

### 1. What "installing a package" actually means

When you run `pip install orthix`, pip does three things:

1. **Builds** the project into a *wheel* (`.whl`), a zip file with a standard layout.
2. **Unpacks** the wheel into your environment's `site-packages/` folder, which is where `import` looks.
3. **Writes metadata** (name, version, dependencies, license) and creates any **console scripts**.

You can see the wheel yourself:

```
pip wheel . --no-deps -w dist
# -> dist/orthix-0.1.0.dev0-py3-none-any.whl
```

The file name reads as *name-version-pythontag-abitag-platform*. `py3-none-any` means "pure Python, any Python 3, any OS", because orthix has no compiled code.

### 2. `pyproject.toml`: one file describes the project

```toml
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"
```

pip doesn't know how to build projects itself. This table tells it: "download setuptools 77 or newer into a temporary, isolated environment, and ask it to build." setuptools is a **build-time** tool only. It isn't installed alongside orthix, so users still get zero dependencies. Version 77 is the first to support `license = "MIT"` as a plain SPDX string.

```toml
[project]
name = "orthix"
dynamic = ["version"]
requires-python = ">=3.11"
dependencies = []
```

- `requires-python` makes pip refuse to install on Python 3.10, with a clear message, instead of failing later on syntax.
- `dependencies = []` is written out on purpose. It makes "zero runtime dependencies" a visible promise rather than an accident.
- `dynamic = ["version"]` means the version isn't written here but is read from somewhere else:

```toml
[tool.setuptools.dynamic]
version = { attr = "orthix.__version__" }
```

**Single source of truth:** the version lives only in `src/orthix/__init__.py`. Packaging metadata, `orthix --version`, and the tests all read that one value, so they can never disagree.

### 3. Console scripts: how the `orthix` command exists

```toml
[project.scripts]
orthix = "orthix.cli:main"
```

On install, pip generates a small launcher (`orthix.exe` on Windows, a script on Linux) inside the environment's `Scripts/` or `bin/` folder. The launcher does the equivalent of:

```python
import sys
from orthix.cli import main
sys.exit(main())
```

That is why `main()` **returns** an integer instead of calling `sys.exit` itself. The launcher turns the return value into the process exit code, and tests can call `main()` directly and check the number without the test process exiting.

### 4. `python -m orthix` and `__main__.py`

`python -m <package>` runs the file `<package>/__main__.py`. Ours is three lines and reuses the same `main()`, so both ways of running orthix behave identically:

```python
import sys
from orthix.cli import main
sys.exit(main())
```

Why have both? `python -m orthix` works even when the `Scripts/` folder isn't on `PATH`, which is common on Windows, and it guarantees you run orthix with *that specific* Python.

### 5. The `src/` layout

```
src/orthix/__init__.py     <- the package
tests/test_cli.py          <- tests, outside the package
```

If the package sat at the repo root (`orthix/`), running tests from the root would import the **local folder**, not the installed package. Then a packaging mistake, such as a file not included in the wheel, would go unnoticed, because tests would pass on your machine and fail for users. With `src/`, the only way to import `orthix` is to install it. Hence the rule: always `pip install -e .` first.

**Editable install (`-e`):** instead of copying files into `site-packages`, pip installs a pointer back to `src/`. Edits to the code take effect immediately, with no reinstall. You only reinstall when `pyproject.toml` changes (a new console script, for example).

### 6. `argparse` and the `version` action

```python
parser.add_argument("--version", action="version", version=f"orthix {__version__}")
parser.parse_args(argv)
```

`action="version"` is a built-in behavior: print the string to stdout and **raise `SystemExit(0)`**. argparse also adds `--help` for free. That exception is why the test is written like this:

```python
with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
    main(["--version"])
self.assertEqual(cm.exception.code, 0)
```

- `redirect_stdout` captures what would have been printed into a `StringIO`, so the test can compare it.
- `assertRaises(SystemExit)` catches the exit so the test runner keeps running, and `cm.exception.code` gives the exit code.

`main(argv=None)` uses a common pattern: `None` makes argparse read the real command line (`sys.argv[1:]`), while tests pass a list such as `["--version"]`.

### 7. Exit codes

A process returns a small integer to whoever started it. `0` means success, and anything else means failure. CI systems, shells (`&&`, `||`), and `subprocess` all read it. orthix's contract (from API_DESIGN) is `0` for clean, `1` for findings, and `2` for bad input. Phase 1 only produces `0`.

A real example of why exit codes matter: `python -m unittest` **exits 5 when it finds no tests**. We checked this while finalizing the blueprint. If Phase 1 had zero tests, CI would go red even though nothing is broken, which is why this phase ships a smoke test.

### 8. Two kinds of test in `test_cli.py`

| Test | How it runs | What it proves |
| --- | --- | --- |
| `test_version_flag_prints_version_and_exits_0` | Calls `main()` in the same process | The CLI logic works. Fast and easy to debug. |
| `test_python_dash_m_runs_installed_package` | Starts a new process: `sys.executable -m orthix` | The package is really installed and `__main__.py` works, the way a user would run it. |

`sys.executable` is the path of the Python running the tests. Using it (instead of the bare word `python`) guarantees the subprocess uses the same venv.

### 9. CI with GitHub Actions

`.github/workflows/ci.yml` runs on every push and pull request. A **matrix** builds the same job once per combination:

```yaml
matrix:
  os: [ubuntu-latest]
  python: ["3.11", "3.12", "3.13", "3.14", "3.x"]
  include:
    - os: windows-latest
      python: "3.12"
```

That gives five Ubuntu jobs plus one Windows job. `"3.x"` means "newest stable", so a new Python release gets tested automatically. `fail-fast: false` lets every job finish even if one fails, so you see *all* the broken versions at once. Each job runs the same three steps a developer runs by hand: install, run `orthix --version`, run the tests.

### How the pieces fit together

```
pyproject.toml ── tells pip ──> setuptools builds the wheel
       │                              │
       │ version = attr               ├─ installs src/orthix into site-packages (editable: a pointer)
       ▼                              └─ creates the "orthix" launcher ──> orthix.cli:main
src/orthix/__init__.py (__version__)                                         ▲
       ▲                                       python -m orthix ──> __main__.py ┘
       └──── cli.py reads it for --version
tests/test_cli.py ── checks both entry points ── run by CI on every push
```

---

## Phase 2: Text primitives (`extract.py`)

### 1. Pure functions, and why this module has them

A **pure function** depends only on its arguments and only produces a return value. It reads no files, keeps no global state, and prints nothing. All four functions in `extract.py` are pure:

```python
>>> skeleton("Do not spend more than $500")
'spend more than $#'
```

Because the same input always gives the same output, a test is a single line: input, expected output. That's also why the architecture says `extract.py` imports nothing from orthix. It's the bottom layer, so `check.py` builds on it and nothing it does can break when other modules change.

### 2. Normalization: one canonical form

Agents write the same instruction in many surface forms: `"Don't email."`, `"don’t email"` (curly apostrophe), `"DON'T  EMAIL"`. Comparing raw strings would treat these as different. `normalize` maps them all to `"do not email"`.

**Order matters.** Each step depends on the one before it:

```
"Don’t email."
  1. straighten quotes   -> "Don't email."     (otherwise step 3 can't see the apostrophe)
  2. lowercase           -> "don't email."
  3. irregular contractions first: won't/can't/shan't
  4. generic  n't -> " not"  -> "do not email."
  5. collapse whitespace
  6. strip trailing .!?;:, -> "do not email"
```

Why irregular contractions go first: the generic rule on `"won't"` gives `"wo not"`. Handling `won't` → `will not` first avoids that. This is a common pattern: **special cases before the general rule.**

Curly quotes are found with `str.translate`, a single pass over the string using a table built by `str.maketrans`. It's faster and shorter than four `.replace()` calls.

### 3. Regular expressions, read piece by piece

The number pattern looks dense. Here it is one piece at a time:

```python
_NUMBER_RE = re.compile(
    r"(?:(?<!\w)-)?\d+(?:,\d{3}(?!\d))*(?:\.\d+)?(?:[km](?![a-z]))?",
    re.ASCII | re.IGNORECASE,
)
```

| Piece | Meaning | Why we need it |
| --- | --- | --- |
| `r"..."` | Raw string: backslashes are kept literally | Otherwise Python would interpret `\d` itself before `re` sees it |
| `(?:...)` | Group **without capturing** | Groups parts for `?` or `*`. Non-capturing keeps `findall` returning whole matches, not group pieces. |
| `(?<!\w)-` | A `-` **not preceded** by a letter or digit (negative lookbehind) | `"-3"` is minus three, but in `"5-10"` the `-` follows `5`, so it's a range |
| `\d+` | One or more digits | The integer part |
| `(?:,\d{3}(?!\d))*` | Zero or more groups of comma + exactly 3 digits, **not followed** by another digit (negative lookahead) | `"1,200"` is 1200, but `"1,2"` and `"1,2345"` are not thousands groups |
| `(?:\.\d+)?` | Optional decimal part | `"3.50"` |
| `(?:[km](?![a-z]))?` | Optional `k` or `m`, not followed by a letter | `"1.2k"` is 1200, but `"5km"` is just 5 |
| `re.IGNORECASE` | Case-insensitive | `"1.2K"` works too |
| `re.ASCII` | `\d` and `\w` mean ASCII only | Without it, `\d` also matches digits from other scripts (such as Arabic-Indic numerals), which `Decimal` would then have to parse |

**Lookarounds** (`(?<!...)`, `(?!...)`) check what's next to a match without including it in the match. That's how we decide "is this `-` a minus sign?" without swallowing the character before it.

The negation pattern shows **alternation order**:

```python
_NEGATION_RE = re.compile(r"\b(?:(?:do|does|did)\s+not|not|no|never|...)\b")
```

`|` tries alternatives left to right and takes the first that matches. `do not` must come before `not`; otherwise `not` would match alone and leave `do` behind. `\b` is a **word boundary**, so `not` doesn't match inside `"Notify"` or `"cannot"`. A test pins that: `is_negated("Notify the team")` is `False`.

Two ways we use a compiled pattern:
- `findall(s)` returns every match, which is how `numbers` and `is_negated` count.
- `sub(repl, s)` replaces every match, which is how `skeleton` puts `#` in place of each number.

### 4. Why `Decimal` and not `float`

Floats are binary fractions, and most decimal numbers can't be stored exactly:

```python
>>> float("1.005") * 1000
1004.9999999999999
>>> from decimal import Decimal
>>> float(Decimal("1.005") * 1000)
1005.0
```

`Decimal("1.005")` is built from the **string**, so it holds exactly 1.005, and multiplying by 1000 is exact. We convert to `float` only at the end. The bug would have mattered in reports: "budget: 1005 -> 1004.9999999999999" looks like a change that never happened. (Our first test example, `1.1m`, happens to come out exact in float. The mutation check below caught that, and the test now uses `1.005k`.)

### 5. The skeleton idea

The key design idea in orthix is **separating what an instruction is about from what it says.**

```
"Do not spend more than $500"  --skeleton-->  "spend more than $#"
"Spend more than $50"          --skeleton-->  "spend more than $#"
```

Same skeleton, so Phase 3 pairs them up as the same instruction. Then `is_negated` and `numbers` compare the details: one is negated and one isn't (`polarity_flip`), and 500 vs 50 (`number_changed`). Without skeletons, a flipped instruction would look like a *different* instruction, and orthix would report a vague "lost" plus "added" instead of the precise "flipped".

Symbols and units (`$`, `%`, `km`) are kept on purpose, because "10%" and "10" are not the same instruction.

### 6. Heuristics, honestly labeled

Some rules here are deliberately simple and wrong in known cases:

| Input | Result | Why accepted for now |
| --- | --- | --- |
| `"5m"` (minutes) | 5,000,000 | Harmless when both sides say `5m`, because only *changes* are reported |
| `"v2"` | `[2.0]` | Same reason |
| `"not ... not"` | not negated | A double negative is usually positive |
| `"unless approved"` | not negated | Real scope analysis needs a parser |

Each has a `ponytail:` comment in the code (the shortcut, its limit, and when to upgrade), and a test that **pins** the current behavior, so a change to it is a deliberate decision rather than an accident.

### 7. Table-driven tests with `subTest`

```python
cases = [("$1,200", [1200.0]), ("1.2k", [1200.0]), ...]
for text, expected in cases:
    with self.subTest(text=text):
        self.assertEqual(numbers(text), expected)
```

Adding an edge case is one line. `subTest` makes each case report on its own: if two fail, you see both, labeled with their input, instead of the loop stopping at the first.

### 8. Mutation testing: checking the tests themselves

All 10 tests passed on the first run. That's good, but it doesn't prove the tests can *detect* bugs. So we broke the code deliberately, one change at a time, and checked that the tests failed:

| Mutation | Caught? |
| --- | --- |
| Remove the minus-sign lookbehind | Yes |
| Remove the `do not` phrase | Yes (3 failures) |
| Use float instead of Decimal | **No**, at first. The test used `1.1m`, which float handles exactly. Fixed with `1.005k`, and now caught. |
| Remove irregular contractions, suffix guard, comma guard, odd-count rule, quote straightening, punctuation strip, or negation removal | Yes |

A test suite is only as good as the bugs it catches. This took two minutes and found a real gap.

### 9. A practical lesson in text encoding

The first mutation script crashed with `UnicodeDecodeError: 'charmap' codec`. On Windows, `Path.read_text()` with no `encoding` uses the legacy cp1252 code page, not UTF-8. Two habits follow, and orthix applies both:
- **Always pass `encoding="utf-8"`** (or read bytes and decode yourself, which Phase 4 will do with `utf-8-sig`).
- **Keep source files ASCII.** The curly quotes are written as `\uXXXX` escapes in the code, so they're unambiguous in any editor and in code review.

### How the pieces fit together

```
instruction text
     │
     ▼
normalize ──► "do not spend more than $500"
     │
     ├── skeleton ──► "spend more than $#"   (used to PAIR instructions, Phase 3)
     ├── is_negated ─► True                  (compared within a pair -> polarity_flip)
     └── numbers ───► [500.0]                (compared within a pair -> number_changed)
```

---

## Phase 3: Matching and rules (`model.py` types, `check.py`)

### 1. Frozen dataclasses: records that can't change by accident

```python
@dataclass(frozen=True)
class Task:
    id: str
    status: str
    title: str = ""
    evidence: tuple[str, ...] = ()
```

`@dataclass` writes `__init__`, `__repr__`, and `__eq__` for you from the field list. `frozen=True` makes every instance read-only: `task.status = "done"` raises `FrozenInstanceError`. A finding is a statement about what the trace contained, so nothing downstream should be able to edit the trace after it was checked.

Three details from the real code:

- **`tuple`, not `list`,** for sequences. A frozen dataclass stops you reassigning `task.evidence`, but a list inside it could still be changed in place with `.append()`. A tuple can't be.
- **`field(default_factory=Payload)`,** not `= Payload()`. A default value is created once, when the class is defined, and shared by every instance. `default_factory` calls the function each time, so every `Handoff` gets its own empty `Payload`. This is the same reason you never write `def f(x=[])`.
- **`from_agent`, not `from`.** `from` is a Python keyword (`from x import y`), so it can't be a field name. The JSON keeps `"from"`, and `parse_trace` maps it across.

`__eq__` comes for free, which is why a whole test can be `self.assertEqual(parse_trace(VALID), Trace(1, "demo-1", (...)))`. Two dataclasses are equal when all their fields are equal.

### 2. Matching is an assignment problem

A handoff has a list of sent instructions and a list of received ones. Before any rule can run, each sent instruction has to be paired with *at most one* received instruction: the one that is "the same instruction, possibly changed". That's an **assignment problem**. `_match` solves it in three steps:

```
1. exact skeletons first      "spend more than $#" == "spend more than $#"   -> pair, score 1.0
2. score what's left          difflib ratio on every remaining (sent, received) pair
3. greedy one-to-one          best score first; each side used once; stop below threshold
```

- **Step 1 is a shortcut.** In a faithful handoff almost everything pairs here, and no similarity scoring is needed at all. That's why the faithful case is about 100× faster than the worst case.
- **Step 3 is greedy:** take the best pair, remove both instructions, repeat. The optimal method (the Hungarian algorithm) maximizes the *total* score, but it's far more code and rarely gives a different answer for short instruction lists. Greedy is easy to explain in a report: "this pair scored highest".
- **Ties are broken by index**, sent first and then received (`key=lambda c: (-c[0], c[1], c[2])`). Without that, two equal scores could pair differently between runs, and the golden test in Phase 6 would be flaky.

### 3. `difflib.SequenceMatcher`, and its cheap upper bounds

`SequenceMatcher(None, a, b).ratio()` returns a similarity between 0 and 1:

```
ratio = 2 * M / T     M = characters in matching blocks,  T = len(a) + len(b)
```

```python
>>> from difflib import SequenceMatcher
>>> SequenceMatcher(None, "cite at least # sources", "please cite at least # sources").ratio()
0.8679...
```

`ratio()` is the slow part (it searches for longest matching blocks). difflib also offers two **upper bounds** that are much cheaper:

| Method | What it counts | Cost |
| --- | --- | --- |
| `real_quick_ratio()` | Only the two lengths | Instant |
| `quick_ratio()` | Shared characters, ignoring order | Linear |
| `ratio()` | Real matching blocks | Much slower |

Each is always `>=` the next one down. So if `quick_ratio()` is already below the threshold, `ratio()` must be too, and we skip it. That's the **prefilter** in `_match`:

```python
if m.real_quick_ratio() < threshold or m.quick_ratio() < threshold:
    continue
```

The prefilter is *exact*: it never changes a result, it only avoids work.

### 4. Branch and bound: the closest candidate without scoring everything

For a lost instruction, the report shows the closest received instruction ("closest: ... at 0.35"), so a near miss is easy to diagnose. The first version scored every received instruction again, even ones `_match` had already scored. `_closest` now does it in two cheap ways:

```python
bounds = sorted((-SequenceMatcher(None, a, b).quick_ratio(), j) for j, b in enumerate(received))
for neg_bound, j in bounds:
    if -neg_bound < best:
        break                      # no remaining candidate can beat the best so far
    score = known[j] if j in known else _score(a, received[j])
```

- **Reuse:** scores `_match` already computed are passed in as `known`.
- **Branch and bound:** visit candidates from the highest upper bound down. Once the *upper bound* of the next candidate is below the best *real* score found, nothing left can win, so stop.

Note the `<`, not `<=`. A candidate whose bound equals the best score could still tie it, and ties must go to the lowest index. A test compares `_closest` with brute force on 300 seeded random cases, and the mutation check confirms that `<=` breaks it.

### 5. A fixed rule order makes output reproducible

`check_handoff` runs the rules in the catalog order from ARCHITECTURE §4.3. Within a rule it goes in item order: lost instructions in sent order, added ones in received order, values in key order, and so on. The same trace therefore always gives byte-identical output. That's what makes a golden test possible (Phase 6), and a diff between two runs only ever shows real changes.

### 6. Comparing values: Python's equality surprises

```python
>>> 500 == 500.0
True
>>> True == 1
True
>>> isinstance(True, int)
True
>>> "500" == 500
False
```

`bool` is a subclass of `int` in Python, so `True == 1`. For orthix, `"refundable": true` turning into `"refundable": 1` is a real change, so `_same` special-cases booleans:

```python
def _same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return a == b
```

`500` vs `500.0` stays equal (same number, different spelling), and `"500"` vs `500` stays unequal (a string is not a number). Each of these has a test.

### 7. Measuring performance instead of trusting an estimate

The architecture estimated about 40 µs per `ratio()` call. Phase 3 measured it:

```python
t0 = time.perf_counter()
...  # run the work
elapsed = time.perf_counter() - t0
```

- **`perf_counter`** is the highest-resolution clock for timing (`time.time()` can jump when the system clock is adjusted).
- **Best of N:** run the same work several times and keep the *minimum*. Noise from other programs only ever makes a run slower, so the minimum is closest to the true cost.
- **`cProfile`** tells you *where* the time goes:

```
python -c "import cProfile; cProfile.run('...', sort='tottime')"
```

The profile showed that almost all the time was `difflib.find_longest_match`, and that the closest-candidate search was repeating the matcher's work. The measured cost was 110 to 580 µs per call, 3 to 15 times the estimate. The adversarial worst case missed the 2-second target. The decision (keep the code, restate the target, keep the upgrade path) is written down in PROGRESS and ARCHITECTURE §7.

**Lesson:** a performance target is a hypothesis until it's measured, and writing down a miss honestly is better than quietly changing what the tool detects just to hit a number.

### 8. Mutation testing again, and the stale `.pyc` trap

Phase 3 used the same method as Phase 2: insert a bug, run the tests, expect a failure. The first run missed 6 of 13 bugs, all in tie-breaking and matcher edge cases, and each gap got a targeted test.

Then 22 tests failed even though the source was correct. The cause was Python's **bytecode cache**. When Python imports `check.py`, it saves compiled bytecode in `__pycache__/check.cpython-312.pyc`, stamped with the source file's **modification time (to the second) and size**. On the next import, a matching stamp means "use the cache". The mutation script wrote a bug and restored the original within the same second, and that bug was the **same length** as the original line. The stamp matched, so Python kept running the mutant.

The fix was `PYTHONDONTWRITEBYTECODE=1` for mutation runs. The general lesson: when results contradict the code you're reading, check that the code you're reading is the code that's running.

### 9. Randomized tests that are still reproducible

```python
rng = random.Random(7)          # a private generator with a fixed seed
word = lambda: "".join(rng.choice("abc ") for _ in range(rng.randint(0, 8)))
```

A **seeded** generator produces the same "random" sequence every run, so a failure is reproducible. A small alphabet (`"abc "`) makes equal scores common, which is exactly the tie-breaking case most likely to hide bugs. The test checks a fast algorithm against a slow, obviously correct one (brute force) on hundreds of inputs. That's a cheap way to gain confidence in an optimization.

### How the pieces fit together

```
Handoff(sent, received)
   │
   ├─ instructions ─ skeleton() each ─ _match ─┬─ pairs ──► polarity_flip, number_changed
   │                                           ├─ lost  ──► lost_instruction (+ _closest)
   │                                           └─ added ──► added_instruction
   ├─ values ─── key by key, _same() ─────────► missing_value, changed_value, added_value
   └─ tasks ──── by task id ──────────────────► missing_task, status_changed, unsupported_done
                                                   │
                                     list[Finding] in catalog order
```

---

## Phase 4: The trust boundary (`load_trace`, `parse_trace`)

### 1. Validate once, at the edge

A **trust boundary** is the line where data from outside (a file someone wrote, a pipe) enters your program. Everything outside it might be wrong; everything inside it has been checked. orthix puts that line in one place:

```
bytes on disk ─► decode ─► json.loads ─► parse_trace (every field checked) ─► Trace ─► rules
                 └──────── anything wrong raises TraceError here ────────┘
```

Because `parse_trace` guarantees the shape (every instruction is a non-empty string, every status is one of four values, and so on), the rules in `check.py` contain no defensive checks at all. That's why the rules stayed short.

### 2. Error messages that point at the problem

```
trace.json: handoffs[0].sent.values.budget_usd: null is not allowed
```

Every validator gets the **path** to the field it's checking, built up as it descends:

```python
_handoff(item, f"handoffs[{i}]")         # -> "handoffs[0]"
_payload(obj["sent"], _join(path, "sent"))  # -> "handoffs[0].sent"
```

`TraceError` stores the three parts separately (`.source`, `.path`, `.message`), and `__str__` joins the non-empty ones. Tests can then assert on the exact path, and `parse_trace` can attach the file name afterwards:

```python
except TraceError as e:
    e.source = source
    raise
```

`TraceError` subclasses `ValueError`, because "the value you gave me is wrong" is what it means. Callers who don't know about orthix can still catch it as a `ValueError`.

### 3. Reading bytes and the BOM

`load_trace` opens the file in **binary** mode (`"rb"`) and decodes it itself:

```python
text = data.decode("utf-8-sig")
```

Windows PowerShell 5.1 writes a **byte order mark** (`EF BB BF`) at the start of files when you redirect output with `>`. Plain `"utf-8"` keeps it as a stray `﻿` character, and `json.loads` then fails on what looks like a perfectly valid file. `"utf-8-sig"` drops a BOM if there is one and is identical to UTF-8 otherwise. Reading bytes also means the result never depends on the machine's default encoding (see Phase 2, §9).

### 4. Four things Python's `json` accepts that a checker must not

| Input | What `json.loads` does | Why it's dangerous for orthix | Fix |
| --- | --- | --- | --- |
| `{"budget": 500, "budget": 50}` | Keeps the last value silently | The trace hides a change | `object_pairs_hook` sees every pair and rejects repeats |
| `NaN`, `Infinity` | Accepts them (not valid JSON, but Python allows them) | `NaN != NaN`, so an unchanged value reports `changed_value` | Reject non-finite floats with `math.isfinite` |
| `"evidence": [""]` | Valid JSON | An empty string would count as evidence | Evidence items must be non-empty |
| 100,000 nested `[` | May raise `RecursionError` | A traceback instead of an error message | Caught and turned into `TraceError` |

The last row taught a lesson of its own. CI failed on **Python 3.14 on Linux only**, because there, with an 8 MB stack, 3.14 parses that input without any recursion error. The trace then failed validation normally, which is still a clean `TraceError`, so orthix was right and the test was too strict. The test now asserts only that a `TraceError` is raised, and the `RecursionError` branch is tested directly by **mocking**:

```python
with mock.patch("orthix.model.json.loads", side_effect=RecursionError):
    e = self.error(b"[]")
```

`mock.patch` swaps a function for a fake for the duration of the `with` block. `side_effect=RecursionError` makes the fake raise. This tests the error handling deterministically on every platform, instead of depending on stack sizes.

### 5. Strictness: unknown fields and version first

```python
for key in obj:
    if key not in fields:
        raise TraceError(f"unknown field (expected one of: {', '.join(fields)})", ...)
```

Without this, a typo such as `"instruction": [...]` (missing the `s`) would be silently ignored, the payload would look empty, and orthix would print **"no findings"**: a false all-clear, the worst failure a checker can have.

The version is checked *before* unknown fields. A future version-2 trace may legitimately contain fields that version 1 doesn't know, and the honest error for that is "unsupported version 2", not "unknown field".

`type(version) is not int` is used instead of `isinstance(version, int)`, because `isinstance(True, int)` is `True` (Phase 3, §6). A version of `true` must be rejected.

### 6. Testing 40 ways to be wrong with one table

```python
CASES = [
    ("value null", lambda t, h, s: s["values"].update(budget_usd=None),
     "handoffs[0].sent.values.budget_usd", "null is not allowed"),
    ...
]
```

Each case is a small **edit function** applied to a deep copy of one valid trace, plus the exact path and message expected. `copy.deepcopy` matters here: a shallow copy would share the nested dictionaries, and one case's edit would leak into the next. One more test checks that the unedited base is valid, otherwise every "invalid" case could be failing for the wrong reason.

---

## Phase 5: The command-line interface (`cli.py`)

### 1. argparse features doing real work

```python
parser.add_argument("trace", metavar="TRACE", nargs="+")
parser.add_argument("--ignore", action="append", default=[], choices=KINDS, metavar="KIND")
parser.add_argument("--fail-on", choices=SEVERITIES, default=ERROR)
```

| Feature | Effect |
| --- | --- |
| `nargs="+"` | One or more positional values, collected into a list |
| `action="append"` | `--ignore a --ignore b` gives `["a", "b"]` |
| `choices=` | argparse rejects anything else with a clear message and exit 2. A typo in `--ignore` fails loudly instead of silently ignoring nothing |
| `parser.error(msg)` | Prints usage plus `orthix: error: msg` and raises `SystemExit(2)`. Used for checks argparse can't express (`--threshold` range, `-` given twice) so that every usage error looks the same |

### 2. Load everything before printing anything

```python
for path in args.trace:
    try:
        traces.append(_load(path))
    except TraceError as e:
        return _fail(str(e))
# only now: check and print
```

If the third of three files is broken, orthix prints only the error, with exit code 2. A report for the first two followed by an error is easy to misread in a CI log as "the checks ran", so the CLI never does that. A test asserts that stdout is empty in this case.

### 3. stdout, stderr, and exit codes

- **stdout** carries the report, which is what a user may redirect into a file or pipe into another tool.
- **stderr** carries errors, so `orthix a.json --json > report.jsonl` never writes an error message into the JSON file.
- **Exit codes** say what happened without parsing any text: `0` clean, `1` findings at or above `--fail-on`, `2` bad input. Severities get ranks (`error` 3, `warning` 2, `info` 1), so "at or above" is one comparison: `_RANK[f.severity] >= fail_rank`.

### 4. Formatting aligned text with f-strings

```python
f"  {f.severity:<{sev_width}}  {f.kind:<{kind_width}}  {f.message}"
```

`:<7` means "left-align, pad with spaces to 7 characters". The width itself can be a variable (`{kind_width}`), so the kind column is exactly as wide as the longest kind in that report. `collections.Counter` counts severities in one line: `Counter(f.severity for f in findings)`.

### 5. JSON Lines

`--json` prints **one compact JSON object per line**, one per trace (the "JSON Lines" format). A tool can read it one line at a time:

```python
for line in open("report.jsonl"):
    report = json.loads(line)
```

`separators=(",", ":")` removes the spaces after `,` and `:` that `json.dumps` adds by default. The default `ensure_ascii=True` writes any non-ASCII character as `₹`, so the output is pure ASCII, loses nothing, and can't be broken by a console encoding.

### 6. The Windows encoding crash, and the fix

When you redirect output on Windows (`orthix trace.json > out.txt`), Python encodes stdout using the legacy **code page** (often cp1252), not UTF-8. cp1252 has no rupee sign, so printing one raises `UnicodeEncodeError`, in the middle of a report. The fix is one call:

```python
stream.reconfigure(errors="backslashreplace")
```

Characters the encoding can't represent are written as `₹` instead of crashing. The test reproduces the exact situation in a subprocess:

```python
subprocess.run([sys.executable, "-m", "orthix", path], capture_output=True,
               env={**os.environ, "PYTHONIOENCODING": "cp1252"})
```

`PYTHONIOENCODING` forces the encoding Python uses for stdio, so the bug can be reproduced on any machine, including Linux CI.

### 7. Testing a CLI in-process

```python
out, err = io.StringIO(), io.StringIO()
fake_stdin = io.TextIOWrapper(io.BytesIO(stdin))
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
        mock.patch("sys.stdin", fake_stdin):
    code = main(list(argv))
```

- `redirect_stdout` and `redirect_stderr` capture prints into strings.
- `sys.stdin` is replaced with a `TextIOWrapper` around `BytesIO`, because the CLI reads `sys.stdin.buffer` (raw bytes, so a BOM is handled), and only a wrapper around a binary stream has `.buffer`.
- `argparse` exits by raising `SystemExit`, so the helper catches it and returns `e.code`. Every test then reads as `(exit code, stdout, stderr)`, which is exactly the contract the CLI promises.

---

## Phase 6: The example and the golden test

### 1. What a golden test is

A **golden test** (also called a snapshot test) saves the exact output once, reviews it by hand, and from then on fails if a single character differs:

```python
with open(EXAMPLE_EXPECTED, encoding="utf-8") as fh:
    expected = fh.read()
self.assertEqual(run(EXAMPLE_TRACE), (1, expected, ""))
```

Unit tests check pieces. A golden test checks the **whole user-visible result**: wording, order, alignment, blank lines, and exit code. Because the README shows this same example, the documentation can't drift from what the tool actually prints.

The trade-off: any intentional change to the output (new wording, say) means regenerating the expected file and *reviewing the diff*. That's a feature. Output changes become deliberate, visible decisions in a commit.

### 2. Designing a good example

`examples/trace.json` was designed, not just written:

- **Every finding kind exactly once** across three handoffs (instructions, values, tasks), so the example shows the tool's whole vocabulary, and a second test checks that the kinds really are all present.
- **One clean handoff (`h4`) full of near-misses:** `Don't` vs `Do not.`, `500` vs `500.0`, a boolean, and a done task that has evidence. A golden file only containing problems would never catch a *false positive*. `h4` will.

### 3. Proving the test can fail

The roadmap's "done when" condition was "changing any rule's output breaks it". So each of the 10 message templates was changed in turn (`->` to `=>`, "closest" to "nearest", and so on), and the golden test was run. It failed all 10 times. Like mutation testing, this checks the *test*, not the code.

### 4. Line endings: LF, CRLF, and universal newlines

Windows ends lines with `\r\n` (CRLF), and Linux and macOS with `\n` (LF). A byte-for-byte comparison would fail whenever git converts line endings on checkout. Two defences:

- **`.gitattributes`** (`* text=auto eol=lf`) tells git to store LF and check out LF on every platform. `git ls-files --eol` shows what is really stored (`i/lf`) and what is in your working copy (`w/lf`).
- **Universal newlines.** Opening a file in text mode (the default) converts `\r\n` to `\n` while reading, so even a CRLF copy compares equal. A check confirmed that a CRLF version of the expected file still passes.

---

## Phase 7: The README and the release check

### Documentation is code that can be wrong

A README is the first thing a user runs. If its example output is out of date, the user's first impression is "this tool is broken". So the README's examples were treated like tests: every `$` command was run and its output compared **byte for byte** with what the README shows.

The checker (a short script) does this:

```python
blocks = re.findall(r"```(\w+)\n(.*?)```", text, re.S)   # every fenced block
# in a console block, a line starting with "$ " is a command; the lines after it are its output
script = "s=0\n" + "".join(f"echo @@@; (exit $s)\n{c} 2>&1; s=$?\n" for c in cmds)
```

All the commands of a block run in **one** bash process, separated by an `@@@` marker so the output can be split back per command. One subtlety: the marker's own `echo` resets `$?` to 0, so the README's `echo $?` lines first printed `0`. The fix saves each command's status in `s` and restores it with `(exit $s)` after the marker. The README was right; the checker was wrong. A test that fails is evidence about the test as well as the code.

Then the checker was tested itself: given a README with one character changed (`500 -> 51`), it reported the difference. A check that has never been seen to fail proves nothing.

### Test the thing you ship, not the thing you develop

During development, `pip install -e .` points Python at `src/`. A user gets a **wheel**: a zip file with only what `pyproject.toml` packages. Files that exist in `src/` but aren't packaged, or a wrong entry point, only show up in the wheel. So the release check was:

```bash
pip wheel . --no-deps -w dist          # -> dist/orthix-0.1.0-py3-none-any.whl
python -m venv clean                   # a venv with nothing in it
clean/Scripts/python -m pip install dist/orthix-0.1.0-py3-none-any.whl
clean/Scripts/python -c "import orthix; print(orthix.__file__)"   # ...clean/Lib/site-packages/...
```

The last line proves the installed copy is the one being tested. The snippets ran in a folder holding only `examples/`, so nothing from the source tree could leak in.

### Version numbers

`0.1.0.dev0` was a *pre-release* of `0.1.0` (PEP 440 orders `0.1.0.dev0 < 0.1.0`). Dropping `.dev0` marks the release. `0.x` tells users the API may still change between minor versions, which is honest for a first release.

### Writing for a stranger

The guide (`PROJECT_GUIDE.md`) explains *why*. The README answers, in order, the questions a stranger has: what problem is this, how do I install it, what does it look like, how do I feed it my data, what does each finding mean, how do I use it in CI, and **what doesn't it do**. The limitations section is deliberately blunt: telling users where the tool is weak (paraphrases, numbers as words, negation scope) builds more trust than hiding it, and it heads off bug reports for known behavior.

## Summary: the techniques used across Phases 1 to 7

| Technique | Where | Why it was needed |
| --- | --- | --- |
| Pure functions | `extract.py`, `check.py` | One-line tests, no hidden state |
| Frozen dataclasses | `model.py` | Records that can't be edited after checking |
| Skeleton matching | `extract.py` + `_match` | Pair an instruction with its changed version |
| Upper-bound prefilter, branch and bound | `_match`, `_closest` | Skip work without changing results |
| Validate once at the boundary | `parse_trace` | Rules need no defensive code |
| Path-qualified errors | `TraceError` | A user can fix a broken trace in seconds |
| Exit codes and stderr | `cli.py` | Usable in CI and shell pipelines |
| Table-driven tests + `subTest` | all test files | Many cases, each reported on its own |
| Mutation testing | Phases 2 to 6 | Proves the tests can catch bugs |
| Seeded randomized tests | `test_check.py` | Checks an optimization against brute force |
| Mocking | `test_model.py`, `test_cli.py` | Deterministic tests for environment-dependent paths |
| Golden test | `test_cli.py` + `examples/` | Locks the whole user-visible output |
| CI matrix | `.github/workflows/ci.yml` | Catches version- and OS-specific bugs (it caught one on 3.14) |
| Executable documentation | `README.md` + checker script | The README's output is proven, not hoped |
| Clean-venv wheel install | Phase 7 release check | Tests what users actually get |
