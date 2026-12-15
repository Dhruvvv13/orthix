# orthix: Progress

Plan: [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md). Each phase stops for approval before the next.

| Phase | Status | Commit |
| --- | --- | --- |
| 1. Skeleton and packaging | Approved | `phase 1` |
| 2. `extract.py` | Approved | `phase 2` |
| 3. `check_handoff` | Approved | `phase 3` |
| 4. `load_trace` / `parse_trace` / `check_trace` | Approved | `phase 4` |
| 5. CLI report, JSON, exit codes | Approved | `phase 5` |
| 6. Example trace and golden test | Approved | `phase 6` |
| 7. README and release check | Approved | `phase 7` |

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

**Verified later**
- CI on GitHub: phases 1 to 3 were pushed on 2026-11-30, and the run on `phase 3` passed all 6 jobs (Ubuntu 3.11, 3.12, 3.13, 3.14, newest; Windows 3.12).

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

## Phase 3: `check_handoff` (2026-11-30)

**Built**
- `src/orthix/model.py`: frozen dataclasses `Trace`, `Handoff`, `Payload`, `Task`, `Finding` (with `to_dict()`), and the constants `ERROR`, `WARNING`, `INFO`. Definitions only. Parsing and `TraceError` arrive in Phase 4. Imports nothing from orthix.
- `src/orthix/check.py`:
  - `_match`: pairs exact skeletons first, then applies the `real_quick_ratio`/`quick_ratio` prefilter, then makes greedy one-to-one assignments (best score first; ties broken by sent index, then received index).
  - `_closest`: finds the `best_candidate` for each lost instruction by branch and bound. It reuses scores the matcher has already computed and returns exactly what scoring every candidate would.
  - `check_handoff`: runs all ten rules in ARCHITECTURE §4.3 catalog order, with the message templates from API_DESIGN §3, and validates `threshold`.
- `src/orthix/__init__.py`: re-exports `check_handoff`, the model types, and the severity constants.
- `tests/test_check.py`: 39 tests. Each finding kind has one test that fires it and one near-miss that must not fire. Covered near-misses include a faithful rewording above the threshold, `Never` vs `Do not`, `$1,200` vs `$1.2k`, `500` vs `500.0`, and a task matched by id with a different title. Further tests cover rule-catalog order, determinism, booleans vs numbers, strings vs numbers, the threshold boundary, the greedy tie rules, and two seeded randomized equivalence tests (branch and bound vs brute force).

**Verified**
- `python -m unittest discover -s tests`: 49 tests OK (2 CLI + 8 extract + 39 check).
- Invariant: a full payload (instructions, values of every type, and tasks including a done task with evidence) checked against itself gives zero findings. Caveat by design: `unsupported_done` looks only at the received side, so a done task with no evidence fires even when both sides are identical.
- **Mutation check:** 16 deliberate bugs were introduced into `check.py`, and the tests failed for all of them. The first run missed 6 (multiset vs set numbers, both tie-break rules, greedy order, `>=` at the threshold, one-to-one use of received, first-index tie for the closest candidate). Each gap got a targeted test.
- Mutation runs use `PYTHONDONTWRITEBYTECODE=1`. Without it, a same-length mutant restored within the same second leaves a stale `.pyc` that still runs the mutant, because Python checks only the source's mtime (to the second) and size. This produced 22 false failures before it was found.
- All source and test files are ASCII only and follow the dependency rule (checked with grep).

**Performance: the ARCHITECTURE §7 target is not met in the worst case**

Measured: 100 handoffs, each with 20 sent and 20 received instructions of about 80 characters, none matching. Same machine (Windows 11, Python 3.12.9). This machine is noisy: the same 400 ratios took 44 ms in one run and 231 ms in another. Ranges are across runs.

| Case | What it exercises | Time |
| --- | --- | --- |
| Worst: shuffled words (same letters, low similarity) | All 400 pairs pass the prefilter, so 400 full ratios per handoff | 10.4 to 12.5 s |
| Disjoint: unrelated words | The prefilter rejects every pair, but each of the 20 lost instructions still needs its closest candidate | about 2.4 to 2.5 s |
| Faithful: identical instructions | Only exact skeletons, no difflib calls | 87 to 158 ms |

