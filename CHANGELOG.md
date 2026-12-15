# Changelog

orthix follows semantic versioning. Before 1.0, a minor release may change behavior; every such change is listed here.

## 0.2.0 (2026-12-15)

The release that checks whole chains, not just single handoffs. The research behind it is in [ROADMAP_V2.md](ROADMAP_V2.md).

### Added
- **Checks inside agents.** For every handoff with a parent, orthix compares what the sending agent received with what it passed on, using the same matcher and rules as the wire check. Drops are warnings, or errors for carried facts. Changed instructions and values are errors.
- **Trace version 2:** an optional `parent` on handoffs (fan-out to parallel agents), and an optional `carry` list of facts that must survive every agent. Version 1 traces keep working. Parents are inferred for plain pipelines in both versions.
- **`orthix blame`** and `orthix.lineage()`: follow every instruction and value through the chain, and show where each one was first lost or changed, and where facts with no source appeared.
- **`orthix.guard()`** and `HandoffRejected`: check a handoff or an agent's re-delegation at run time, before the next agent acts on it.
- **`orthix.Recorder`**: build a valid trace from a running program, validated per call, written atomically even when the run crashes.
- **orthix-bench** (`bench/`, [BENCHMARK.md](BENCHMARK.md)): 70 hand-labeled instruction pairs and 500 seeded chains, against text-diff baselines at four thresholds.
- `--wire-only` (check and blame), and `Finding.where`.

### Changed
- `orthix TRACE` now also reports findings inside agents, so an unchanged trace can produce more findings and a different exit code. `--wire-only` restores the 0.1 output exactly.
- JSON report entries gain `"where"`. This is an additive field, so the report `version` stays 1.
- The example trace is now version 2 and shows the failures inside agents. Its wire findings are unchanged.

## 0.1.0 (2026-12-11)

First release: ten finding kinds on single handoffs, strict trace validation, text and JSON reports, and CI exit codes.
