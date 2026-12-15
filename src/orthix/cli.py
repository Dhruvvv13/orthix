"""Command-line interface: the only module that touches argv, stdio, and exit codes."""

import argparse
import json
import sys
from collections import Counter

from orthix import __version__
from orthix.check import KINDS, check_trace
from orthix.model import ERROR, INFO, WARNING, Finding, Trace, TraceError, _parse_bytes, load_trace

SEVERITIES = (ERROR, WARNING, INFO)  # most to least severe
_RANK = {ERROR: 3, WARNING: 2, INFO: 1}


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the exit code. `argv=None` means "use sys.argv"."""
    parser = _parser()
    args = parser.parse_args(argv)
    if not 0 < args.threshold <= 1:  # also rejects nan
        parser.error(f"argument --threshold: must be in (0, 1], got {args.threshold}")
    if args.trace.count("-") > 1:
        parser.error("argument TRACE: '-' (stdin) can be given at most once")

    # Load and validate every trace before checking any, so a bad file never
    # leaves earlier reports printed above its error.
    traces: list[Trace] = []
    for path in args.trace:
        try:
            traces.append(_load(path))
        except TraceError as e:
            return _fail(str(e))
        except OSError as e:
            return _fail(f"{path}: {e.strerror or e}")

    _never_crash_on_encoding()
    ignored = set(args.ignore)
    fail_rank = _RANK[args.fail_on]
    failed = False
    for n, trace in enumerate(traces):
        findings = [f for f in check_trace(trace, threshold=args.threshold,
                                           agents=not args.wire_only)
                    if f.kind not in ignored]
        failed |= any(_RANK[f.severity] >= fail_rank for f in findings)
        if args.json:
            print(render_json(trace, findings))
        else:
            if n:
                print()
            print(render_text(trace, findings))
    return 1 if failed else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orthix",
        description="Check recorded multi-agent traces for handoff errors.",
        epilog="Exit codes: 0 no findings at or above --fail-on, 1 findings, "
               "2 usage error or invalid input.",
    )
    parser.add_argument("trace", metavar="TRACE", nargs="+",
                        help="trace JSON file, or - to read stdin (at most once)")
    parser.add_argument("--version", action="version", version=f"orthix {__version__}")
    parser.add_argument("--json", action="store_true",
                        help="print one compact JSON report per trace (JSON Lines)")
    parser.add_argument("--fail-on", choices=SEVERITIES, default=ERROR,
                        help="lowest severity that makes the exit code 1 (default: error)")
    parser.add_argument("--threshold", type=float, default=0.8, metavar="FLOAT",
                        help="instruction match similarity in (0, 1] (default: 0.8)")
    parser.add_argument("--wire-only", action="store_true",
                        help="check only sent vs received in each handoff, not what each "
                             "agent passed on (orthix 0.1 behavior)")
    parser.add_argument("--ignore", action="append", default=[], choices=KINDS, metavar="KIND",
                        help="drop findings of this kind; repeatable. Kinds: " + ", ".join(KINDS))
    return parser


def _load(path: str) -> Trace:
    if path == "-":
        return _parse_bytes(sys.stdin.buffer.read(), "stdin")
    return load_trace(path)


def _fail(message: str) -> int:
    print(f"orthix: error: {message}", file=sys.stderr)
    return 2


def _never_crash_on_encoding() -> None:
    # Redirected output on Windows uses the legacy code page, which cannot encode
    # text like the rupee sign. Escape what it cannot show instead of raising mid-report.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def render_text(trace: Trace, findings: list[Finding]) -> str:
    """The human report from API_DESIGN section 2. Clean handoffs are left out.

    Each handoff gets up to two blocks: inside its sending agent ("h1 => h2  inside b"),
    then the wire ("h2  b -> c").
    """
    head = f"orthix: run {trace.run_id} | {_plural(len(trace.handoffs), 'handoff')} | "
    if not findings:
        return head + "no findings"
    counts = Counter(f.severity for f in findings)
    detail = ", ".join(f"{counts[s]} {s}" for s in SEVERITIES if counts[s])
    lines = [head + f"{_plural(len(findings), 'finding')} ({detail})"]

    sev_width = max(len(s) for s in SEVERITIES)
    kind_width = max(len(f.kind) for f in findings)
    for handoff in trace.handoffs:
        blocks = (
            ("agent", f"{handoff.parent} => {handoff.id}  inside {handoff.from_agent}"),
            ("wire", f"{handoff.id}  {handoff.from_agent} -> {handoff.to_agent}"),
        )
        for where, header in blocks:
            mine = [f for f in findings if f.handoff_id == handoff.id and f.where == where]
            if not mine:
                continue
            lines += ["", header]
            lines += [f"  {f.severity:<{sev_width}}  {f.kind:<{kind_width}}  {f.message}"
                      for f in mine]
    return "\n".join(lines)


def render_json(trace: Trace, findings: list[Finding]) -> str:
    """One compact line in the report format from DATABASE_SCHEMA section 2."""
    agents = {h.id: (h.from_agent, h.to_agent) for h in trace.handoffs}
    counts = Counter(f.severity for f in findings)
    entries = []
    for f in findings:
        entry = f.to_dict()
        sender, receiver = agents[f.handoff_id]
        entries.append({"handoff_id": entry.pop("handoff_id"), "from": sender, "to": receiver,
                        **entry})
    report = {
        "version": 1,
        "run_id": trace.run_id,
        "summary": {"handoffs": len(trace.handoffs), "findings": len(findings),
                    **{s: counts[s] for s in SEVERITIES}},
        "findings": entries,
    }
    # ASCII-only JSON is lossless and survives any console code page.
    return json.dumps(report, separators=(",", ":"))
