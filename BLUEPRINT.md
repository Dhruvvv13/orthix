# Agent Handoff Checker: Project Blueprint (DRAFT for review)

Status: planning only. No implementation until this blueprint is approved.
Current state: a Phase 0 prototype exists (`handoff_checker/`, 13 tests) that compares
structured JSON handoffs with deterministic rules. This blueprint covers taking it to a
production-ready tool.

---

## Phase 1: Project Understanding

**1. The project in my own words.**
Multi-agent systems pass work between agents: a planner hands a task to a researcher, who
hands data to a writer, and so on. Each hand-off is a lossy copy. Instructions get dropped or
softened ("do not email" becomes "email"), numbers change in transit (500 becomes 50), and
tasks are reported as done without evidence. The handoff checker sits at each boundary,
compares what was sent with what was received, and reports the differences as findings
with severity levels. It can run as a library, a CLI, a CI gate, or a service.

**2. Main problem solved.**
Silent distortion between agents. Today these errors surface only when a downstream result is
wrong, often far from the cause, and they are hard to reproduce. The tool makes them visible
at the exact boundary where they happen.

**3. Purpose and expected outcome.**
- Detect handoff errors deterministically, with an explainable reason for each.
- Block or flag bad handoffs before they propagate (optional real-time gate).
- Build a history that shows which agent pairs lose information most often.
- Success looks like: fewer downstream failures traced to handoffs, and faster root-cause
  analysis when they do happen.

**4. Target users.**
- **Primary:** developers building multi-agent applications who need tests and runtime checks.
- **Secondary:** QA and reliability engineers reviewing agent runs.
- **Tertiary:** team leads who want a dashboard of handoff quality over time.

**5. Features.**

Core (v1):
- Structured handoff comparison (already in the prototype): instructions, named numbers, tasks.
- Free-text handoff support: extract instructions, numbers, and task status from raw messages.
- Findings with kind, severity, message, and detail. Exit codes for pipelines.
- CLI for files and CI; Python library for in-process checks.
- Persistent storage of handoffs and findings, so runs can be compared later.
- HTTP API for ingesting handoffs from running agents.
- Configurable rules: similarity threshold, which checks to enable, severity overrides.

Additional (later):
- Semantic instruction matching using embeddings (replaces or supplements `difflib`).
- Web dashboard: handoff timeline, diff view, trend charts by agent pair.
- Framework adapters (LangGraph, CrewAI, OpenAI Agents SDK, custom) that capture handoffs
  automatically.
- Alerts (Slack, email, webhook) on error-level findings.
- Evaluation mode: score a checker's accuracy against a labeled set of handoffs.

**6. Complete user workflow.**

*Developer, offline:*
1. Record a sample run as JSON (or from a framework adapter).
2. Run `handoff-check sent.json received.json` locally; read findings.
3. Adjust the agent prompt or code; rerun until clean.
4. Commit a golden handoff as a regression test.

*Developer or ops, in production:*
1. Each agent's SDK wrapper posts the sent payload to the service before handing off.
2. The receiving agent posts what it actually got (and what it reports back).
3. The service runs the checks, stores results, and returns findings.
4. Optional: the agent pauses or retries when an error-level finding is returned.
5. Errors appear on the dashboard and trigger an alert if configured.

*QA, reviewing:*
1. Open a run in the dashboard, see the timeline of handoffs.
2. Click a finding to see the sent vs received diff.
3. Mark the finding as a true or false positive (feeds evaluation later).

---

## Phase 2: Technical Analysis

**1. Recommended stack.**

