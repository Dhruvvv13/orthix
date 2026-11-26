# orthix: Technology Stack

Principle: **v1 has zero runtime dependencies and needs no build tools beyond `pip`.** A checker that people add to CI should install in seconds and never conflict with their own packages. Every technology below has one stated purpose. Anything without one was removed.

## v1 stack

| Need | Choice | Purpose | Rejected alternative |
| --- | --- | --- | --- |
| Language | Python 3.11+ | Most agent frameworks are Python, so users call orthix from their own tests. 3.10 reached end of life in October 2026. 3.11 also gives `tomllib` for the later config file. | TypeScript: smaller share of the agent ecosystem. |
| Data model | `dataclasses` (stdlib) | Typed, immutable (`frozen=True`) records for traces and findings. | Pydantic: a dependency for validation that takes about 60 lines by hand. |
| JSON | `json` (stdlib) | Read traces, write reports. | orjson: speed isn't a bottleneck. |
| Input validation | Hand-written checks in `model.py` | One small, fixed schema with path-qualified error messages. | jsonschema: a dependency, with error messages users find harder to read. |
| Text similarity | `difflib.SequenceMatcher` (stdlib) | Scores how close two instructions are. Deterministic. | rapidfuzz: faster, but not needed at v1 sizes. Embeddings: deferred until measured misses justify them. |
| Number and negation extraction | `re` (stdlib) | Finds numbers and negation words in instruction text. | spaCy and other NLP libraries: heavy, with no proven gain over regex. |
| Severity and kind names | Plain `str` constants | Serialize to JSON as-is; compared with `==`. | `Enum`/`StrEnum`: adds a type with no behavior to carry. |
| CLI | `argparse` (stdlib) | One command, six flags. | Typer or Click: dependencies with no gain at this size. |
| Packaging | `pyproject.toml`, `setuptools` backend | Installs the `orthix` console script. `pip` fetches the backend itself. The release wheel is built with `pip wheel . --no-deps -w dist`, so no `build` package is needed. | Poetry or Hatch: an extra tool for contributors. |
| Tests | `unittest` (stdlib) | `python -m unittest discover -s tests` needs no install. pytest also runs these tests for anyone who prefers it. | pytest as a requirement: one more install. |
| CI | GitHub Actions | Free for open source. Runs tests on Python 3.11 through the newest stable release on Ubuntu, and on one version on Windows (encoding and line endings differ there). | — |

**Removed in this revision:** `ruff`, which isn't needed to build, run, or test v1. It can be added when outside contributors arrive. `CHANGELOG.md` was also removed, since GitHub release notes cover v0.1.0.

### Stdlib modules and where they're used

| Module | Module file | Purpose |
| --- | --- | --- |
| `dataclasses` | `model.py` | `Trace`, `Handoff`, `Payload`, `Task`, `Finding` |
| `json` | `model.py`, `cli.py` | Parse traces, render JSON reports |
| `re` | `extract.py` | Numbers, negation tokens, normalization |
| `difflib` | `check.py` | Similarity between instruction skeletons |
| `argparse` | `cli.py` | Argument parsing |
| `sys` | `cli.py` | stdin bytes, stdout and stderr, exit codes |
| `unittest` | `tests/` | Tests |

## Later stack (added only when its trigger is met; see roadmap §3)

| Addition | Trigger | Choice |
| --- | --- | --- |
| Config file | Users repeat the same flags in many places | `tomllib` (stdlib) reading `[tool.orthix]` in `pyproject.toml` |
| Run history | Users ask "is this agent pair getting worse?" | `sqlite3` (stdlib), plain SQL, no ORM |
| Semantic matching | The labeled set shows `difflib` missing real paraphrases at a measured rate | Optional extra `orthix[semantic]` with an embedding model |
| Free-text extraction | Users cannot emit structured JSON, and their data policy allows an external LLM | Optional extra `orthix[llm]` with the Anthropic SDK, structured output, and redaction before sending |
| HTTP service | More than one team needs a shared place to send traces | FastAPI + Pydantic; SQLite first, PostgreSQL when it runs on more than one node |
| Dashboard | Reviewers who won't use the CLI | Server-rendered HTML from the same service |

Each is an optional extra or a separate package. `pip install orthix` stays dependency-free.
