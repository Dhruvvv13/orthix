# orthix: Architecture

## 1. Shape of the system

v1 is a single Python package with four modules and one dependency direction. There is no server, database, network access, or AI/ML component.

```mermaid
flowchart LR
    subgraph User side
        AG[Agent code / test harness] -- writes --> TF[(trace.json)]
        PY[pytest / unittest suite]
        CI[CI job]
    end

    subgraph orthix package
        CLI[cli.py<br/>argparse, report, exit code]
        MOD[model.py<br/>dataclasses, load_trace, validation]
        CHK[check.py<br/>matching + rules<br/>check_handoff, check_trace]
        EXT[extract.py<br/>numbers, negation, skeleton]
        CLI --> MOD
        CLI --> CHK
        CHK --> MOD
        CHK --> EXT
    end

    TF --> CLI
    CI -- "orthix trace.json --fail-on error" --> CLI
    PY -- "import orthix" --> MOD
    PY --> CHK
    CLI -- text or JSON --> OUT[stdout]
    CLI -- 0 / 1 / 2 --> CI
```

**Dependency rule:** `extract.py` imports nothing from orthix. `model.py` imports nothing from orthix. `check.py` imports `model` and `extract`; `lineage.py` imports `check`, `model` and `extract`; `recorder.py` imports `model`. `model.load_trace` is the only function that reads a file and `Recorder.save` the only one that writes one. `cli.py` is the only module that touches argv, stdin, stdout, stderr, or the exit code. So every rule is a pure function, tested with in-memory objects.

## 2. Components

| Component | Responsibility | Does not |
| --- | --- | --- |
| `model.py` | Defines `Trace`, `Handoff`, `Payload`, `Task`, `Finding`. Parses JSON into them and validates every field, raising `TraceError` with a path-qualified message. | Compare anything. |
| `extract.py` | Pure text helpers: `numbers(text)`, `is_negated(text)`, `skeleton(text)`, `dropped_qualifiers(a, b)`, `changed_terms(a, b)`. | Know about handoffs. |
| `check.py` | Matches instructions; runs the rules; returns `list[Finding]` in a stable order. | Read files or print. |
| `integrations.py` | Hooks for agent frameworks, built on `guard` and `Recorder`. Imports no framework. | Contain rule logic. |
| `cli.py` | Parses arguments, loads files (or stdin), runs checks, filters with `--ignore`, renders text or JSON, picks the exit code. | Contain rule logic. |
| `__init__.py` | Re-exports the public API. | Anything else. |

## 3. Data flow, input to output

1. `cli.main(argv)` parses arguments.
2. **Load every trace before checking any.** For each path (or `-` for stdin): read bytes, decode as `utf-8-sig`, then `json.loads`. `utf-8-sig` accepts a UTF-8 BOM, which Windows PowerShell 5.1 writes when redirecting with `>`. Bad JSON gives exit `2` with the file, line, and column.
3. `model.parse_trace(obj, source)` builds a frozen `Trace` and validates it. Invalid data gives exit `2` with the path of the bad field. If `run_id` is absent, it defaults to the file stem (or `stdin`).
4. Only after all traces are valid, `check.check_trace(trace, threshold=...)` calls `check_handoff` for each handoff in order. So a bad third file never leaves two reports printed above an error.
5. `check_handoff` runs, in this order: instruction rules, value rules, task rules. Each rule returns findings.
6. The CLI drops findings whose kind is in `--ignore`.
7. The report is rendered as text (default) or JSON (`--json`).
8. Exit code: `1` if any remaining finding has severity at or above `--fail-on` (default `error`), otherwise `0`.

## 4. The checking engine

### 4.1 Text normalization (`extract.py`)