| Layer | Choice (v1) | Alternative considered | Why |
| --- | --- | --- | --- |
| Language | Python 3.12+ | TypeScript | Existing prototype is Python; the agent ecosystem is mostly Python. |
| Schemas and validation | Pydantic v2 | dataclasses + manual checks | Validates incoming JSON at the API boundary; generates JSON Schema for SDKs. |
| CLI | Typer | argparse | Less boilerplate; same entry point reused by the service. |
| HTTP API | FastAPI | Flask | Typed request models, async I/O for LLM calls, OpenAPI docs for free. |
| Database | SQLite (dev and single-node), PostgreSQL (production) | MongoDB | Relational data (handoff, item, finding); SQLAlchemy keeps both engines on one code path. |
| ORM and migrations | SQLAlchemy 2.x + Alembic | raw SQL | Standard, well-understood migrations. |
| LLM extraction | Anthropic API, structured output | Local open-source model | Best accuracy for messy text; swappable behind an interface. |
| Text matching | `difflib` now; embeddings in a later phase | fuzzy libs | No dependencies in v1; embeddings only when measured accuracy demands them. |
| Frontend (later) | Server-rendered templates first; React only if the dashboard needs interactivity | SPA from day one | Avoid a second codebase until a real need exists. |
| Testing | pytest, hypothesis (property tests), a labeled golden set | unit tests only | The checker is a rules engine; golden cases catch regressions. |
| Packaging | `pyproject.toml`, Docker image | — | Standard; one image for API and worker. |
| Observability | structlog + OpenTelemetry (later) | print logging | Needed once the service runs in production. |

**2. Why these choices, and trade-offs.**
- **Python and FastAPI** keep the library, CLI, and service in one language. Trade-off: teams
  on other stacks need an HTTP client, which the API already supports.
- **Pydantic** is the single source of truth for the handoff format. Trade-off: schema changes
  need migrations of stored data (versioned schemas handle this).
- **SQLite then PostgreSQL** avoids running a database server for early users. Trade-off: two
  engines to test; SQLAlchemy and CI run both.
- **LLM extraction is optional.** Deterministic rules for structured input remain the core.
  Trade-off: free-text checking depends on an LLM, which adds cost, latency, and a source of
  its own errors. Mitigation: extracted items are shown alongside the source text, and the
  extraction prompt and model version are stored with each record.
- **No frontend in v1.** A CLI, API, and JSON reports cover the first users. Trade-off: no
  visual timeline until Phase 5.

**3. Required libraries.**

Runtime: `pydantic`, `fastapi`, `uvicorn`, `sqlalchemy`, `alembic`, `typer`, `anthropic`
(extraction only), `httpx`.
Development: `pytest`, `pytest-cov`, `hypothesis`, `ruff`, `mypy`.
Optional later: `sentence-transformers` or an embeddings API, `opentelemetry-*`.

**4. External APIs and integrations.**
- Anthropic API for extraction (optional, behind a flag).
- Optional alerting: Slack incoming webhooks, email (SMTP or a provider).
- Framework adapters (later): LangGraph, CrewAI, OpenAI Agents SDK hooks.
- No payment, identity, or other third-party services in v1.

**5. Technical challenges and limitations.**
- **Matching meaning, not text.** `difflib` misses paraphrases and flags faithful rewrites. A
  shared-intent matcher (embeddings, then an LLM judge for close cases) is the long-term fix.
- **Extraction reliability.** An LLM may miss an instruction or invent a number. Mitigation:
  compare extraction output against a labeled set; report extraction confidence; keep the
  raw text next to every finding.
- **Negation and numeric edge cases.** "Not", "except", "unless", "at least 5", "5-10",
  "$1,200", "1.2k". Each needs explicit tests.
- **Ambiguous task identity.** Agents may rename tasks. Matching task IDs works only when both
  sides use them. Free-text tasks need the same matcher as instructions.
- **Latency in a live gate.** An LLM call per handoff adds seconds. Rules-only checks must stay
  under about 50 ms; LLM checks run async unless the user opts into blocking.
- **Definition of "done".** Evidence formats vary (file path, URL, test output, free text).
  The checker can verify presence of evidence, not correctness, unless a validator is
  supplied per task type.

**6. Security, scalability, performance.**

*Security:*
- Handoffs can contain customer data and secrets. Redact configured patterns (keys, emails,
  card numbers) before storage and before any LLM call.
- API authentication with per-project API keys (hashed at rest); TLS terminated at the load
  balancer.
- Per-project data isolation in the database; every query scoped by project ID.
- Rate limits on ingestion; payload size limits (default 1 MB).
- Secrets only from environment or a secrets manager, never in the repo.
- LLM prompt-injection: handoff text is untrusted data. The extraction prompt treats it as
  content to analyze, and extracted output is validated against a strict schema, never
  executed.

