# orthix: Development Roadmap

## How work proceeds

- v0.1.0 is built in 7 phases. **Work stops after each phase for your approval.**
- Each phase ends with a short report: files changed, what was done, how to run and test it, and anything left incomplete.
- Each approved phase is committed as `phase N`. Nothing is pushed unless you ask.
- No phase adds a runtime dependency.

## 1. Folder structure (end of v0.1.0)

```
orthix/
├── pyproject.toml          metadata, console script "orthix", Python >=3.11, no dependencies
├── README.md               what it does, install, quick start, trace format summary
├── LICENSE                 to be chosen (MIT proposed)
├── .gitignore
├── PROJECT_ANALYSIS.md … DEVELOPMENT_ROADMAP.md   these blueprint docs (could move to docs/ later)
├── src/orthix/
│   ├── __init__.py         public API re-exports, __version__
│   ├── __main__.py         python -m orthix  ->  cli.main()
│   ├── model.py            dataclasses, parse_trace, load_trace, TraceError
│   ├── extract.py          normalize, numbers, is_negated, skeleton
│   ├── check.py            matching, rules, check_handoff, check_trace
│   └── cli.py              argparse, text/JSON rendering, exit codes
├── tests/
│   ├── test_extract.py     number formats, negation, skeletons
│   ├── test_model.py       valid traces, every validation error path
│   ├── test_check.py       each finding kind: fires / does not fire
│   └── test_cli.py         exit codes, stdin, --json, --ignore, golden output
├── examples/
│   ├── trace.json          the README example
│   └── trace.expected.txt  exact expected text report (golden)
└── .github/workflows/ci.yml  pip install -e . ; unittest on 3.11..newest (Ubuntu) + one Windows job
```

- **`src/` layout:** tests run against the installed package, not the working tree, which catches packaging mistakes. The cost is one rule: always `pip install -e .` before testing.
- **One file per responsibility:** the four modules map one-to-one to the components in ARCHITECTURE §2. There are no sub-packages until a module passes about 400 lines.
- **Tests mirror modules:** `test_<module>.py` for each, with no shared fixtures framework.
- **`examples/` is user-facing and tested:** the README example and the golden test use the same file, so the docs can't drift from the code.

## 2. v0.1.0 phases

### Phase 1: Skeleton and packaging (about 0.5 day)
- **Objective:** an installable package with a working, empty CLI.
- **Tasks:** `pyproject.toml`; `src/orthix/__init__.py` with `__version__`; `__main__.py`; `cli.py` with argparse and `--version`; one smoke test (`tests/test_cli.py`: `--version` exits `0`); CI workflow; `.gitignore`.
- **Done when:** in a clean venv, `pip install -e .` gives `orthix --version` and `python -m orthix --version`, both printing `orthix 0.1.0.dev0`; `python -m unittest discover -s tests` passes 1 test; CI is green. The smoke test is required because unittest exits `5` when it finds no tests, which fails CI.
- **Depends on:** nothing.

### Phase 2: `extract.py` (about 1 day)
- **Objective:** reliable text primitives.
- **Tasks:** `normalize`, `numbers`, `is_negated`, `skeleton`, with tests for every example in ARCHITECTURE §4.1, plus: `"-3"`, `"v2"` (gives `[2.0]`, a documented limitation), `"don't"`, `"never"`, `"not ... not"`, curly quotes and apostrophes, and numbers glued to words.
- **Done when:** every listed case is tested; the module imports nothing from orthix.
- **Depends on:** Phase 1.

### Phase 3: `check_handoff` (about 1.5 days)
- **Objective:** all ten rules for a single handoff.
- **Tasks:** the dataclasses in `model.py` (definitions only; parsing comes in Phase 4); the matcher with exact-skeleton shortcut and quick-ratio prefilter; rules in catalog order; stable ordering. Each kind gets at least one test that fires it and one near-miss test that doesn't (for example, a faithful rewording above the threshold gives no `lost_instruction`). Includes a one-off timing of the worst case from ARCHITECTURE §7.
- **Done when:** the rule catalog in ARCHITECTURE §4.3 is fully covered; an identical sent/received payload gives zero findings (tested); the measured worst case is reported in the phase report.
- **Depends on:** Phase 2.

### Phase 4: `load_trace`, `parse_trace`, `check_trace` (about 1 day)
- **Objective:** the trust boundary. Bad input never reaches the rules.
- **Tasks:** full validation per DATABASE_SCHEMA §1, including unknown-field rejection, duplicate ids, bool-vs-number, the version check, and `utf-8-sig` decoding. `TraceError` with path. `check_trace`.
- **Done when:** each validation rule has a test asserting the exact message path; a valid example round-trips.
- **Depends on:** Phase 3.

### Phase 5: CLI report, JSON, exit codes (about 1 day)
- **Objective:** the complete CLI contract in API_DESIGN §2.
- **Tasks:** text renderer; `--json` (JSON Lines); `--fail-on`; `--threshold`; `--ignore` with unknown-kind rejection; stdin `-`; load-all-before-output; stderr error format; exit codes `0`/`1`/`2`.
- **Done when:** a test covers each exit code and each flag; no traceback appears for any user error.
- **Depends on:** Phase 4.

