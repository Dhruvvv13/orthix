"""Matching and rules: compare what was sent with what was received in one handoff
(the wire), and what an agent received with what it passed on (inside the agent).

Pure functions only: nothing here reads files or prints.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

from orthix.extract import changed_terms, dropped_qualifiers, is_negated, numbers, skeleton
from orthix.model import (
    ERROR, INFO, WARNING, Carry, Finding, Handoff, Payload, Trace, Value, _payload,
)
from orthix.text import parse_text

# Every finding kind, in rule-catalog order (ARCHITECTURE 4.3).
KINDS = (
    "lost_instruction", "polarity_flip", "number_changed", "added_instruction",
    "missing_value", "changed_value", "added_value",
    "missing_task", "status_changed", "unsupported_done",
    "qualifier_dropped", "changed_terms", "untrusted_instruction",
)

# Opt-in checks: off by default, so an unchanged trace keeps its report and exit code.
CHECKS = ("qualifiers", "terms")


@dataclass(frozen=True)
class _Opts:
    """Which opt-in checks run, validated once at each public entry point."""
    checks: frozenset[str] = frozenset()
    qualifiers: tuple[str, ...] = ()

    @classmethod
    def of(cls, check: Iterable[str], qualifiers: Iterable[str]) -> "_Opts":
        if isinstance(check, str) or isinstance(qualifiers, str):
            raise TypeError("check and qualifiers take a list of strings, not one string")
        checks, extra = frozenset(check), tuple(qualifiers)
        unknown = sorted(checks - set(CHECKS))
        if unknown:
            raise ValueError(f"unknown check {unknown[0]!r} (expected one of: {', '.join(CHECKS)})")
        if extra and "qualifiers" not in checks:
            raise ValueError('qualifiers needs check=["qualifiers"]')
        if not all(isinstance(q, str) and q.strip() for q in extra):
            raise ValueError("a qualifier must be a non-empty string")
        return cls(checks, extra)


def _score(a: str, b: str) -> float:
    """Similarity of two skeletons in [0, 1]. The one place a semantic matcher would plug in."""
    return SequenceMatcher(None, a, b).ratio()


def _match(
    sent: list[str], received: list[str], threshold: float, scores: dict[tuple[int, int], float],
    texts: tuple[tuple[str, ...], tuple[str, ...]] | None = None,
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Pair sent with received instructions one-to-one (ARCHITECTURE 4.2).

    Returns (pairs, lost sent indexes, added received indexes), each sorted.
    Every full ratio computed is stored in `scores`, so callers can reuse it.
    `texts`, the original instructions, makes identical ones pair first. Without it, two
    instructions with one skeleton ("Retry 3 times", "Retry 5 times") pair in order, so
    swapping their places reads as two changes. ponytail: passed only for repair and when an
    opt-in check is on, because v3 promised to keep the default report; make it the default
    in a release that may change reports.
    """
    pairs: list[tuple[int, int]] = []
    free_sent = list(range(len(sent)))
    free_recv = list(range(len(received)))

    if texts:
        for i in list(free_sent):
            j = next((j for j in free_recv if texts[0][i] == texts[1][j]), None)
            if j is not None:
                pairs.append((i, j))
                free_sent.remove(i)
                free_recv.remove(j)

    # 1. Exact skeletons pair first: score 1.0, no difflib call.
    for i in list(free_sent):
        j = next((j for j in free_recv if sent[i] == received[j]), None)
        if j is not None:
            pairs.append((i, j))
            free_sent.remove(i)
            free_recv.remove(j)

    # 2. Score the rest, skipping pairs whose cheap upper bounds are already too low.
    # ponytail: n*m full ratios in the worst case (about 45 ms for 20x20 instructions of
    # 80 characters); add a token-index prefilter if real traces hit that.
    candidates: list[tuple[float, int, int]] = []
    for i in free_sent:
        for j in free_recv:
            m = SequenceMatcher(None, sent[i], received[j])
            if m.real_quick_ratio() < threshold or m.quick_ratio() < threshold:
                continue
            score = scores[i, j] = m.ratio()
            if score >= threshold:
                candidates.append((score, i, j))

    # 3. Greedy one-to-one: best score first; ties by sent index, then received index.
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    for _, i, j in candidates:
        if i in free_sent and j in free_recv:
            pairs.append((i, j))
            free_sent.remove(i)
            free_recv.remove(j)

    return sorted(pairs), free_sent, free_recv