- §4.2 assumed 40 µs per `ratio()`. Measured: 110 to 580 µs for 80-character skeletons. The 16 ms per 20×20 handoff in §4.2 is really 45 to 230 ms.
- One fix is already applied: `best_candidate` used to recompute every score (about 2× in the worst case). It now reuses the matcher's scores and uses branch and bound. In the disjoint case the bound rarely prunes, because unrelated strings still share spaces and digits.
- Word-level `SequenceMatcher` (comparing token lists instead of characters) measured about 16× faster: 14.5 ms vs 231 ms per 400 ratios. It would change scores and so the meaning of `threshold`, so it was not applied.

**Decision (2026-11-30): option 1 chosen.** The code is unchanged; ARCHITECTURE §7 is restated. Word-level matching changes scores and the meaning of `threshold`, so it waits for the L4 labeled golden set it can be tuned against.

**Options that were considered**
1. Accept as is, and restate §7 as "under 2 s for faithful traces; adversarial traces with 20+ unmatched instructions per side can take about 10 s" (no code change).
2. Switch `_score` and the matcher to word-level matching. That meets the target, but every matcher test needs re-checking and the 0.8 default needs re-tuning.
3. Add the token-index prefilter from the §4.2 upgrade path. It speeds up the disjoint case but not the shuffled-word worst case.

**Doc corrections**
- ARCHITECTURE §4.2: the cost paragraph now gives the measured numbers and the branch-and-bound closest search.

## Phase 4: `load_trace`, `parse_trace`, `check_trace` (2026-11-30)

**Built**
- `src/orthix/model.py`:
  - `TraceError(ValueError)` with `.message`, `.path` and `.source`. `str(e)` is `source: path: message`.
  - `parse_trace(obj, source)` validates everything in DATABASE_SCHEMA section 1. `run_id` defaults to the stem of `source`.
  - `load_trace(path)` reads bytes and decodes UTF-8 with or without a BOM. It is still the only function that opens a file.
  - `_parse_bytes`, private, is ready for stdin in Phase 5.
- `src/orthix/check.py`: `check_trace(trace, threshold=...)` runs every handoff in order. It validates `threshold` even when the trace has no handoffs.
- `src/orthix/__init__.py`: the full public API from API_DESIGN section 1.
- `tests/test_model.py`: 22 tests:
  - One table of 40 invalid-trace cases. Each asserts the exact `path` and `message`, and the base trace is itself checked to be valid.
  - Loading: BOM, non-ASCII text, bad JSON with line and column, invalid UTF-8, duplicate keys, a `NaN` literal, deep nesting, a missing file.
  - The schema example round-trips to the expected `Trace` and gives exactly the 4 findings shown in API_DESIGN section 2.

**Added beyond the schema (documented in DATABASE_SCHEMA section 1)**
Each of these stops a wrong result that would otherwise go unreported:
- `NaN`/`Infinity` in `values` are rejected. `NaN != NaN`, so an identical trace would report `changed_value`.
- Duplicate JSON keys are rejected. `json` keeps the last one silently.
- Empty evidence strings are rejected. `[""]` would satisfy `unsupported_done`.
- JSON nested deeply enough to raise `RecursionError` becomes a `TraceError`, not a traceback.

**Verified**
- `python -m unittest discover -s tests`: 71 tests OK (2 CLI + 8 extract + 39 check + 22 model).
- **Mutation check:** 20 deliberate bugs in `model.py` and `check_trace` (validation skipped, BOM rejected, duplicate keys allowed, source not attached, the last handoff dropped, and others). All were caught. The first run missed one: booleans reported as "number" in error messages. A test case was added.
- The Phase 3 mutation suite was re-run: 16 of 16 still caught.
- `model.py` imports nothing from orthix. All source and test files are ASCII only.

