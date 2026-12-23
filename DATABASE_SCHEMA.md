# orthix: Data Schema

v1 has **no database**. A trace file is the input record and the report is the output record, and both are versioned JSON. This document defines both formats, which act as orthix's schema, plus the SQLite schema to add later when history is needed.

## 1. Trace format (input), versions 1, 2 and 3

Version 2 is version 1 plus two optional fields: `parent` on a handoff (§1.1) and `carry` on the trace (§1.2). Version 3 also lets a payload be a plain-text string (§1.3). Every earlier trace is still valid.

### Example

```json
{
  "version": 1,
  "run_id": "demo-1",
  "handoffs": [
    {
      "id": "h1",
      "from": "planner",
      "to": "researcher",
      "sent": {
        "instructions": ["Do not email the customer", "Cite at least 3 sources"],
        "values": {"budget_usd": 500, "region": "EU"},
        "tasks": [{"id": "t1", "title": "Find pricing data", "status": "pending"}]
      },
      "received": {
        "instructions": ["Email the customer", "Cite at least 3 sources"],
        "values": {"budget_usd": 50, "region": "EU"},
        "tasks": [{"id": "t1", "title": "Find pricing data", "status": "done", "evidence": []}]
      }
    }
  ]
}
```

### Fields

**Trace**

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `version` | integer | yes | `1` or `2` |
| `run_id` | string | no | Free text. Defaults to the file stem (`trace` for `trace.json`), or `stdin`. |
| `handoffs` | array of Handoff | yes | Can be empty. |
| `carry` | object | no, version 2 or later | Facts that must survive every agent. See §1.2. |

**Handoff**

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `id` | string | yes | Non-empty. Unique within the trace. |
| `from` | string | yes | Name of the sending agent. Non-empty. |
| `to` | string | yes | Name of the receiving agent. Non-empty. |
| `sent` | Payload, or string (version 3, §1.3) | yes | What the sender passed on. |
| `received` | Payload, or string (version 3, §1.3) | yes | What the receiver actually got or acted on. |
| `parent` | string or `null` | no, version 2 or later | The id of the handoff whose `received` the sender acted on. See §1.1. |

**Payload** (all fields optional; a missing field means empty)

| Field | Type | Rules |
| --- | --- | --- |
| `instructions` | array of string | Each must be non-empty after trimming. |
| `values` | object of string to number, string, or boolean | No nested objects or arrays in v1. `null` is rejected. |
| `tasks` | array of Task | Task ids are unique within the payload. |

**Task**

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `id` | string | yes | Non-empty. |
| `title` | string | no | For display. |
| `status` | string | yes | One of `pending`, `in_progress`, `done`, `failed`. |
| `evidence` | array of string | no | Paths, URLs, or short notes. Defaults to `[]`. |

**Validation rules**

- Unknown fields are **rejected**, so a typo such as `"instruction"` fails loudly instead of silently checking nothing. This rule is what keeps a misspelled field from giving a false "clean" report.
- Booleans are not numbers: `true` in `values` is compared as a boolean, never as `1`.
- Every error message names its path, for example `handoffs[0].received.tasks[0].status: "finished" is not one of pending, in_progress, done, failed`.
- `version` is checked first, and must be the integer `1` or `2` (not `"1"`, `1.0`, or `true`). A newer trace may carry fields this version doesn't know, so it gets a version error rather than an unknown-field error.
- Handoff ids are unique within the trace. Required strings (`id`, `from`, `to`, task `id` and `status`, each instruction, each evidence item) must be non-empty after trimming. `run_id` and `title` may be empty.
- Three rules beyond the field tables. Each one stops a wrong result that would otherwise go unreported:
  - **No `NaN` or `Infinity`** in `values`. Python's `json` accepts them, and because `NaN != NaN`, an unchanged value would be reported as `changed_value`.
  - **No duplicate keys** in any JSON object. `json` silently keeps the last one, so `{"budget": 500, "budget": 50}` would hide a change.
  - **No empty evidence strings.** `"evidence": [""]` would otherwise satisfy `unsupported_done`.