def _closest(a: str, received: list[str], known: dict[int, float]) -> tuple[int, float]:
    """Index and score of the received skeleton most similar to `a`; first index wins ties.

    Branch and bound: visit candidates by their quick_ratio() upper bound and stop once
    that bound falls below the best score found. Same answer as scoring every candidate.
    """
    bounds = sorted((-SequenceMatcher(None, a, b).quick_ratio(), j) for j, b in enumerate(received))
    best_j, best = -1, -1.0
    for neg_bound, j in bounds:
        if -neg_bound < best:
            break
        score = known[j] if j in known else _score(a, received[j])
        if score > best or (score == best and j < best_j):
            best_j, best = j, score
    return best_j, best


def _same(a: Value, b: Value) -> bool:
    """Numbers compare as numbers (500 == 500.0); booleans only equal booleans."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return a == b


def _show(value: Value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _check_threshold(threshold: float) -> None:
    if not 0 < threshold <= 1:
        raise ValueError(f"threshold must be in (0, 1], got {threshold!r}")


def check_trace(trace: Trace, *, threshold: float = 0.8, agents: bool = True,
                check: Iterable[str] = (), qualifiers: Iterable[str] = ()) -> list[Finding]:
    """All findings, in handoff order. For each handoff with a parent, the findings
    inside its sending agent come first (that happened first), then its wire findings.
    `agents=False` checks only the wire, as orthix 0.1 did. `check` turns on opt-in
    checks (CHECKS), and `qualifiers` adds words to the "qualifiers" one."""
    _check_threshold(threshold)  # even with no handoffs, so a bad value never passes silently
    opts = _Opts.of(check, qualifiers)
    by_id = {h.id: h for h in trace.handoffs}
    carried = _Carried(tuple(skeleton(c) for c in trace.carry.instructions),
                       frozenset(trace.carry.values))
    sources: dict[str, dict[int, str]] = {}
    if agents and any(p.source for h in trace.handoffs for p in (h.sent, h.received)):
        from orthix.lineage import _follow  # here, not at the top: lineage imports check
        sources = _follow(trace, threshold, agents)[1]
    findings: list[Finding] = []
    for h in trace.handoffs:
        if agents and h.parent is not None:
            findings += _compare(h, by_id[h.parent].received, h.sent, threshold,
                                 agent=h.from_agent, parent_id=h.parent, carried=carried,
                                 opts=opts, sources=sources.get(h.id))
        findings += _compare(h, h.sent, h.received, threshold, opts=opts)
    return findings


def check_handoff(handoff: Handoff, *, threshold: float = 0.8, check: Iterable[str] = (),
                  qualifiers: Iterable[str] = ()) -> list[Finding]:
    """All wire findings for one handoff, in rule-catalog order, then item order."""
    _check_threshold(threshold)
    return _compare(handoff, handoff.sent, handoff.received, threshold,
                    opts=_Opts.of(check, qualifiers))


_UNTRUSTED = ("tool", "web")
_RANK = {ERROR: 3, WARNING: 2, INFO: 1}


class HandoffRejected(Exception):
    """Raised by `guard`: the handoff has findings at or above `fail_on`.
    `.findings` holds every finding, including the ones below `fail_on`."""

    def __init__(self, findings: list[Finding]) -> None:
        self.findings = findings
        lines = [f"{f.severity} {f.kind}: {f.message}" for f in findings]
        super().__init__("handoff rejected:\n  " + "\n  ".join(lines))


def _coerce(payload: Payload | dict | str, path: str) -> Payload:
    if isinstance(payload, Payload):
        return payload
    if isinstance(payload, str):
        return parse_text(payload)
    return _payload(payload, path)


def check_text(sent: str, received: str, *, threshold: float = 0.8, check: Iterable[str] = (),
               qualifiers: Iterable[str] = ()) -> list[Finding]:
    """Wire findings for two plain-text messages (see orthix.text for how they are read)."""
    handoff = Handoff("h1", "sender", "receiver", parse_text(sent), parse_text(received))
    return check_handoff(handoff, threshold=threshold, check=check, qualifiers=qualifiers)


def guard(before: Payload | dict | str, after: Payload | dict | str, *, agent: str | None = None,
          carry: Carry = Carry(), fail_on: str = ERROR, threshold: float = 0.8,
          handoff_id: str = "guard", check: Iterable[str] = (),
          qualifiers: Iterable[str] = (),
          repair: bool = False) -> list[Finding] | tuple[Payload, list[Finding]]:
    """Check one step at run time, before the next agent acts on it.

    On the wire: `guard(sent, received)`. Inside an agent: `guard(what_it_received,
    what_it_is_about_to_send, agent="researcher", carry=...)`. Payloads may be plain dicts
    in the trace format ({"instructions": [...], "values": {...}, "tasks": [...]}),
    validated like a trace (TraceError), or plain-text messages (orthix.text). Raises HandoffRejected if any finding is at or
    above `fail_on`; otherwise returns the findings below it.

    With `repair=True`, facts listed in `carry` that `after` dropped or changed are first
    put back exactly as `before` had them, and nothing else is touched. Returns (the
    repaired Payload, every finding from before the repair), or raises HandoffRejected
    with what the repair could not fix.
    """
    _check_threshold(threshold)
    opts = _Opts.of(check, qualifiers)
    if fail_on not in _RANK:
        raise ValueError(f"fail_on must be one of error, warning, info, got {fail_on!r}")
    b, a = _coerce(before, "before"), _coerce(after, "after")
    handoff = Handoff(handoff_id, agent or "sender", "receiver", b, a)
    carried = _Carried(tuple(skeleton(c) for c in carry.instructions), frozenset(carry.values))
    if repair and not (carry.instructions or carry.values):
        raise ValueError("repair=True needs a carry list: only carried facts are restored")

    def check_step(after: Payload) -> list[Finding]:
        return _compare(handoff, b, after, threshold, agent=agent, carried=carried, opts=opts,
                        identical_first=repair,
                        sources=dict.fromkeys(range(len(b.instructions)), b.source))

    findings = check_step(a)
    fixed = _repair(b, a, threshold, carried, opts) if repair else a
    left = check_step(fixed) if repair else findings
    if any(_RANK[f.severity] >= _RANK[fail_on] for f in left):
        raise HandoffRejected(left)
    return (fixed, findings) if repair else findings


def _repair(before: Payload, after: Payload, threshold: float, carried: "_Carried",
            opts: _Opts) -> Payload:
    """`after` with every carried fact of `before` put back, word for word."""
    skel = [skeleton(s) for s in before.instructions]
    pairs, lost, _ = _match(skel, [skeleton(s) for s in after.instructions], threshold, {},
                            (before.instructions, after.instructions))
    instructions, values = list(after.instructions), dict(after.values)
    for i, j in pairs:
        old, new = before.instructions[i], instructions[j]
        # A harmless rewording stays; only a pair the rules object to is replaced.
        if carried.instruction(skel[i], threshold) and _compare(
                Handoff("repair", "", ""), Payload((old,)), Payload((new,)), threshold, opts=opts):
            instructions[j] = old
    instructions += [before.instructions[i] for i in lost
                     if carried.instruction(skel[i], threshold)]
    for key, value in before.values.items():
        if key in carried.values and not (key in values and _same(value, values[key])):
            values[key] = value
    return replace(after, instructions=tuple(instructions), values=values)


class _Carried:
    """The trace's carry list, ready to look up: instruction skeletons and value keys."""

    def __init__(self, skeletons: tuple[str, ...] = (), values: frozenset[str] = frozenset()):
        self.skeletons, self.values = skeletons, values

    def instruction(self, skel: str, threshold: float) -> bool:
        return any(c == skel or _score(c, skel) >= threshold for c in self.skeletons)