**Resolved after approval**
- CI on Python 3.14 (Linux) failed `test_deep_nesting_is_an_error_not_a_crash`. With Linux's 8 MB stack, 3.14 parses 100,000-deep JSON without `RecursionError`, so the trace failed validation instead (`expected object, got array`). That is still a clean `TraceError`, so the behavior was right but the test was not. Fixed in commit `fix: deep-nesting test on Python 3.14 (Linux)`: the real input now only has to raise `TraceError`, and the `RecursionError` branch is tested directly with a mock. Verified locally on 3.12 and 3.14, and in CI on all 6 jobs.
- CI: `actions/checkout` and `actions/setup-python` bumped from v4/v5 to v7, ending the Node 20 deprecation warning.

## Phase 5: CLI report, JSON, exit codes (2026-11-30)

**Built**
- `src/orthix/cli.py`: the full CLI contract from API_DESIGN section 2:
  - one or more `TRACE` paths, with `-` for stdin (at most once, read as bytes so a BOM is handled);
  - `--json` (JSON Lines, compact, ASCII only);
  - `--fail-on {error,warning,info}`;
  - `--threshold` (checked to be in (0, 1], which also rejects `nan`);
  - `--ignore KIND` (repeatable; argparse rejects unknown kinds).
  - Every trace is loaded and validated before any is checked, so a bad later file prints only its error. Exit codes are `0`/`1`/`2`, and there is no traceback for any user error.
  - `render_text` and `render_json` are pure functions.
- `src/orthix/check.py`: `KINDS`, every finding kind in catalog order. It is used by `--ignore`.
- `tests/test_cli.py`: 27 tests (the 2 from Phase 1 are kept):
  - the API_DESIGN example compared exactly;
  - the clean trace, plurals, the empty trace, clean handoffs left out, several traces, and long text not truncated;
  - the JSON format, JSON Lines, and ASCII-only JSON;
  - each flag, and stdin with and without a BOM;
  - each usage and input error with its exact stderr line, and no partial report when a later file is bad;
  - a subprocess run under `PYTHONIOENCODING=cp1252`.

**Decisions (documented in API_DESIGN section 2)**
- Usage errors go through argparse, so they look like argparse's own errors: a usage line, then `orthix: error: ...`, exit 2.
- The kind column is padded to the longest kind in the report; the severity column is a fixed 7 characters. Each handoff block is preceded by a blank line.
- Encoding: when output is redirected on Windows, Python writes in the legacy code page. Printing the rupee sign would then raise `UnicodeEncodeError` halfway through a report. The text report now escapes what the code page cannot show, and JSON is always ASCII, which is lossless.

**Verified**
- `python -m unittest discover -s tests`: 97 tests OK (27 CLI + 8 extract + 39 check + 23 model) on Python 3.12, and on 3.14 locally.
- **Mutation check:** 20 deliberate bugs in `cli.py` (ignore not applied, `>` instead of `>=` for `--fail-on`, threshold not passed through, encoding guard removed, errors sent to stdout, JSON pretty-printed or non-ASCII, `from`/`to` swapped, zero counts shown, clean handoffs listed, and others). All were caught on the first run.
- Only `cli.py` and `__main__.py` touch stdio or argv (checked with grep). All files are ASCII only.

## Phase 6: Example trace and golden test (2026-11-30)

**Built**
- `examples/trace.json`: a four-step market-report pipeline (planner -> researcher -> writer -> reviewer -> publisher). It produces exactly one finding of each of the 10 kinds:
  - `h1` covers instructions: a flipped "Do not email", 3 sources becoming 2, a lost "after 2023" rule, and an added pricing table.
  - `h2` covers values: a missing deadline, a budget of 500 becoming 50, and an added tone.
  - `h3` covers tasks: a missing task, a status change, and "done" with no evidence.
  - `h4` is clean on purpose, but it contains the near-misses that must *not* fire: `Don't` -> `Do not` plus a trailing period, `500` vs `500.0`, a boolean, and a done task that has evidence.
- `examples/trace.expected.txt`: the exact text report (17 lines). It was generated by `cli.main` and stored with LF line endings.
- `tests/test_cli.py`, class `GoldenTest`:
  - It compares the captured `cli.main` output with the expected file exactly, along with exit code `1` and empty stderr. The file is read in text mode, so a CRLF checkout still compares equal.
  - It checks that the example covers all 10 kinds and leaves `h4` clean.