- `normalize(s)`: replace curly quotes with straight ones; lowercase; expand contractions (`won't`, `can't`, and `shan't` first, then the generic `n't` -> ` not`); collapse whitespace; strip trailing `.!?;:,`.
- `numbers(s)`: finds numbers with the pattern `\d+(?:,\d{3}(?!\d))*(?:\.\d+)?`, plus an optional `k` or `m` suffix (case-insensitive, not followed by a letter). It removes thousands commas, applies `k`=1e3 and `m`=1e6 using `Decimal` (so `"1.005k"` is exactly `1005.0`; plain float math gives `1004.9999999999999`), and returns a sorted list of floats. A leading `-` counts as a minus sign only when it is not preceded by a digit or letter.
  - `"$1,200"` gives `[1200.0]`.
  - `"1.2k"` gives `[1200.0]`.
  - `"5-10"` gives `[5.0, 10.0]`, a range rather than a negative number.
  - `"1,2"` gives `[1.0, 2.0]`, because a comma joins digits only when exactly three follow it.
  - `"10%"` gives `[10.0]`. The `%` is kept in the skeleton, so `"10%"` vs `"10"` lowers the match score rather than counting as a number change.
  - `"5m"` (five minutes) gives `[5000000.0]`. This is a known false reading, and it is harmless when both sides say `5m`. It's marked `ponytail:`.
- Negations: the phrase `do/does/did not` (counted once), then `not, no, never, without, avoid, cannot, nor`, each as a whole word. Contractions become these words after normalization (`don't` -> `do not`). Treating `do not` as one phrase is what lets `"Do not email"` and `"Email"` share a skeleton.
- `is_negated(s)`: true if an odd number of negations appear, so a double negative (`not ... not`) counts as not negated. This is crude, and it misreads scope words such as `unless` and `except`. It's marked `ponytail:` with an upgrade path.
- `skeleton(s)`: normalized text with negation tokens removed and numbers replaced by `#`. `"Do not spend more than $500"` and `"Spend more than $50"` both give `"spend more than $#"`. Symbols and units (`$`, `%`, `km`) stay in the skeleton.

### 4.2 Instruction matching

1. Build the skeleton of every sent and received instruction.
2. Pair up exact skeleton matches first (score 1.0, no difflib call). In a faithful handoff this pairs almost everything.
3. Score each remaining (sent, received) pair with `SequenceMatcher(None, a, b)`. Pairs whose `real_quick_ratio()` or `quick_ratio()` upper bound is already below `threshold` are skipped before the full `ratio()`.
4. Greedy one-to-one assignment: take the highest-scoring pair, remove both, and repeat while the score is at least `threshold` (default `0.8`). Ties are broken by sent index, then received index, so output is deterministic.
5. Matched pairs go to the rules below. Leftover sent instructions are lost. Leftover received instructions are added.

**Cost:** one full `ratio()` takes 110 to 580 µs on an 80-character skeleton (measured in Phase 3 on Python 3.12, Windows 11; earlier estimate: 40 µs). Worst case per handoff is n·m ratios, so 20 × 20 unmatched instructions is about 45 to 230 ms, which misses the §7 target for 100 such handoffs. The `best_candidate` of each lost instruction reuses the matcher's scores and finds the rest by branch and bound on `quick_ratio()`, which returns the same answer as scoring every candidate. Marked `ponytail:` with an upgrade path (a token-index prefilter, or word-level matching).

### 4.3 Rule catalog

| Kind | Severity | Fires when | Detail fields |
| --- | --- | --- | --- |
| `lost_instruction` | error | A sent instruction has no match | `sent`, `best_candidate`, `best_score` |
| `polarity_flip` | error | A matched pair differs in `is_negated` | `sent`, `received` |
| `number_changed` | error | A matched pair has different `numbers()` lists | `sent`, `received`, `sent_numbers`, `received_numbers` |
| `added_instruction` | warning | A received instruction has no match | `received` |
| `missing_value` | error | A key in `sent.values` is absent from `received.values` | `key`, `sent` |
| `changed_value` | error | A key's value differs (numbers compared as numbers, so `500 == 500.0`; strings compared exactly) | `key`, `sent`, `received` |
| `added_value` | info | A key in `received.values` is absent from `sent.values` | `key`, `received` |
| `missing_task` | error | A sent task `id` is absent from received | `task_id`, `title` |
| `status_changed` | warning | A task's `status` differs between sides | `task_id`, `sent`, `received` |
| `unsupported_done` | error | A task on the received side has `status: "done"` and empty `evidence` | `task_id`, `title` |

