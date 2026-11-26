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
