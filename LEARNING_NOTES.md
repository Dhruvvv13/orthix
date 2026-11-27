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