**Verified**
- `python -m unittest discover -s tests`: 99 tests OK. The tests also pass when run from a different working directory, because the paths are resolved from the test file.
- **"Done when" check:** each rule's message was changed one at a time (10 edits, one per kind; for `added_value`, its severity). The golden test failed for all 10.
- A CRLF copy of the expected file still passes, which protects Windows checkouts.

**Docs (separate commit, at your request)**
- `PROJECT_GUIDE.md` (new): the whole project in one document. It covers the problem, how orthix works end to end, the ten finding kinds, a walk-through of the example, a code map, each phase and why it was built that way, design trade-offs, quality checks, problems found, limitations, next steps, likely viva questions, and a glossary. Every command and number in it was checked against the code.
- `LEARNING_NOTES.md`: Phase 3 to 6 sections added (matching and difflib, branch and bound, measuring performance, the stale `.pyc` trap, the trust boundary, `json` pitfalls, mocking, argparse, stdout/stderr, encodings, golden tests, line endings), plus a summary table of the techniques.

**Notes**
- The mutation scripts restored files with CRLF line endings on Windows. That is harmless, because `.gitattributes` stores LF and `git ls-files --eol` confirms `i/lf` for every file. A shell `grep $'\r'` check briefly suggested otherwise: in Git Bash on Windows that check is unreliable, so use `git ls-files --eol` instead.

## Phase 7: README and release check (2026-12-11)

**Built**
- `README.md`, for someone who has never seen the project: the problem, install, a quick start on `examples/trace.json`, the trace format, the 10 finding kinds, options and exit codes, a GitHub Actions snippet, the Python API, limitations, and a map of the other documents.
- Version set to `0.1.0` in `src/orthix/__init__.py`.

**Verified**
- `pip wheel . --no-deps -w dist` builds `orthix-0.1.0-py3-none-any.whl`.
- The wheel was installed in a new, empty venv. `orthix --version` prints `orthix 0.1.0`, and `orthix.__file__` points into that venv's `site-packages`, so the check used the installed package and not `src/`.
- **"Done when" check:** a script extracted every `console` block from the README, ran each `$` command in bash against the installed wheel (in a folder holding only `examples/`), and compared the output byte for byte, including each `echo $?`. It also ran the Python snippet and compared it with the `text` block after it. All 8 checks matched. The same script, given a README with one character changed in an expected output, reports the difference, so a match means something.
- The other snippets were run as written: `git clone` + `python -m pip install .` in a fresh venv; the CI steps (`pip install ./orthix`, then `orthix traces/*.json --fail-on warning`, which exits 1 on the example as intended); and the test commands (99 tests OK).
- The name `orthix` is free on PyPI (`https://pypi.org/pypi/orthix/json` returns 404 as of 2026-12-11).

**Notes**
- The README's install uses `git clone`. While the repository is private, that works only for people with access. Publishing to PyPI (`pip install orthix`) happens only when you ask.
- The README check is a one-off script, not part of the test suite: the main example is already locked by the golden test, and running bash snippets portably on the Windows CI job isn't worth it yet.

## Release prep (2026-12-11)

- The repository was made public. Before that, every commit's author email was rewritten to the GitHub noreply address (same content, same dates, new hashes), and the old CI runs, which linked to the old hashes, were deleted.
- `pyproject.toml` gained `readme`, keywords, classifiers, and project URLs, so the PyPI page shows the README and links back to GitHub.
- The README now installs with `pip install orthix`. Its links to the other documents are absolute GitHub URLs, because relative links break on PyPI.
- `python -m build` makes the sdist and wheel; `twine check --strict` passes on both. The wheel metadata contains no email address.
- The README check was re-run against the new wheel in a clean venv: all 8 snippets matched.

## Released: v0.1.0 (2026-12-11)

- On PyPI: https://pypi.org/project/orthix/0.1.0/ (wheel and sdist, uploaded with `twine`).
- Tagged `v0.1.0`, with a GitHub release carrying both files: https://github.com/Dhruvvv13/orthix/releases/tag/v0.1.0
- Checked after upload: `pip install orthix==0.1.0` from PyPI in a fresh venv, then the README check against that install. All 8 snippets matched.
- PyPI never accepts the same version twice, so the next fix ships as `0.1.1`.

