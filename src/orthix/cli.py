"""Command-line interface: the only module that touches argv, stdio, and exit codes."""

import argparse
import contextlib
import json
import os
import sys
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from orthix import __version__
from orthix.check import _RANK, _UNTRUSTED, CHECKS, KINDS, check_handoff, check_trace
from orthix.lineage import (
    AGENT, CHANGED, FLIPPED, INSTRUCTION, LOST, RENUMBERED, ROOT, SWAPPED, UNQUALIFIED, Fact,
    lineage,
)
from orthix.model import (
    ERROR, INFO, WARNING, Carry, Finding, Handoff, Payload, Trace, TraceError, _parse_bytes,
    load_trace,
)
from orthix.text import parse_text

SEVERITIES = (ERROR, WARNING, INFO)  # most to least severe


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the exit code. `argv=None` means "use sys.argv"."""
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["blame"]:  # a trace file named "blame" can be given as ./blame
        return _blame(argv[1:])
    if argv[:1] == ["check-text"]:
        return _check_text(argv[1:])
    if argv[:1] == ["compaction"]:
        return _compaction(argv[1:])
    if argv[:1] == ["hook"]:
        return _hook(argv[1:])
    parser = _parser()
    args = parser.parse_args(argv)
    _check_opts(parser, args)
    traces = _load_all(parser, args)
    if isinstance(traces, int):
        return traces
    return _report(traces, args)


def _report(traces: list[Trace], args: argparse.Namespace, *, blame: bool = False) -> int:
    """Check and print every trace; the exit code for --fail-on. `blame` prints the
    lineage instead of the findings, with the same exit code."""
    _never_crash_on_encoding()
    ignored = set(args.ignore)
    fail_rank = _RANK[args.fail_on]
    failed = False
    for n, trace in enumerate(traces):
        findings = [f for f in check_trace(trace, threshold=args.threshold,
                                           agents=not args.wire_only, check=args.check,
                                           qualifiers=args.qualifier)
                    if f.kind not in ignored]
        failed |= any(_RANK[f.severity] >= fail_rank for f in findings)
        if blame:
            _print_blame(trace, args)
        elif args.json:
            print(render_json(trace, findings))
        else:
            if n:
                print()
            print(render_text(trace, findings))
    return 1 if failed else 0


def _blame(argv: list[str]) -> int:
    parser = _common(argparse.ArgumentParser(
        prog="orthix blame",
        description="Follow every instruction and value through the chain, and show where "
                    "each one was first lost or changed. Always exits 0 unless input is bad.",
    ))
    _checks(parser)
    args = parser.parse_args(argv)
    _check_opts(parser, args)
    traces = _load_all(parser, args)
    if isinstance(traces, int):
        return traces
    _never_crash_on_encoding()
    for n, trace in enumerate(traces):
        if n and not args.json:
            print()
        _print_blame(trace, args)
    return 0


def _print_blame(trace: Trace, args: argparse.Namespace) -> None:
    facts = lineage(trace, threshold=args.threshold, agents=not args.wire_only,
                    check=args.check, qualifiers=args.qualifier)
    if args.json:
        print(json.dumps({"version": 1, "run_id": trace.run_id,
                          "facts": [_fact_dict(f) for f in facts]}, separators=(",", ":")))
    else:
        print(render_blame(trace, facts))


def _fact_dict(fact: Fact) -> dict:
    entry = asdict(fact)
    if fact.source is None:  # only a trace that names sources gets the new key
        del entry["source"]
    return entry


def _check_text(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="orthix check-text",
        description="Check two plain-text messages: what was sent and what was received. "
                    "Sentences become instructions; 'key: value' lines become values.",
        epilog="Exit codes as for orthix: 0 clean, 1 findings at or above --fail-on, 2 bad input.",
    )
    parser.add_argument("sent", metavar="SENT", help="text file, or - for stdin")
    parser.add_argument("received", metavar="RECEIVED", help="text file, or - for stdin")
    _text_options(parser)
    args = parser.parse_args(argv)
    payloads = _load_texts(parser, args, [args.sent, args.received])
    if isinstance(payloads, int):
        return payloads
    trace = Trace(3, "text", (Handoff("h1", "sent", "received", *payloads),))
    args.wire_only = True  # one handoff: there is no agent in between
    return _report([trace], args)


def _compaction(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="orthix compaction",
        description="Check that summaries of a context kept its instructions and values. "
                    "Each AFTER is compared with the text before it. A dropped line is a "
                    "warning, or an error if --carry lists it; a changed one is an error.",
        epilog="Exit codes as for orthix: 0 clean, 1 findings at or above --fail-on, 2 bad input.",
    )
    parser.add_argument("before", metavar="BEFORE",
                        help="the original context: a text file, or - for stdin")
    parser.add_argument("after", metavar="AFTER", nargs="+",
                        help="its summary, then the summary of that summary, and so on")
    parser.add_argument("--carry", metavar="FILE",
                        help="text file of the rules and 'key: value' lines every summary must keep")
    parser.add_argument("--blame", action="store_true",
                        help="show which pass lost or changed each fact, instead of the findings")
    _text_options(parser)
    args = parser.parse_args(argv)
    paths = [args.before, *args.after] + ([args.carry] if args.carry is not None else [])
    payloads = _load_texts(parser, args, paths)
    if isinstance(payloads, int):
        return payloads
    carry = Carry()
    if args.carry is not None:
        rules = payloads.pop()
        problem = _carry_problem(rules, payloads[0], args.threshold)
        if problem:
            return _fail(f"{args.carry}: {problem}")
        carry = Carry(rules.instructions, tuple(rules.values))
    # Each summary is an agent step: the compactor received one text and passed on the next.
    # Nothing is lost on the wires, so sent and received are the same there.
    ids = ["before"] + [f"pass{n}" for n in range(1, len(payloads))]
    trace = Trace(3, "compaction", tuple(
        Handoff(hid, "compactor" if n else "source", "compactor", p, p, ids[n - 1] if n else None)
        for n, (hid, p) in enumerate(zip(ids, payloads))), carry)
    args.wire_only = False
    return _report([trace], args, blame=args.blame)


def _carry_problem(rules: Payload, before: Payload, threshold: float) -> str | None:
    """Why --carry can't be checked. A rule that BEFORE never had can't be lost from it, so
    a typo in the rules file would otherwise give a falsely clean report."""
    if not rules.instructions and not rules.values:
        return "no instructions or values found"
    found = check_handoff(Handoff("carry", "rules", "before", rules, before), threshold=threshold)
    return next((f"does not match BEFORE: {f.kind}: {f.message}"
                 for f in found if f.severity == ERROR), None)


def _hook(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="orthix hook",
        description="A Claude Code command hook. Reads one hook event from stdin. Denies a "
                    "subagent brief (PreToolUse on Agent) that lost a rule, and with --trace "
                    "records briefs and results (PostToolUse on Agent and SubagentHandback).",
        epilog="Exit codes: 0 handled, 2 bad rules, options or input, which blocks the brief.",
    )
    parser.add_argument("--rules", metavar="FILE", required=True,
                        help="text file of the rules and 'key: value' lines every brief must keep")
    parser.add_argument("--trace", metavar="FILE", help="trace file to create or add to")
    parser.add_argument("--threshold", type=float, default=0.8, metavar="FLOAT",
                        help="instruction match similarity in (0, 1] (default: 0.8)")
    _checks(parser)
    args = parser.parse_args(argv)
    payloads = _load_texts(parser, args, [args.rules])
    if isinstance(payloads, int):
        return payloads
    if not payloads[0].instructions and not payloads[0].values:
        return _fail(f"{args.rules}: no instructions or values found")
    from orthix.integrations import ClaudeHooks  # only this command needs it
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        if not isinstance(event, dict):
            raise ValueError("expected a JSON object")
        # Only recording touches the trace, so a brief is never held up by the file.
        record = args.trace if event.get("hook_event_name") == "PostToolUse" else None
        with _lock(record):
            out = ClaudeHooks(Path(args.rules).read_text(encoding="utf-8-sig"), path=record,
                              resume=True, threshold=args.threshold, check=args.check,
                              qualifiers=args.qualifier).handle(event)
    except OSError as e:
        return _fail(f"{e.filename or args.trace}: {e.strerror or e}")
    except (ValueError, KeyError, TypeError, AttributeError) as e:  # TraceError included
        return _fail(f"hook event: {e}")
    if out:
        print(json.dumps(out))
    return 0


@contextlib.contextmanager
def _lock(path: str | None, wait: float = 10):
    """One writer at a time: parallel subagents finish in separate hook processes."""
    if path is None:
        yield
        return
    lock, deadline = f"{path}.lock", time.monotonic() + wait
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError) as e:  # Windows: being deleted
            if time.monotonic() > deadline:
                raise OSError(e.errno, "still locked; delete it if no hook is running",
                              lock) from None
            time.sleep(0.02)
    try:
        yield
    finally:
        os.unlink(lock)


def _text_options(parser: argparse.ArgumentParser) -> None:
    """Options shared by the plain-text commands."""
    parser.add_argument("--json", action="store_true", help="print a compact JSON report")
    parser.add_argument("--threshold", type=float, default=0.8, metavar="FLOAT",
                        help="instruction match similarity in (0, 1] (default: 0.8)")
    _gate(parser)


def _load_texts(parser: argparse.ArgumentParser, args: argparse.Namespace,
                paths: list[str]) -> list[Payload] | int:
    """Every text file, read and parsed before anything is checked. An int is the exit code."""
    _check_opts(parser, args)
    if not 0 < args.threshold <= 1:
        parser.error(f"argument --threshold: must be in (0, 1], got {args.threshold}")
    if paths.count("-") > 1:
        parser.error("'-' (stdin) can be given at most once")
    texts = []
    for path in paths:
        try:
            data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
            texts.append(data.decode("utf-8-sig"))
        except OSError as e:
            return _fail(f"{path}: {e.strerror or e}")
        except UnicodeDecodeError as e:
            return _fail(f"{path}: not valid UTF-8 (byte 0x{data[e.start]:02x} at offset {e.start})")
    return [parse_text(t) for t in texts]


def _gate(parser: argparse.ArgumentParser) -> None:
    """--fail-on and --ignore, shared by the check commands."""
    parser.add_argument("--fail-on", choices=SEVERITIES, default=ERROR,
                        help="lowest severity that makes the exit code 1 (default: error)")
    parser.add_argument("--ignore", action="append", default=[], choices=KINDS, metavar="KIND",
                        help="drop findings of this kind; repeatable. Kinds: " + ", ".join(KINDS))
    _checks(parser)


def _checks(parser: argparse.ArgumentParser) -> None:
    """The opt-in checks."""
    parser.add_argument("--check", action="append", default=[], choices=CHECKS, metavar="CHECK",
                        help="turn on an opt-in check; repeatable. Checks: " + ", ".join(CHECKS))
    parser.add_argument("--qualifier", action="append", default=[], metavar="WORD",
                        help="also treat WORD as a qualifier that must survive; repeatable, "
                             "needs --check qualifiers")


def _check_opts(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.qualifier and "qualifiers" not in args.check:
        parser.error("argument --qualifier: needs --check qualifiers")
    if not all(q.strip() for q in args.qualifier):
        parser.error("argument --qualifier: must not be empty")


def _common(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Arguments shared by the check and blame commands."""
    parser.add_argument("trace", metavar="TRACE", nargs="+",
                        help="trace JSON file, or - to read stdin (at most once)")
    parser.add_argument("--version", action="version", version=f"orthix {__version__}")
    parser.add_argument("--json", action="store_true",
                        help="print one compact JSON report per trace (JSON Lines)")
    parser.add_argument("--threshold", type=float, default=0.8, metavar="FLOAT",
                        help="instruction match similarity in (0, 1] (default: 0.8)")
    parser.add_argument("--wire-only", action="store_true",
                        help="check only sent vs received in each handoff, not what each "
                             "agent passed on (orthix 0.1 behavior)")
    return parser


