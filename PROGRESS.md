# orthix: Progress

Plan: [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md). Each phase stops for approval before the next.

| Phase | Status | Commit |
| --- | --- | --- |
| 1. Skeleton and packaging | Done, awaiting approval | `phase 1` |
| 2. `extract.py` | Not started | |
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

**Known gaps (by design, later phases)**
- `orthix` with no arguments exits 0 and does nothing. The `TRACE` argument arrives in Phase 5.

## Open items carried forward
- Verify that the `orthix` name is free on PyPI before Phase 7.