*Scalability:*
- Stateless API pods; state in PostgreSQL. Horizontal scaling is straightforward.
- Heavy work (LLM extraction, embeddings) runs in a background worker queue, not in the
  request path.
- Partition or archive findings by month once volume is large.

*Performance targets (v1):*
- Rules-only check of a typical handoff (under 50 items): under 50 ms p95.
- Ingest endpoint p95 under 200 ms when extraction is disabled.
- Extraction is async; target completion under 10 s p95 for a typical message.

---

## Phase 3: System Architecture

**1. Components.**
- **SDK / client:** thin wrapper that posts handoffs; no logic beyond serialization and retry.
- **API service (FastAPI):** authentication, validation, ingestion, query endpoints.
- **Normalizer:** converts structured or free-text input into the internal `Handoff` model.
- **Extractor:** LLM-based extraction of instructions, numbers, and tasks from free text.
- **Comparison engine:** the rules (lost instruction, polarity, numbers, tasks, done-evidence),
  pure functions with no I/O.
- **Matcher:** text similarity now; pluggable semantic matcher later.
- **Store:** repository layer over PostgreSQL/SQLite.
- **Worker:** runs extraction and any slow checks from a queue.
- **CLI:** same comparison engine, file-based input.
- **Dashboard (later):** read-only views over the API.

**2. Communication.**
- Agent code to API: HTTPS JSON, via the SDK.
- API to worker: a job table in PostgreSQL (simplest queue) or Redis/RQ if volume requires it.
- API to LLM provider: HTTPS, with timeouts and retries.
- CLI and tests call the comparison engine directly, with no network.

**3. Data flow, input to output.**

1. Agent calls `record_handoff(sent=...)`; SDK POSTs it; API stores a `handoff` row with status
   `awaiting_received`.
2. Receiving agent calls `record_received(handoff_id, received=...)`.
3. Normalizer converts both sides to `Handoff`. Structured input skips extraction.
4. If free text, the worker runs the Extractor and stores extracted items with the source span.
5. Comparison engine runs rules and returns findings.
6. Findings are stored; handoff status becomes `checked`.
7. Response returns findings. Gate mode can block the receiving agent on error-level findings.
8. Dashboard, alerts, and CI read stored findings.

**4. Backend architecture and modules.**

```
api/           HTTP layer: routes, auth, request and response models
services/      use cases: ingest, record_received, run_check, query_runs
engine/        pure comparison logic: rules, matcher, polarity, numbers
extract/       LLM extraction: prompts, client wrapper, output validation
store/         repositories and SQLAlchemy models
worker/        queue consumer, retry policy
redact/        pattern-based redaction applied before storage and LLM calls
config/        settings loaded from environment
cli/           command-line entry point
```

Dependency rule: `engine/` imports nothing from the rest of the app. `api/` and `cli/` call
`services/`; `services/` orchestrates `engine/`, `extract/`, and `store/`. This keeps the
core testable without a database or network.

**5. Database structure.**

```
project        id, name, api_key_hash, created_at
handoff        id, project_id, run_id, from_agent, to_agent, status,
               schema_version, created_at, checked_at
sent_payload   handoff_id (PK, FK), raw_json, redacted_json
received_payload handoff_id (PK, FK), raw_json, redacted_json
extracted_item id, handoff_id, side (sent|received), kind (instruction|number|task),
               key, value, source_span, extractor_version, confidence
finding        id, handoff_id, kind, severity, message, detail_json,
               review_status (open|true_positive|false_positive), created_at
rule_config    project_id, rule_name, enabled, severity_override, threshold
job            id, handoff_id, type, status, attempts, run_after, error
```

Relationships: a project has many handoffs; a handoff has one sent and one received payload,
many extracted items, and many findings. Indexes on `(project_id, created_at)`,
`(handoff_id)`, and `(run_id)`.

**6. Important API endpoints.**

| Method and path | Purpose |
| --- | --- |
| `POST /v1/handoffs` | Record the sent side; returns `handoff_id` |
| `POST /v1/handoffs/{id}/received` | Record the received side; triggers checking |
| `GET /v1/handoffs/{id}` | Handoff status, payloads, extracted items |
| `GET /v1/handoffs/{id}/findings` | Findings for one handoff |
| `POST /v1/checks` | Stateless check of two payloads; nothing stored (for CI and tests) |
| `GET /v1/runs/{run_id}/handoffs` | All handoffs in one agent run, in order |
| `PATCH /v1/findings/{id}` | Set review status (true or false positive) |
| `GET /v1/health` | Liveness and readiness |