### Phase 6: Example trace and golden test (about 0.5 day)
- **Objective:** documentation that is tested.
- **Tasks:** `examples/trace.json` that triggers every finding kind at least once across a few handoffs, plus one clean handoff; `trace.expected.txt`; a golden test that compares captured `cli.main` output exactly with the expected file (read with universal newlines, so it passes on Windows too).
- **Done when:** the golden test passes, and changing any rule's output breaks it.
- **Depends on:** Phase 5.

### Phase 7: README and release check (about 1 day)
- **Objective:** a release a stranger can use.
- **Tasks:** README (problem, install, quick start, trace format, finding kinds, exit codes, CI snippet, limitations); run every README snippet as written; `pip wheel . --no-deps -w dist`; install that wheel in a clean venv and run the example; set version `0.1.0`.
- **Done when:** a clean-venv install from the wheel reproduces the README output exactly. Publishing to PyPI happens only when you ask.
- **Depends on:** Phase 6.

**Estimate:** about 6.5 working days of build time, plus your review time between phases. Plan for 2 calendar weeks. Phases 3 and 4 carry the most risk: matching edge cases tend to surface there and push their tests back into Phase 2.

## 3. Later phases (each starts only when its trigger is seen)

| Phase | Adds | Trigger | Size |
| --- | --- | --- | --- |
| L1 | `[tool.orthix]` config, published JSON Schema for traces | Flags repeated across projects; a non-Python user wants to validate traces | S |
| L2 | `Recorder` helper, then one framework adapter | Writing trace JSON by hand is the main complaint; pick the framework users actually use | M |
| L3 | SQLite history (`orthix --save`, `orthix history`) | Users ask about trends across runs | M |
| L4 | `orthix[semantic]` embedding matcher; labeled golden set of 50+ pairs with precision and recall | Real paraphrase misses or false positives measured on real traces | M |
| L5 | HTTP service + PostgreSQL + API keys | More than one team needs a shared place to send traces | L |
| L6 | Dashboard | Reviewers who won't use the CLI | L |
| L7 | `orthix[llm]` free-text extraction with redaction | Users who cannot emit structured JSON, and a data policy that allows an external LLM | L |
| L8 | Cross-handoff checks (an instruction lost anywhere along the chain) | Per-handoff checks miss real incidents | M |

## 4. Technical challenges, risks, and limitations

| Risk or limitation | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| `difflib` misjudges paraphrases ("Cite 3+ sources" vs "Use at least three references") | High | Medium | Skeleton matching removes negation and number noise; `--threshold` lets users tune; `best_candidate` in detail makes misses easy to diagnose; L4 adds semantic matching once measured |
| Word numbers ("three") are not detected | High | Medium | Documented limitation. A small word-to-number map for one through twenty is a cheap later fix if requested. |
| Negation scope ("email no one except the manager", "unless approved") | Medium | High | Odd-count heuristic, documented with a `ponytail:` note. Tests pin the current behavior. Escalate to L4/L7 if it causes real misses. |
| Number noise (version strings, dates, ids inside instructions) | Medium | Medium | Only *changes* are flagged, so matching noise on both sides cancels out. Documented. |
| Units ignored ("500 USD" vs "500 EUR") | Medium | Medium | The unit word shows as a skeleton difference, which lowers the score. Named `values` are the recommended way to send amounts. |
| Users must emit structured JSON (adoption) | High | High | A minimal format where every payload field is optional; L2 recorder and adapter; clear validation errors |
| A typo in the trace silently checks nothing | Medium | High | Unknown fields rejected; `--ignore` rejects unknown kinds |
| False positives erode trust | Medium | High | Severity levels; `--ignore`; `added_value` set to `info`; every finding explains itself |
| Task identity depends on stable ids | Medium | Medium | Required `id`. Renamed ids show as `missing_task`, which is the honest result. |
| "Done" evidence is checked for presence, not truth | Certain | Medium | Stated in README. Validators per task type are a possible later plugin. |
| O(n·m) matching on large payloads | Low | Medium | Measured at about 40 µs per comparison. Exact-skeleton shortcut and quick-ratio prefilter keep it within target up to about 20 unmatched instructions per side. A token-index prefilter is noted for later. |
| Windows input encoding (PowerShell writes a UTF-8 BOM) | Medium | Medium | Decode as `utf-8-sig`; Windows CI job |
| Sensitive data in traces | Medium | High | orthix makes no network calls and writes no files; stored history (L3) keeps findings only, never payloads |
| Scope creep into an orchestrator | Medium | High | Non-goals in PROJECT_ANALYSIS; every later phase has a trigger |

## 5. Testing strategy

- **Unit:** every extract helper, every validation path, every finding kind (fires and doesn't fire).
- **Invariant:** for each test payload, checking it against itself gives no findings.
- **Golden:** the example trace's text output is compared byte for byte.
- **CLI:** run in-process through `cli.main(argv)` with captured stdout and stderr; one subprocess test checks the installed console script.
- **Matrix:** Python 3.11 through the newest stable release on Ubuntu, plus one Windows job, because line endings and encodings differ there.
- Coverage is reviewed, not gated: every branch in `check.py` and `model.py` should be exercised.

## 6. Decisions still open (none block Phase 1)

1. **License:** MIT proposed.
2. **Package name on PyPI:** `orthix`. Its availability should be checked before Phase 7.
3. **`BLUEPRINT.md`:** keep it as the long-term vision document, or delete it now that these files replace it?