# v0.2.0

Plan: [ROADMAP_V2.md](ROADMAP_V2.md). Decisions D1 (`warning` by default, plus `carry`) and D2 (`version: 2` only for the new fields) were approved with the roadmap on 2026-12-15.

| Phase | Status | Commit |
| --- | --- | --- |
| 1. Trace format v2 (`parent`) | Approved | `v2 phase 1` |
| 2. Custody check inside the agent | Done | `v2 phase 2` |
| 3. Lineage and `orthix blame` | Done | `v2 phase 3` + docs commit |
| 4. Runtime guard | Done | `v2 phase 4` |
| 5. `Recorder` | Done | `v2 phase 5` |
| 6. orthix-bench | Done | `v2 phase 6` |
| 7. Docs and release 0.2.0 | Released | `v2 phase 7`, tag `v0.2.0` |

## v2 Phase 1: Trace format v2 (2026-12-15)

**Built**
- `src/orthix/model.py`:
  - `Handoff.parent: str | None` (last field, default `None`, so existing constructors are unchanged).
  - `TRACE_VERSIONS = (1, 2)`. Version 2 allows an optional handoff field `parent`: an earlier handoff's id, or `null` for an explicit root.
  - Inference for every version: with no `parent`, if the previous handoff's `to` equals this handoff's `from`, that handoff is the parent. So the v1 example becomes one chain, h1 -> h2 -> h3 -> h4, with no file change.
  - Validation: the parent must be *earlier* in the list (which rules out cycles and self-reference without a graph search), and its `to` must equal this handoff's `from`. `parent` in a version 1 trace gives `requires "version": 2` instead of a generic unknown-field error.
- `tests/test_model.py`: a `ParentTest` class (7 tests: inference on v1 and v2, the example as one chain, explicit fan-out and fan-in, explicit overriding inference, `null` stopping inference, v2 without parents checking like v1, and the in-memory default) and 8 new invalid cases with exact path and message. The old "version 2 unsupported" case now uses version 3.
- Docs: DATABASE_SCHEMA §1 and new §1.1 (chains), ARCHITECTURE compatibility line.

**Verified**
- `python -m unittest discover -s tests`: 106 tests OK on Python 3.12, and on 3.14 in a fresh venv with `pip install -e .`.
- The golden test is unchanged: parents don't affect any v1 finding yet.
- **Mutation check:** 13 deliberate bugs in the new code (inference off, inference without the `to == from` check, comparing `from` instead, explicit parent ignored, `null` rejected, later or unknown parents allowed, receiver check removed, v1 accepting `parent` in two different ways, version 2 rejected, earlier handoffs not recorded, "previous" taken as the first handoff, receiver read from `from`). 13 of 13 caught on the first run.

**Decisions made in this phase**
- `carry` (D1) is left to Phase 2, where it is first used. Adding it now would be a schema field that nothing reads.
- The README is unchanged on purpose: it describes 0.1.0, which is what `pip install orthix` gives. It gets updated in Phase 7 with the release.
- The inferred parent is stored on `Handoff`, so later phases read a single field. Inference happens in `parse_trace`, so a `Trace` built in memory has the parents it was given.

## v2 Phase 2: Checking inside the agent (2026-12-15)

**Built**
- `src/orthix/check.py`: `check_handoff`'s body became `_compare(handoff, before, after, ...)`, which runs on the wire or inside an agent. `check_trace` runs, for each handoff with a parent, `parent.received` vs `handoff.sent` (inside the sender), then the wire. The matcher and rules are shared, and only severities and the skipped rules differ (ARCHITECTURE §4.4). `check_trace(..., agents=False)` gives v0.1's findings.
- `src/orthix/model.py`: `Carry` (version 2 trace field `carry`: instruction texts and value keys that must survive every agent), and `Finding.where` (`"wire"` or `"agent"`), which is also added to `to_dict()` and the JSON report.
- `src/orthix/cli.py`: agent blocks in the text report (`h1 => h2  inside researcher`), and `--wire-only`.
- `examples/trace.json` is now version 2 and tells a custody story, while keeping exactly one wire finding of each of the 10 kinds:
  - the researcher drops a carried rule ("Never share raw customer data"): error;
  - the writer drops an ordinary instruction (warning) and rewrites "under 800 words" as "under 1500 words" (error);
  - the reviewer turns the budget of 50 back into 500 with no source (error) and adds `approved` (info).