Versioning: all routes under `/v1`. Breaking changes go to `/v2`.

**7. Architecture diagram.**

```mermaid
flowchart LR
    subgraph Agents
        A1[Sending agent] --> SDK1[SDK]
        A2[Receiving agent] --> SDK2[SDK]
    end

    CLI[CLI: handoff-check] --> ENG
    CI[CI pipeline] --> CLI

    SDK1 -- POST sent --> API
    SDK2 -- POST received --> API

    subgraph Service
        API[FastAPI service] --> SVC[Services]
        SVC --> NORM[Normalizer]
        NORM --> EXT[Extractor]
        SVC --> ENG[Comparison engine]
        SVC --> STORE[(PostgreSQL / SQLite)]
        SVC --> Q[Job queue table]
        WK[Worker] --> Q
        WK --> EXT
        WK --> STORE
    end

    EXT -- HTTPS --> LLM[LLM API]
    SVC -- webhook --> ALERT[Slack / email]
    DASH[Dashboard - later] --> API
```

---

## Phase 4: Project Structure

```
handoff-checker/
├── pyproject.toml              package metadata, dependencies, tool config
├── README.md                   what it does, quick start
├── BLUEPRINT.md                this document
├── Dockerfile                  one image for API and worker
├── docker-compose.yml          API, worker, PostgreSQL for local development
├── .env.example                documented environment variables (no secrets)
├── src/handoff_checker/
│   ├── __init__.py             public library API
│   ├── __main__.py             python -m handoff_checker
│   ├── engine/                 pure comparison logic (no I/O)
│   │   ├── models.py           Handoff, Task, Finding, Severity
│   │   ├── rules.py            one function per rule
│   │   ├── matcher.py          text similarity; semantic matcher later
│   │   ├── polarity.py         negation detection
│   │   ├── numbers.py          number extraction and comparison
│   │   └── engine.py           runs enabled rules, applies severity overrides
│   ├── extract/                LLM extraction
│   │   ├── prompts/            versioned prompt text files
│   │   ├── client.py           provider wrapper, timeouts, retries
│   │   └── extractor.py        validates output against schema
│   ├── services/               use cases; orchestrate engine, extract, store
│   │   ├── ingest.py
│   │   ├── checking.py
│   │   └── queries.py
│   ├── api/                    HTTP layer only
│   │   ├── app.py              FastAPI app factory
│   │   ├── routes/             handoffs.py, findings.py, checks.py, health.py
│   │   ├── schemas.py          request and response models
│   │   └── auth.py             API key verification
│   ├── store/                  persistence only
│   │   ├── models.py           SQLAlchemy models
│   │   ├── repositories.py     data access functions
│   │   ├── session.py          engine and session factory
│   │   └── migrations/         Alembic
│   ├── worker/
│   │   ├── runner.py           polls the job table
│   │   └── retry.py            backoff policy
│   ├── redact/
│   │   └── patterns.py         configured redaction rules
│   ├── config/
│   │   └── settings.py         typed settings from environment
│   └── cli/
│       └── main.py             Typer commands: check, serve, worker
├── tests/
│   ├── unit/                   engine rules, polarity, numbers, redaction
│   ├── property/               hypothesis tests for the matcher and numbers
│   ├── integration/            API plus database, runs against SQLite and PostgreSQL
│   ├── golden/                 labeled handoff pairs with expected findings
│   └── fixtures/
├── examples/                   sample handoffs for docs and demos
└── .github/workflows/ci.yml    lint, type check, tests, golden set
```

**What each part does.**
- `engine/` holds all judgment about whether a handoff is correct. It has no database, network,
  or framework imports, so it is fast and easy to test exhaustively.
- `extract/` is the only code that talks to an LLM. Swapping providers touches one file.
- `services/` is the only place where the engine, extractor, and store are combined. Business
  flow lives here, not in routes.