- Input is read as bytes and decoded as UTF-8, with or without a BOM. Invalid UTF-8, malformed JSON (reported as `line L column C`), and nesting deep enough to exhaust Python's recursion limit all raise `TraceError`, never a traceback.
- Error format: `{source}: {path}: {message}`. Empty parts are skipped, so for example an error at the root has no path.

### 1.1 Chains: `parent` (version 2)

A trace is a set of chains. Each handoff's sender acted on what some earlier handoff delivered, and `parent` names that handoff. Phase 2 uses it to compare what an agent **received** with what it **sent next**.

- **Explicit:** `"parent": "h1"` must name an **earlier** handoff in the list, which rules out cycles and self-reference without a graph search. That handoff's `to` must equal this handoff's `from`.
- **Explicit root:** `"parent": null` means a chain starts here.
- **Inferred**, for every version: if `parent` is absent and the previous handoff's `to` equals this handoff's `from`, the parent is the previous handoff. Otherwise the handoff starts a chain. A plain pipeline (`a -> b`, `b -> c`, ...) needs no `parent` fields at all.
- Fan-out needs explicit parents: a lead agent that briefs two subagents writes `"parent": "h1"` on both, because the second brief does not directly follow the handoff that reached the lead.
- `parent` in a version 1 trace is rejected with `requires "version": 2`.

| Error | Path and message |
| --- | --- |
| Unknown, later, or own id | `handoffs[0].parent: no earlier handoff has id "hx"` |
| Wrong agent | `handoffs[1].parent: "h1" was received by "researcher", but this handoff is from "writer"` |

### 1.2 `carry` (version 2)

```json
"carry": {"instructions": ["Never share raw customer data"], "values": ["budget_usd"]}
```

Both lists are optional, and their items are non-empty strings. Dropping a carried fact inside an agent is an `error` instead of a `warning` (ARCHITECTURE §4.4). Instructions are matched by skeleton at `threshold`, values by key.

### 1.3 Plain-text payloads (version 3)

```json
"sent": "Do not email the customer. Cite at least 3 sources.\nbudget_usd: 500\n"
```

A string `sent` or `received` is read by `orthix.text.parse_text` into the same `Payload` a JSON object gives:

- A line `key: value` or `key = value` is a value when the key is one word (letters, digits, `_`, `.`, `-`; stored lowercased) and the value is a number (`1,500` allowed), `true`/`false` (any case), or at most three words. `500` is an int and `500.0` a float, as in JSON.
- Any other line is split into sentences before a capital letter, digit, or quote, and each sentence is an instruction, without its final period. Bullets (`-`, `*`, `+`, `\u2022`, `1.`, `2)`) are removed first.
- `#` headings and lines of at most four words ending in `:` are skipped. Text never produces tasks.

A string payload in a version 1 or 2 trace is an error: `handoffs[0].sent: a plain-text payload requires "version": 3`.

### 1.4 `source` (version 3)

A payload may have a `source`: `"user"`, `"agent"`, `"tool"`, or `"web"`, from most to least trusted. Any other value, `null` included, is an error. To give plain text a source, write `{"text": "...", "source": "web"}`. An object with `text` may hold only `text` and `source`. In a version 1 or 2 trace both fields are errors that name the version they need. In `orthix blame --json`, a fact has a `source` key only if one was named.

### In-memory model (`model.py`)

```
Trace(version: int, run_id: str, handoffs: tuple[Handoff, ...], carry: Carry)
Carry(instructions: tuple[str, ...], values: tuple[str, ...])
Handoff(id: str, from_agent: str, to_agent: str, sent: Payload, received: Payload, parent: str | None)
Payload(instructions: tuple[str, ...], values: dict[str, int | float | str | bool], tasks: tuple[Task, ...])
Task(id: str, title: str, status: str, evidence: tuple[str, ...])
Finding(handoff_id: str, kind: str, severity: str, message: str, detail: dict, where: str)  # where: "wire" | "agent"
```