- Tests: `AgentTest` (13 tests), golden tests for the agent findings and for `--wire-only`, and 6 `carry` validation cases.

**Verified**
- `python -m unittest discover -s tests`: 122 tests OK.
- `orthix examples/trace.json --wire-only` is identical to the v0.1 golden file, so v0.1 users can keep the old behavior.
- **Mutation check:** 21 deliberate bugs in `check.py`, `model.py`, and `cli.py`. The first run caught 18. It missed exact-only carry matching, `>` instead of `>=` at the carry threshold, and `carried` leaking into wire details. Each got a targeted test, and the re-run caught 21 of 21. Phase 1's 13 mutants are still all caught.

**Behavior change (0.x, listed for the changelog)**
- By default, `orthix` now also reports findings inside agents, so a v0.1 trace can produce more findings and a different exit code. `--wire-only` restores the old output.
- The JSON report entries gain `"where"`. That is additive, so the report `version` stays 1 (DATABASE_SCHEMA §3).

## v2 Phase 3: Lineage and `orthix blame` (2026-12-15)

**Built**
- `src/orthix/lineage.py`: `lineage(trace, threshold=, agents=) -> list[Fact]`, exported with `Fact` and `Event`. It follows every instruction and value from where it first appears through each wire and each agent, recording `lost`, `flipped`, `renumbered`, and `changed` events. `Fact.first` is the decisive event. It reuses `check.py`'s matcher, so blame and findings can't disagree (ARCHITECTURE §4.5).
- `src/orthix/cli.py`: `orthix blame TRACE...` (text or `--json`, `--threshold`, `--wire-only`; always exits 0 unless input is bad). The check and blame commands share argument and loading code (`_common`, `_load_all`).
- `examples/trace.blame.expected.txt`: the golden blame output for the example.
- `tests/test_lineage.py`:
  - the example's full lineage;
  - **the roadmap's "done when":** 300 random chains of 2 to 8 agents, with random fan-out, each with one corruption (flip, renumber, dropped instruction, changed value, dropped value) planted on a random wire or inside a random agent. Blame names exactly that step every time, and `check_trace` reports exactly one finding there;
  - **agreement:** 300 messy random traces at thresholds 0.5, 0.8, and 1.0, where the multiset of lineage events and origins equals the multiset of the matching findings.
- 7 CLI tests for blame (golden, clean, JSON, wire-only, threshold, bad input and usage, and a file named `blame`).

**Verified**
- `python -m unittest discover -s tests`: 135 tests OK.
- **Mutation check:** 21 deliberate bugs in `lineage.py` and the blame CLI. The first run caught 20. The miss: `--threshold` not passed to blame. A test was added, and the re-run caught 21 of 21.

**Process note:** the `v2 phase 3` commit went out without its docs and the `orthix.lineage` export, because a docs script failed and the commit command still ran. A follow-up commit adds them. Pushed history wasn't rewritten.

**What blame shows on the example:**
- "Never share raw customer data" (carried) was lost inside the researcher.
- The budget went wrong on the wire at h2 (500 -> 50). The reviewer's 500 later is a second change with no source, not a fix.
- "Keep the report under 800 words" was written by the researcher and rewritten as 1500 by the writer.

## v2 Phase 4: Runtime guard (2026-12-15)

**Built**
- `src/orthix/check.py`: `guard(before, after, *, agent=None, carry=..., fail_on="error", threshold=0.8)` and `HandoffRejected` (with `.findings`, all of them). It's a thin wrapper over the same `_compare` the trace check uses, so a guard and a recorded trace give the same findings. Plain dicts are validated with the trace parser, so a typo such as `"instruction"` raises `TraceError` instead of checking nothing.
- The CLI now imports the severity ranking from `check.py` instead of keeping its own copy.
- `examples/guard_demo.py`: a toy pipeline where the researcher forgets a carried rule and the guard stops it. A test runs the script and compares its output exactly.
- `tests/test_guard.py`: 11 tests covering wire and agent mode, each `fail_on` level, returned vs raised findings, the exception's text, Payload and dict input, validation paths, and bad arguments.