def _compare(handoff: Handoff, sent: Payload, recv: Payload, threshold: float, *,
             agent: str | None = None, parent_id: str | None = None,
             carried: _Carried = _Carried(), opts: _Opts = _Opts(),
             identical_first: bool = False,
             sources: dict[int, str | None] | None = None) -> list[Finding]:
    """The rules for one comparison: the wire (`agent` is None), or inside `agent`, where
    `sent` is what it received at `parent_id` and `recv` is what it passed on.

    Inside an agent, drops are warnings unless the fact is carried, since an agent may
    have used an instruction up; additions, status changes and evidence are not checked,
    since writing instructions and doing tasks is the agent's job, and the wire check
    already covers what it claims.
    """
    hid = handoff.id
    inside = agent is not None
    where = "agent" if inside else "wire"
    findings: list[Finding] = []

    def add(kind: str, severity: str, message: str, **detail) -> None:
        if inside:
            detail["parent_id"] = parent_id
        findings.append(Finding(hid, kind, severity, message, detail, where))

    def drop(what: str, is_carried: bool, gone: str = "missing in") -> tuple[str, str]:
        """Severity and message for something present before and gone after."""
        if not inside:
            return ERROR, f"{what} {gone} received"
        if is_carried:
            return ERROR, f"carried: {what} not passed on"
        return WARNING, f"{what} not passed on"

    # --- Instruction rules -------------------------------------------------
    sent_skel = [skeleton(s) for s in sent.instructions]
    recv_skel = [skeleton(s) for s in recv.instructions]
    scores: dict[tuple[int, int], float] = {}
    pairs, lost, added = _match(
        sent_skel, recv_skel, threshold, scores,
        (sent.instructions, recv.instructions) if identical_first or opts.checks else None)

    for i in lost:
        text = sent.instructions[i]
        is_carried = inside and carried.instruction(sent_skel[i], threshold)
        severity, message = drop(f'"{text}"', is_carried, "not found in")
        extra = {"carried": is_carried} if inside else {}
        if recv.instructions:
            # Closest over every received instruction, so a miss is easy to diagnose.
            known = {j: s for (si, j), s in scores.items() if si == i}
            j, score = _closest(sent_skel[i], recv_skel, known)
            best = recv.instructions[j]
            add("lost_instruction", severity, f'{message} (closest: "{best}" at {score:.2f})',
                sent=text, best_candidate=best, best_score=round(score, 2), **extra)
        else:
            add("lost_instruction", severity, message,
                sent=text, best_candidate=None, best_score=None, **extra)

    for i, j in pairs:
        a, b = sent.instructions[i], recv.instructions[j]
        if is_negated(a) != is_negated(b):
            add("polarity_flip", ERROR, f'"{a}" -> "{b}"', sent=a, received=b)

    for i, j in pairs:
        a, b = sent.instructions[i], recv.instructions[j]
        na, nb = numbers(a), numbers(b)
        if na != nb:
            add("number_changed", ERROR, f'"{a}" -> "{b}"',
                sent=a, received=b, sent_numbers=na, received_numbers=nb)

    if "qualifiers" in opts.checks:
        for i, j in pairs:
            a, b = sent.instructions[i], recv.instructions[j]
            # A flip is already an error for this pair, and usually takes the marker with it.
            gone = [] if is_negated(a) != is_negated(b) else \
                dropped_qualifiers(a, b, opts.qualifiers)
            if gone:
                is_carried = inside and carried.instruction(sent_skel[i], threshold)
                severity = ERROR if is_carried or not inside else WARNING
                extra = {"carried": is_carried} if inside else {}
                add("qualifier_dropped", severity,
                    f'"{a}" -> "{b}" (lost: {", ".join(gone)})',
                    sent=a, received=b, qualifiers=gone, **extra)

    if "terms" in opts.checks:
        for i, j in pairs:
            a, b = sent.instructions[i], recv.instructions[j]
            swap = changed_terms(a, b)
            if swap:
                add("changed_terms", ERROR,
                    f'"{a}" -> "{b}" ({", ".join(swap[0])} -> {", ".join(swap[1])})',
                    sent=a, received=b, sent_terms=swap[0], received_terms=swap[1])

    if inside and sources:
        for i, j in pairs:
            if sources.get(i) in _UNTRUSTED:
                text = recv.instructions[j]
                add("untrusted_instruction", WARNING,
                    f'"{text}" came from {sources[i]} content and was passed on',
                    sent=sent.instructions[i], received=text, source=sources[i])

    if not inside:
        for j in added:
            text = recv.instructions[j]
            add("added_instruction", WARNING, f'"{text}" was not in sent', received=text)

    # --- Value rules -------------------------------------------------------
    for key, value in sent.values.items():
        if key not in recv.values:
            is_carried = inside and key in carried.values
            severity, message = drop(f"{key}: {_show(value)}", is_carried)
            extra = {"carried": is_carried} if inside else {}
            add("missing_value", severity, message, key=key, sent=value, **extra)

    for key, value in sent.values.items():
        if key in recv.values and not _same(value, recv.values[key]):
            got = recv.values[key]
            add("changed_value", ERROR, f"{key}: {_show(value)} -> {_show(got)}",
                key=key, sent=value, received=got)

    for key, value in recv.values.items():
        if key not in sent.values:
            side = "received" if inside else "sent"
            add("added_value", INFO, f"{key}: {_show(value)} was not in {side}",
                key=key, received=value)

    # --- Task rules --------------------------------------------------------
    recv_tasks = {t.id: t for t in recv.tasks}

    for task in sent.tasks:
        if task.id not in recv_tasks:
            severity, message = drop(f'task {task.id} "{task.title}"', False)
            add("missing_task", severity, message, task_id=task.id, title=task.title)

    if inside:
        return findings

    for task in sent.tasks:
        other = recv_tasks.get(task.id)
        if other is not None and other.status != task.status:
            add("status_changed", WARNING, f"task {task.id}: {task.status} -> {other.status}",
                task_id=task.id, sent=task.status, received=other.status)

    for task in recv.tasks:
        if task.status == "done" and not task.evidence:
            add("unsupported_done", ERROR,
                f'task {task.id} "{task.title}" is done with no evidence',
                task_id=task.id, title=task.title)

    return findings