def _load_all(parser: argparse.ArgumentParser, args: argparse.Namespace) -> list[Trace] | int:
    """Every trace, loaded and validated before any is checked, so a bad file never
    leaves earlier reports printed above its error. An int is the exit code."""
    if not 0 < args.threshold <= 1:  # also rejects nan
        parser.error(f"argument --threshold: must be in (0, 1], got {args.threshold}")
    if args.trace.count("-") > 1:
        parser.error("argument TRACE: '-' (stdin) can be given at most once")
    traces: list[Trace] = []
    for path in args.trace:
        try:
            traces.append(_load(path))
        except TraceError as e:
            return _fail(str(e))
        except OSError as e:
            return _fail(f"{path}: {e.strerror or e}")
    return traces


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orthix",
        description="Check recorded multi-agent traces for handoff errors.",
        epilog="Exit codes: 0 no findings at or above --fail-on, 1 findings, "
               "2 usage error or invalid input. "
               "See also: orthix blame TRACE (where each fact was first lost or changed), "
               "orthix check-text SENT RECEIVED (two plain-text messages), "
               "orthix compaction BEFORE AFTER... (summaries of a context), "
               "orthix hook --rules FILE (a Claude Code hook).",
    )
    _common(parser)
    _gate(parser)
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


def _fact(kind: str, key: str | None, value) -> str:
    return f'"{value}"' if kind == INSTRUCTION else f"{key}: {_show(value)}"