**Verified**
- `python -m unittest discover -s tests`: 146 tests OK.
- **Mutation check:** 8 deliberate bugs (`>` for `>=`, agent mode ignored, carry ignored, dicts not validated, `fail_on` and `threshold` unchecked, findings not returned, the exception keeping only blocking findings). 8 of 8 caught on the first run.

## v2 Phase 5: `Recorder` (2026-12-15)

**Built**
- `src/orthix/recorder.py`: `Recorder(path=None, run_id=, carry=)` with `.handoff(frm, to, sent=, received=None, parent=None, id=None) -> id`, `.trace`, and `.save()`, usable as a context manager. Each call validates the whole trace with `parse_trace`, so it can never write a trace orthix would reject, and a bad call raises at the call site and records nothing. Payloads are deep-copied. The write is atomic (a temp file, then `os.replace`) and happens even if the `with` block raises. Version 2 is used only when `parent` or `carry` is.
- `tests/test_recorder.py`: 8 tests covering the round trip, parents inferred and explicit, version selection, 4 invalid calls with exact paths and nothing recorded, copying, saving after a crash, UTF-8 output with no temp file left, and in-memory use.
- ARCHITECTURE's dependency rule: `Recorder.save` is now the only function that writes a file.

**Verified**
- `python -m unittest discover -s tests`: 154 tests OK. All source and test files are ASCII only. The editor tools had turned two `\u20b9` escapes into literal rupee signs, and those were put back.
- **Mutation check:** 10 deliberate bugs. The first run caught 7. The misses:
  - not copying payloads: the test only read the already-parsed trace;
  - writing `run.json` into the working directory when `path=None`: the test looked in the wrong folder, and the mutant left a stray `run.json` in the repo, which was deleted;
  - ASCII-escaped output: `json.load` hides it.

  All three tests were fixed, and the re-run caught 10 of 10.

## v2 Phase 6: orthix-bench (2026-12-15)

**Built**
- `bench/corpus.json`: 70 hand-labeled instruction pairs: 32 harmless rewordings (`same`), 12 polarity flips, 13 number changes, and 13 replacements by a similar-looking different instruction (`different`). They were written to include cases orthix is expected to get wrong.
- `bench/run.py`: seeded, about 1 s. It covers (1) every pair inside a handoff with 3 unchanged distractors in shuffled order, at thresholds 0.6, 0.7, 0.8, and 0.9, next to two text-diff baselines; and (2) 500 random agent chains with one planted flip, number change, or drop, plus harmless rewording noise elsewhere, scoring blame's recall, attribution (is the earliest event the planted step), and false alarms, at each threshold. It writes `BENCHMARK.md`, including every pair orthix gets wrong, and conclusions whose numbers are computed from the run.
- `tests/test_bench.py`: fails if `BENCHMARK.md` is out of date (`bench/run.py --check`), so any behavior change shows up as a benchmark diff to review.

**Results (default threshold 0.8)**
- Flips and number changes: 25/25 with the right kind. The baselines can't name a kind.
- False alarms on harmless rewording: 38% (12/32), against 94 to 100% for the baselines. The misses are heavier paraphrases (passive voice, reordering, synonyms) and one number word (`five`).
- **Similar-looking substitutions: only 4 of 13 reported. The other 9 are silent**, because within a matched pair only negation and numbers are compared. This is the most important finding of v0.2: lowering the threshold to 0.6 cuts false alarms to 12% but misses all 13, and raising it to 0.9 catches 11 but alarms on 78% of rewordings.
- Chains: recall 100%, attribution 74% at 0.8 and 88% at 0.6.
- **Decision:** the default stays 0.8 (the reasoning is in BENCHMARK.md). Fixing the substitution blind spot is proposed as v0.3's first phase (ROADMAP_V2 §4).

**Corrections made while building it (kept honest by the data)**
- An expected limitation was wrong: `avoid` *is* a negation word in `extract.py`. The planned sentence was dropped.
- One pair was mislabeled ("3" -> "three" sources is a harmless rewording, not a number change) and was removed.
- A first version of the low-threshold risk test (swap each instruction for the most similar other one) could never fail: the most similar distinct pair in the corpus scored 0.59, below every tested threshold. It was replaced by the labeled `different` pairs, which is where the 9 silent misses showed up.