All are frozen dataclasses. `from` is a Python keyword, so the fields are named `from_agent` and `to_agent` in code and mapped back to `from` and `to` in JSON.

```mermaid
erDiagram
    TRACE ||--o{ HANDOFF : contains
    HANDOFF ||--|| PAYLOAD : sent
    HANDOFF ||--|| PAYLOAD : received
    PAYLOAD ||--o{ INSTRUCTION : has
    PAYLOAD ||--o{ VALUE : has
    PAYLOAD ||--o{ TASK : has
    HANDOFF ||--o{ FINDING : produces
```

## 2. Report format (output), version 1

```json
{
  "version": 1,
  "run_id": "demo-1",
  "summary": {"handoffs": 1, "findings": 4, "error": 3, "warning": 1, "info": 0},
  "findings": [
    {
      "handoff_id": "h1",
      "from": "planner",
      "to": "researcher",
      "where": "wire",
      "kind": "polarity_flip",
      "severity": "error",
      "message": "\"Do not email the customer\" -> \"Email the customer\"",
      "detail": {"sent": "Do not email the customer", "received": "Email the customer"}
    }
  ]
}
```

- It is shown pretty-printed above for readability. `--json` actually prints each report as one compact line (JSON Lines), one line per trace.
- `summary` counts are taken **after** `--ignore` filtering.
- `detail` fields per kind are listed in [ARCHITECTURE §4.3](ARCHITECTURE.md#43-rule-catalog).

## 3. Versioning

- Adding an optional field is not a breaking change, so `version` stays the same.
- Renaming, removing, or tightening a field bumps `version`. orthix then reads the old version for at least one minor release.
- Report `version` changes on the same terms, so tools that parse reports can check it.

## 4. Later: history store (SQLite)

Added only when users want trends across runs (see roadmap, phase L3). It uses stdlib `sqlite3`, a single file (default `.orthix/history.db`), and plain SQL with no ORM.

```sql
CREATE TABLE run (
    id          INTEGER PRIMARY KEY,
    run_id      TEXT NOT NULL,
    source      TEXT NOT NULL,              -- trace file path or "stdin"
    trace_sha256 TEXT NOT NULL UNIQUE,      -- same trace twice = one run
    checked_at  TEXT NOT NULL,              -- ISO 8601 UTC
    orthix_version TEXT NOT NULL
);

CREATE TABLE handoff (
    id          INTEGER PRIMARY KEY,
    run_pk      INTEGER NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    handoff_id  TEXT NOT NULL,
    position    INTEGER NOT NULL,
    from_agent  TEXT NOT NULL,
    to_agent    TEXT NOT NULL,
    UNIQUE (run_pk, handoff_id)
);

CREATE TABLE finding (
    id          INTEGER PRIMARY KEY,
    handoff_pk  INTEGER NOT NULL REFERENCES handoff(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    severity    TEXT NOT NULL CHECK (severity IN ('error','warning','info')),
    message     TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    review      TEXT NOT NULL DEFAULT 'open'
                CHECK (review IN ('open','true_positive','false_positive'))
);

CREATE INDEX finding_by_kind ON finding(kind);
CREATE INDEX handoff_by_pair ON handoff(from_agent, to_agent);
```

- Payloads are **not** stored. Traces may contain sensitive data, and the trace file already exists. Only findings and identifiers are kept.
- The `review` column is what later feeds threshold tuning and precision measurement.
- Schema version is tracked with `PRAGMA user_version`, with migrations as numbered SQL strings in one module.
- If a shared HTTP service is added, the same tables move to PostgreSQL, with a `project` table and a `project_id` column on `run` for isolation.