- `api/` parses requests, checks auth, calls services, and shapes responses. No logic.
- `store/` is the only code that writes SQL. Migrations live here.
- `config/` is the only place that reads environment variables.
- `golden/` is a labeled test set. Each case is a pair of handoffs and the findings a human
  expects. It guards against regressions in both rules and extraction.

**How modules interact.** `api` and `cli` → `services` → (`engine`, `extract`, `store`). The
worker calls `services.checking` for jobs. `engine` is a leaf dependency.

---

## Phase 5: Development Roadmap

Each phase lists objectives, tasks, output, dependencies, and completion criteria. Phases 1-4 can
partly overlap; estimates assume one developer and are rough.

**Phase 1: Environment and project setup (about 2 days).**
- Objectives: a reproducible project skeleton with quality gates.
- Tasks: move prototype into `src/` layout; `pyproject.toml`; ruff, mypy, pytest in CI;
  pre-commit hooks; Dockerfile skeleton; `.env.example`.
- Output: green CI on an empty-but-structured project.
- Dependencies: none.
- Completion: `pip install -e .` works; CI runs lint, types, and tests on each push.

**Phase 2: Backend development (about 1 week).**
- Objectives: a running API skeleton with auth and health checks.
- Tasks: FastAPI app factory; routes stubbed; API key auth; request size limit; structured
  logging; config loading.
- Output: `/v1/health` and authenticated stub routes with OpenAPI docs.
- Dependencies: Phase 1.
- Completion: integration tests pass for auth success, auth failure, and oversize payload.

**Phase 3: Database implementation (about 4-5 days).**
- Objectives: persistent handoffs, payloads, extracted items, and findings.
- Tasks: SQLAlchemy models per the schema in Phase 3; Alembic initial migration; repositories;
  indexes; run the same tests against SQLite and PostgreSQL.
- Output: migrations and repository layer with tests.
- Dependencies: Phase 2.
- Completion: migrations apply up and down on both engines; repository tests pass; project
  scoping enforced on every query (tested with two projects).

**Phase 4: Core functionality (about 2 weeks).**
- Objectives: the checking pipeline end to end for structured input, then free text.
- Tasks:
  - Move existing rules into `engine/rules.py`; add polarity and number edge cases with tests.
  - Ingest and received endpoints; status transitions.
  - `POST /v1/checks` stateless path.
  - Redaction before storage.
  - Extraction module behind an interface, with a stub implementation for tests.
  - Real LLM extraction with a versioned prompt and output validation.
  - Worker to run extraction asynchronously.
  - Golden set of at least 50 labeled pairs.
- Output: working service and CLI for both input types; measured accuracy on the golden set.
- Dependencies: Phase 3; LLM access and an approved data-handling policy (see questions).
- Completion: golden set passes at an agreed threshold (proposed: 90% of expected findings
  found, under 10% false errors); redaction tests cover the defined patterns.

**Phase 5: Frontend development (optional, about 2 weeks; only if approved).**
- Objectives: a read-only dashboard for runs, timelines, and diffs.
- Tasks: run list; run timeline; handoff diff view; trend chart by agent pair; review-status
  controls.
- Output: web UI served by the API.
- Dependencies: Phase 4 API stable.
- Completion: a QA user can open a run, read a finding, and mark it reviewed, without the CLI.

**Phase 6: Integration (about 1 week).**
- Objectives: agents can use the checker with minimal code.
- Tasks: Python SDK with retry and timeout; one reference adapter (framework to be chosen);
  CI action or example workflow; alert webhook for error-level findings.
- Output: SDK package, example agent integration, example CI workflow.
- Dependencies: Phase 4; framework choice (see questions).
- Completion: an example two-agent app records handoffs and fails CI on a seeded bug.

**Phase 7: Testing and debugging (about 1 week, overlaps with 4-6).**
- Objectives: confidence in correctness, performance, and security.
- Tasks: property tests for matcher and number handling; load test ingest and check;
  security review of auth and redaction; prompt-injection tests on extraction; fix findings.
- Output: test report, load-test numbers against the targets in Phase 2, security checklist.
- Dependencies: Phases 4-6.
- Completion: no open high-severity issues; performance targets met or the gap documented with
  a plan.

