# orthix: Progress

Plan: [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md). Each phase stops for approval before the next.

| Phase | Status | Commit |
| --- | --- | --- |
| 1. Skeleton and packaging | Approved | `phase 1` |
| 2. `extract.py` | Done, awaiting approval | `phase 2` |
| 3. `check_handoff` | Not started | |
| 4. `load_trace` / `parse_trace` / `check_trace` | Not started | |
| 5. CLI report, JSON, exit codes | Not started | |
| 6. Example trace and golden test | Not started | |
| 7. README and release check | Not started | |

## Phase 1: Skeleton and packaging (2026-11-26)

**Built**
- `pyproject.toml`: package metadata, no dependencies, Python >=3.11, `orthix` console script, version read from `orthix.__version__`.
- `src/orthix/__init__.py`: `__version__ = "0.1.0.dev0"`.
- `src/orthix/__main__.py`: makes `python -m orthix` work.
- `src/orthix/cli.py`: `main(argv) -> int` with `--version` and `--help`.
- `tests/test_cli.py`: 2 tests, one in-process and one through `python -m orthix`.
- `.github/workflows/ci.yml`: Ubuntu × Python 3.11, 3.12, 3.13, 3.14, newest; Windows × 3.12.
- `LICENSE` (MIT) and `.gitignore`.

**Verified (local, Windows 11, Python 3.12.9, fresh venv)**
- `pip install -e .` succeeded.
- `orthix --version` and `python -m orthix --version` both print `orthix 0.1.0.dev0` and exit 0.
- `python -m unittest discover -s tests -v`: 2 tests OK.
- Installed metadata: `Requires:` empty, `License-Expression: MIT`.
- `pip wheel . --no-deps` builds `orthix-0.1.0.dev0-py3-none-any.whl`.

**Not verified yet**
- CI on GitHub: the repo has no remote and nothing has been pushed.

**Resolved after approval (in the `phase 2` commit)**
- Added `.gitattributes` (`* text=auto eol=lf`) so git stores LF and checks out LF on Windows too. This protects the Phase 6 golden test.

**Known gaps (by design, later phases)**
- `orthix` with no arguments exits 0 and does nothing. The `TRACE` argument arrives in Phase 5.

## Phase 2: `extract.py` (2026-11-28)

**Built**
- `src/orthix/extract.py`: `normalize`, `numbers`, `is_negated`, `skeleton`. Pure functions with no orthix imports (checked with grep).
- `tests/test_extract.py`: 8 test methods over about 50 table-driven cases (with `subTest`), covering every example in ARCHITECTURE §4.1 plus the Phase 2 list: `-3`, `v2`, `don't`, `never`, `not ... not`, curly quotes, and numbers glued to words.

**Verified**
- `python -m unittest discover -s tests -v`: 10 tests OK (2 CLI + 8 extract).
- **Mutation check:** 10 deliberate bugs were introduced into `extract.py` one at a time (no minus guard, no `do not` phrase, float instead of Decimal, no irregular contractions, no suffix guard, no comma guard, `> 0` instead of odd, no curly quotes, no punctuation strip, negations kept in skeleton). The tests failed for every one. The first float-vs-Decimal attempt was *not* caught; that exposed a wrong example in a comment, which was replaced with `1.005k`.
- Both source files are ASCII only. Curly quotes are written as Python `\uXXXX` escapes (for example, the right single quote is code point U+2019), so they're visible in review.

**Doc corrections (no design change)**
- ARCHITECTURE §4.1: the skeleton example was wrong (it gave `"do spend more than #"`, which doesn't match `"spend more than #"`). It's fixed by treating `do/does/did not` as one negation phrase. Irregular contractions, Decimal scaling, and the exact regex are now documented.
- ARCHITECTURE §1: the dependency rule claimed `cli.py` is the only module that touches files, which contradicted `load_trace` in `model.py`. It now says `load_trace` is the only function that opens files, and `cli.py` is the only module that touches argv, stdio, and exit codes.

**Known limitations (documented, tested to pin behavior)**
- `"5m"` reads as 5 million; `"v2"` reads as 2; scope words (`unless`, `except`) are not negations; number words (`three`) are not numbers.

## Open items carried forward
- Verify that the `orthix` name is free on PyPI before Phase 7.