def render_blame(trace: Trace, facts: list[Fact]) -> str:
    """One block per fact that changed, was lost, or appeared after the start of its chain.
    Facts that went through unchanged from the start are counted, not listed."""
    by_id = {h.id: h for h in trace.handoffs}

    def place(hid: str, where: str) -> str:
        h = by_id[hid]
        if where == AGENT:
            return f"{h.parent} => {hid}  inside {h.from_agent}"
        return f"{hid}  {h.from_agent} -> {h.to_agent}"

    def origin(f: Fact) -> str:
        h = by_id[f.handoff_id]
        if f.where == ROOT:
            return f"sent by {h.from_agent} at {h.id}"
        if f.where == AGENT:
            return f"added inside {h.from_agent} at {h.id}"
        return f"added on the wire at {h.id} ({h.from_agent} -> {h.to_agent})"

    changed = sum(1 for f in facts if f.events)
    added = sum(1 for f in facts if f.where != ROOT)
    head = (f"orthix blame: run {trace.run_id} | {_plural(len(facts), 'fact')} | "
            f"{changed} changed or lost | {added} added after the start")
    shown = [f for f in facts if f.events or f.where != ROOT or f.source in _UNTRUSTED]
    width = max((len(place(e.handoff_id, e.where)) for f in shown for e in f.events), default=0)
    verbs = {LOST: "lost", FLIPPED: "flipped", RENUMBERED: "numbers changed", CHANGED: "changed",
             UNQUALIFIED: "lost a qualifier", SWAPPED: "words swapped"}
    lines = [head]
    for f in shown:
        lines += ["", f"{_fact(f.kind, f.key, f.value)}  {origin(f)}"
                      + (", carried" if f.carried else "")
                      + (f", source {f.source}" if f.source else "")]
        for e in f.events:
            what = verbs[e.change]
            if e.after is not None:
                what += ": " + (f'"{e.after}"' if f.kind == INSTRUCTION else _show(e.after))
            lines.append(f"  {place(e.handoff_id, e.where):<{width}}  {what}")
    return "\n".join(lines)


def _show(value) -> str:
    return json.dumps(value, ensure_ascii=False)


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