**Phase 8: Optimization and deployment (about 1 week).**
- Objectives: production-ready hosting and operations.
- Tasks: production Docker image; deploy API, worker, and PostgreSQL to the chosen platform;
  backups; monitoring and alerts; runbook; cost controls for LLM calls (caching by payload hash,
  per-project budgets).
- Output: live environment, runbook, dashboards.
- Dependencies: Phase 7.
- Completion: a deploy-and-rollback drill completed; backups verified by restore; on-call
  runbook reviewed.

---

## Phase 6: Risk Analysis

| Risk | Area | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| Extraction misses or invents items | LLM extraction | High | High | Golden set with measured accuracy; show source spans; store extractor version; human review status on findings |
| `difflib` misjudges paraphrases | Matcher | High | Medium | Pluggable matcher; semantic matching in a later phase; tune threshold on golden set |
| Negation and number edge cases ("unless", "5-10", "$1.2k") | Rules | High | High | Explicit test corpus; property tests; conservative default (flag when unsure) |
| Sensitive data leaks into storage or LLM provider | Security and privacy | Medium | High | Redaction before storage and before any LLM call; configurable patterns; data retention limits; written data-handling policy |
| Prompt injection through handoff content | Extraction | Medium | High | Treat content as data; strict output schema; no tool use in the extraction call; injection tests in the golden set |
| Unauthorized access across projects | API and store | Low | High | Hashed API keys; project scoping on every query; isolation tests |
| LLM latency makes a live gate too slow | Performance | High | Medium | Rules-only gate by default; LLM checks async; caching by payload hash |
| LLM cost grows with volume | Operations | Medium | Medium | Per-project budgets; skip extraction for structured input; batch where possible |
| Schema changes break stored data | Data model | Medium | Medium | Schema version on every handoff; migration tests; read old versions in the engine |
| Definition of "done" varies by task type | Domain | High | Medium | Start with evidence-presence checks; add per-type validators as plugins; document the limit |
| Adoption: teams won't instrument their agents | Product | Medium | High | Offline CLI first; one-line SDK wrapper; reference adapter; CI example |
| False positives erode trust | Product | High | High | Severity levels; review status feeds back into thresholds; start with rules that have high precision |
| Scope creep into a full agent framework | Overengineering | Medium | High | This is a checker, not an orchestrator; decline features that run agents |

**Areas that may need a different approach.**
- **Semantic matching.** If `difflib` plus negation rules leave too many errors, use an
  embedding model for candidate matches, and an LLM judge only for borderline scores. Measure
  each step on the golden set before adding it.
- **Blocking gate.** Blocking an agent on an LLM judgment is risky. Default to rules-only
  blocking; surface LLM findings as warnings unless a team opts in.
- **Free-text tasks.** Matching task status from prose is hard. An alternative is requiring
  agents to emit structured task updates; the checker then stays deterministic. This is a
  product decision (see questions).

---

## Phase 7: Final Project Blueprint

**1. Final technology stack.** As in the Phase 2 table: Python 3.12+, Pydantic v2, FastAPI,
SQLAlchemy 2 with Alembic, PostgreSQL (SQLite for dev), Typer, Anthropic API for optional
extraction, pytest and hypothesis, ruff and mypy, Docker. Frontend deferred.

**2. Complete system architecture.** As in Phase 3: SDK, API, normalizer, extractor, comparison
engine, matcher, store, worker, CLI, and later dashboard. Diagram in Phase 3.

**3. Complete folder structure.** As in Phase 4.

**4. Core features and implementation approach.**

| Feature | Approach |
| --- | --- |
| Structured comparison | Pure rules in `engine/`; already prototyped |
| Free-text comparison | Extractor produces the same `Handoff` model; then the same rules run |
| Lost instructions | Matcher finds best candidate; polarity and number checks run on the matched pair |
| Changed or missing numbers | Named values by key; numbers in text by token comparison |
| Unsupported "done" | Evidence presence per task; per-type validators as plugins later |
| Ingest and check API | Services orchestrate; worker runs slow paths |
| Persistence and history | PostgreSQL with project scoping; findings reviewable |
| CI gate | CLI exit codes; stateless `/v1/checks` |
| Live gate | Rules-only by default; SDK retry and timeout; opt-in blocking |
| Alerts | Webhook on error-level findings, with rate limiting |
| Redaction | Configured patterns applied before storage and LLM calls |