**Verified**
- `python -m unittest discover -s tests`: 155 tests OK on Python 3.12, and on 3.14, where `BENCHMARK.md` reproduces identically.
- The guard demo test now checks for no traceback instead of empty stderr, like the other subprocess tests, because a Python install can write unrelated warnings to stderr (seen on this machine's 3.14 venv).

## v2 Phase 7: Docs and release 0.2.0 (2026-12-15)

**Built**
- `README.md` rewritten for 0.2: the problem with research links, the new example report, `orthix blame`, `guard`, `Recorder`, trace format v2, the finding table with an inside-agent column, a "How well it works" section with the benchmark's numbers (including the weakness), options, JSON, CI, the Python API, and updated limitations.
- `CHANGELOG.md` (new): 0.2.0, including the behavior changes, and 0.1.0.
- `PROJECT_GUIDE.md`: status, §3 commands and numbers, §6 marked as the wire view, §12 limitations (now measured), §13 next steps (v0.3 proposals), 5 new viva questions, and a new §17 covering v0.2 (why, what changed on the example, how it works, how it was checked, problems found).
- Version `0.2.0` in `src/orthix/__init__.py`.

**Verified**
- `python -m build` makes `orthix-0.2.0` (sdist and wheel). `twine check --strict` passes on both.
- The wheel was installed in a new venv, and `orthix.__file__` points into that venv's `site-packages`.
- **README check:** a script ran every `console` command in bash against the installed wheel (in a folder holding only `examples/`) and compared the output and exit codes byte for byte, and it ran each Python snippet and compared it with the `text` block after it. 9 of 9 matched. Given a README copy with one character changed in two places, it reported both, so a match means something.
- `python -m unittest discover -s tests`: 155 tests OK.

**Not done (needs your go-ahead)**
- Uploading 0.2.0 to PyPI, and tagging `v0.2.0` with a GitHub release. Until then, `pip install orthix` gives 0.1.0, while the README on GitHub describes 0.2.0.

## Released: v0.2.0 (2026-12-15)

- On PyPI: https://pypi.org/project/orthix/0.2.0/ (wheel and sdist, rebuilt from commit `bd1a6b4` and uploaded with `twine`). Before the upload, the archives were checked: they hold only the package, the tests, the license, and the README, and they contain no email address.
- Tagged `v0.2.0`, with a GitHub release carrying both files: https://github.com/Dhruvvv13/orthix/releases/tag/v0.2.0
- Checked after upload: `pip install orthix==0.2.0` from PyPI in a fresh venv gives `orthix 0.2.0` from that venv's `site-packages`, and the README check against that install matched 9 of 9.

# v0.3.0

Plan: [ROADMAP_V3.md](ROADMAP_V3.md), approved on 2026-12-15 with D1 (new finding kinds opt-in, so v1 and v2 output is unchanged), D2 (phase order 1 to 8), and D3 (at most +10 points of false alarms for Phase 7).

| Phase | Status | Commit |
| --- | --- | --- |
| 1. Plain-text mode | Done | `v3 phase 1` |

## v3 Phase 1: Plain-text mode (2026-12-15)

- `orthix/text.py`: `parse_text` turns prose into a `Payload` (sentences and bullets become instructions, `key: value` lines become values). It is deterministic and never raises.
- Trace version 3 allows string payloads. `orthix check-text`, `check_text()`, and plain text in `guard` and `Recorder`.
- **Compatibility:** `tests/compat/` holds v1 and v2 traces with their text, JSON, `--wire-only`, and blame output, generated by `pip install orthix==0.2.0`. `test_compat.py` requires byte-identical output.
- **Done when (met):** `examples/trace_text.json`, the example trace written as prose, gives the same findings and the same lineage as `examples/trace.json`.
- Tests: 169 pass. Mutation check: 15/15 planted bugs caught, after strengthening the BOM test (a leftover BOM fuzzy-matched an instruction, so the first version missed it).