If a pair has both a polarity flip and a number change, both findings are reported. Each finding carries `handoff_id`, so the report can group by handoff.

### 4.4 Inside the agent (v0.2)

v0.1 checks only the **wire**: `sent` vs `received` in one handoff. v0.2 also checks **inside the agent**: for a handoff with a parent (DATABASE_SCHEMA §1.1), what its sender received at the parent vs what it sent here. Published research on multi-agent failures found that agents dropping context when they re-delegate is the most common failure, and v0.1 couldn't see it.

The same matcher and rules run. Only severities change, and some rules are skipped, because an agent is *supposed* to do work between receiving and sending:

| Kind | Wire | Inside an agent | Why |
| --- | --- | --- | --- |
| `lost_instruction` | error | warning, or **error** if carried | An agent may use an instruction up. A carried one must survive. |
| `polarity_flip`, `number_changed` | error | error | Passing on a constraint changed is never the agent's job. |
| `added_instruction` | warning | not checked | Writing instructions for the next agent is the agent's job. |
| `missing_value` | error | warning, or **error** if carried | As for instructions. |
| `changed_value` | error | error | |
| `added_value` | info | info | Shows where a value entered (for example a made-up number). |
| `missing_task` | error | warning | |
| `status_changed`, `unsupported_done` | warning, error | not checked | Doing tasks is the agent's job; what it claims is checked on the wire. |

- **Carried** facts are listed once per trace in `carry` (DATABASE_SCHEMA §1.2). An instruction counts as carried if its skeleton matches a carried one at or above `threshold`, so rewording doesn't escape it.
- Agent findings have `where: "agent"` and `detail.parent_id`. In their detail, `sent` means "what the agent received at the parent" and `received` means "what it passed on", so each kind keeps one set of detail keys.
- A fact lost on the wire is reported once, where it was lost. The agent that never received it isn't blamed again.
- **Order:** for each handoff, its agent findings (they happened first), then its wire findings.
- `check_trace(trace, agents=False)` and `orthix --wire-only` give exactly v0.1's findings, for traces whose `sent` records only what changed.
- ponytail: one parent per handoff. A lead agent that merges two subagents' results is compared with only one of them, and facts from the other show as `added_value` info. Add multiple parents if real fan-in traces need it.

### 4.5 Lineage and blame (v0.2)

`lineage.py` follows each **fact** (an instruction or a value) through every chain: the root's `sent`, then each step: the wire of a handoff, inside the next agent, the next wire, and so on. A fact has an origin (`root`: sent by a chain's first agent; `wire` or `agent`: appeared later) and a list of events (`lost`, `flipped`, `renumbered`, `changed`). The **first event is the decisive one**: the answer to "which agent broke it, and when" for the failures orthix can see.

- Instructions keep their identity through the same `_match` the rules use. A flipped or renumbered instruction stays the same fact under its new text, and values keep it by key. Because the steps run the same matcher on the same inputs, every event is also a finding at the same place, and every fact that appears on a wire, or a value that appears inside an agent, is an `added_*` finding. A randomized test checks this agreement on 300 messy traces.
- With fan-out, a fact is followed down every branch, so it can be intact in one branch and lost in another. Its events say which.
- A fact's `carried` flag comes from its first text. The inside-agent rule uses the text the agent received, which is the same skeleton unless a fuzzy match changed other words along the way.
- Tasks aren't followed: changing their status is the agents' work, and the rules already report missing tasks and unsupported claims.

**Finding order:** by handoff order in the trace, then by rule order in the table above, then by item index. The same input always gives byte-identical output, which the golden test relies on.

### 4.6 Opt-in checks and trust labels (v0.4)

Both opt-in checks run on instructions that are already paired, next to the negation and number rules.