**5. Development roadmap.** As in Phase 5. Phases 1-4 form the first usable release; Phase 5 is
optional.

**6. Testing strategy.**
- **Unit:** every rule with positive and negative cases; polarity and number edge cases.
- **Property:** hypothesis generates random instructions and number strings; checks invariants
  (identical input yields no findings; numbers round-trip).
- **Golden set:** at least 50 labeled handoff pairs, growing from real incidents. Measures
  precision and recall; runs in CI; regressions block merges.
- **Integration:** API against SQLite and PostgreSQL; auth, scoping, migrations.
- **Extraction:** recorded responses for CI (no live API calls); a separate scheduled job runs
  live extraction against the golden set.
- **Load and security:** load test of ingest and check; prompt-injection cases; dependency scan.
- **Coverage target:** 90% on `engine/`; 80% overall.

**7. Deployment strategy.**
- One Docker image; two processes (API, worker).
- Staging and production environments with separate databases and API keys.
- Database migrations run as a separate release step, before the new API version starts.
- Rolling deploys; rollback by redeploying the previous image (migrations are backward
  compatible for one version).
- Secrets from the platform's secret store; LLM budgets and per-project limits configured
  per environment.
- Monitoring: request latency, error rate, queue depth, extraction failures, LLM cost per day.

**8. Future improvements.**
- Semantic and LLM-judge matching for paraphrases.
- Per-task-type validators (for example, verify a CSV export exists and has the expected row count).
- Framework adapters beyond the reference one.
- Dashboard with trends and agent-pair comparison.
- Automatic learning from review status to tune thresholds.
- Multi-region deployment, if customers need data residency.
- Support for streaming handoffs (partial messages).

---

## Assumptions (please confirm or correct)

1. The tool is a checker only; it does not run, route, or orchestrate agents.
2. Python is the primary language, for the library, service, and CLI.
3. v1 is for internal use or a small number of teams; multi-tenant SaaS is out of scope for now.
4. Handoff content may be sent to an external LLM provider only if redacted and only when the
   team opts in. Structured input never needs an LLM.
5. Data retention defaults to 30 days, configurable.
6. No frontend in v1.
7. Expected volume: thousands of handoffs per day or fewer; not millions.
8. Deployment on a standard cloud platform with managed PostgreSQL and containers.

---

## Open questions (needed before finalizing)

1. **Agent framework.** Which frameworks do your agents use (LangGraph, CrewAI, OpenAI Agents SDK,
   custom code)? This decides the first adapter in Phase 6.
2. **Input format.** Will agents send structured payloads (we can require them), or raw
   messages (needs the LLM extraction path)? Requiring structure is cheaper and more reliable.
3. **LLM use and data policy.** Is sending handoff content to an external LLM API acceptable,
   after redaction? If not, do we use a self-hosted model or stay rules-only?
4. **Deployment and hosting.** Which cloud or platform, and is there an existing PostgreSQL or
   container setup to reuse?
5. **Users and access.** Single team, several teams in one organization, or external customers?
   This decides whether we need real multi-tenant isolation and SSO in v1.
6. **Mode of use.** Post-hoc audit, live gate that can block agents, or both? Blocking changes
   the design significantly.
7. **Volume.** Roughly how many handoffs per day, and how many agent pairs?
8. **Frontend.** Is the dashboard needed for the first release, or is the CLI and API enough?
9. **Task statuses.** Do your agents report task status in structured form? If not, should we
   ask them to, or accept free-text status with an LLM?
10. **Team and timeline.** Who builds this, and is there a target date for a first usable
    release? This affects whether we drop the optional phases.
11. **Retention and compliance.** Any regulatory requirements (GDPR, SOC 2, HIPAA) that change
    retention or redaction rules?

---

## Decision points for your approval

- Confirm the stack in Phase 2, or name changes (for example, a required language or database).
- Choose the mode of use (audit, live gate, or both) before Phase 4 starts.
- Confirm whether the frontend (Phase 5) is in scope.
- Confirm the golden-set accuracy threshold (proposed: 90% of expected findings found, under 10%
  false errors).

Once you approve this blueprint and answer the open questions, I will start with Phase 1.