- **`terms`** compares the content words of the two skeletons: function words are ignored, a crude stemmer equates "flight" and "flights", and words are counted, so swapping one of two uses shows. It fires only when each side has a word the other lacks. An addition ("please") or an omission alone is not a swap. All-capital words keep their identity, so "US" is not the pronoun "us".
- **`qualifiers`** uses a word list grouped by meaning (`extract.QUALIFIERS`). Losing the whole group counts, so "unconfirmed" -> "not confirmed" doesn't fire. "must" counts only when something weaker replaced it. A flipped pair is skipped, because `polarity_flip` already reports it.

With either check on, identical instructions pair before equal skeletons do. Without one, the v0.2 order is kept, so existing traces keep their reports.

**Trust.** `lineage` gives every fact the least trusted `source` among the payloads it was in. For each agent, `check_trace` takes the instructions it received whose source is `tool` or `web`, and reports the ones it passed on. A trace with no `source` skips this step.

**Repair.** `guard(repair=True)` replaces a carried instruction only if the rules object to its pair, so harmless rewording stays. Lost ones are added at the end. The result is then checked like any other payload.

## 5. Backend, frontend, database, APIs, AI/ML

| Layer | v1 | Later |
| --- | --- | --- |
| Backend | None. orthix is a library and a CLI. | Optional FastAPI service that wraps `check_trace` (see [API_DESIGN](API_DESIGN.md#5-later-http-api)). |
| Frontend | Terminal text report. | Server-rendered dashboard, only if non-CLI reviewers need it. |
| Database | None. Trace files are the storage. | SQLite history of runs and findings (see [DATABASE_SCHEMA](DATABASE_SCHEMA.md#4-later-history-store-sqlite)). |
| APIs | Python API and CLI contract. | HTTP API. |
| AI/ML | None, by design. Results are deterministic and explainable. | Optional embedding matcher, and LLM extraction for free text. Both are opt-in extras, measured against the golden set before they ship. |

## 6. How it grows

The seams are already in place, so later additions don't require rewrites:

```mermaid
flowchart TB
    subgraph Core["core (v1, zero dependencies)"]
        M[model] --> C[check]
        E[extract] --> C
    end
    CLI[cli] --> Core
    REC[recorder helper] -. builds .-> M
    ADP[framework adapters] -. use .-> REC
    SEM["orthix[semantic]: embedding matcher"] -. replaces score function .-> C
    LLM["orthix[llm]: free text to Payload"] -. produces .-> M
    HIST[history: sqlite3] -. stores .-> F[(findings)]
    SVC[HTTP service] --> Core
    SVC --> HIST
    DASH[dashboard] --> SVC
```

- The matcher's scoring is a single function, `_score(a, b)`. A semantic matcher replaces that function. No interface is added until a second implementation exists.
- LLM extraction outputs a `Payload`, so every rule works on it unchanged.
- History and the service consume `Finding` objects through their existing `to_dict()`.

## 7. Cross-cutting concerns

- **Determinism:** no randomness, no clock, no network. The same trace gives the same output.
- **Security:** traces may hold sensitive data. orthix reads only the paths it's given, never writes files, never makes network calls, and never evaluates trace content. JSON is parsed with `json.loads` only.
- **Performance:** target under 2 s for 100 handoffs with up to 20 instructions per side when the handoffs are mostly faithful (measured: about 0.1 s, because exact skeletons skip difflib). Adversarial traces, where 20 or more instructions per side match nothing yet look alike, can take about 10 s for 100 handoffs. That is accepted: such a trace is badly broken and its report is long anyway. The matcher is the only superlinear part. If real traces hit the slow case, the upgrade path is a token-index prefilter, then word-level matching tuned against the L4 golden set.
- **Errors:** user mistakes (bad path, bad JSON, invalid trace, bad flag) exit `2` with a one-line message and no traceback. Internal bugs keep their traceback.
- **Portability:** output always uses `\n` internally; Python translates it to the platform's line ending when writing. Golden tests compare captured strings, not bytes on disk. Input is read as bytes and decoded as `utf-8-sig`, never in the platform's default encoding.
- **Compatibility:** every trace and report has a `"version"` field. orthix reads trace versions `1` and `2` (version 2 adds `parent`) and refuses unknown versions with a clear message.
