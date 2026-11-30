"""Matching and rules: compare what was sent with what was received in one handoff.

Pure functions only: nothing here reads files or prints.
"""

import json
from difflib import SequenceMatcher

from orthix.extract import is_negated, numbers, skeleton
from orthix.model import ERROR, INFO, WARNING, Finding, Handoff, Trace, Value

# Every finding kind, in rule-catalog order (ARCHITECTURE 4.3).
KINDS = (
    "lost_instruction", "polarity_flip", "number_changed", "added_instruction",
    "missing_value", "changed_value", "added_value",
    "missing_task", "status_changed", "unsupported_done",
)


def _score(a: str, b: str) -> float:
    """Similarity of two skeletons in [0, 1]. The one place a semantic matcher would plug in."""
    return SequenceMatcher(None, a, b).ratio()


def _match(
    sent: list[str], received: list[str], threshold: float, scores: dict[tuple[int, int], float]
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Pair sent with received instructions one-to-one (ARCHITECTURE 4.2).

    Returns (pairs, lost sent indexes, added received indexes), each sorted.
    Every full ratio computed is stored in `scores`, so callers can reuse it.
    """
    pairs: list[tuple[int, int]] = []
    free_sent = list(range(len(sent)))
    free_recv = list(range(len(received)))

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


def check_trace(trace: Trace, *, threshold: float = 0.8) -> list[Finding]:
    """All findings for every handoff, in handoff order."""
    _check_threshold(threshold)  # even with no handoffs, so a bad value never passes silently
    return [f for h in trace.handoffs for f in check_handoff(h, threshold=threshold)]


def check_handoff(handoff: Handoff, *, threshold: float = 0.8) -> list[Finding]:
    """All findings for one handoff, in rule-catalog order, then item order."""
    _check_threshold(threshold)

    hid = handoff.id
    sent, recv = handoff.sent, handoff.received
    findings: list[Finding] = []

    def add(kind: str, severity: str, message: str, **detail) -> None:
        findings.append(Finding(hid, kind, severity, message, detail))

    # --- Instruction rules -------------------------------------------------
    sent_skel = [skeleton(s) for s in sent.instructions]
    recv_skel = [skeleton(s) for s in recv.instructions]
    scores: dict[tuple[int, int], float] = {}
    pairs, lost, added = _match(sent_skel, recv_skel, threshold, scores)

    for i in lost:
        text = sent.instructions[i]
        if recv.instructions:
            # Closest over every received instruction, so a miss is easy to diagnose.
            known = {j: s for (si, j), s in scores.items() if si == i}
            j, score = _closest(sent_skel[i], recv_skel, known)
            best = recv.instructions[j]
            add("lost_instruction", ERROR,
                f'"{text}" not found in received (closest: "{best}" at {score:.2f})',
                sent=text, best_candidate=best, best_score=round(score, 2))
        else:
            add("lost_instruction", ERROR, f'"{text}" not found in received',
                sent=text, best_candidate=None, best_score=None)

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

    for j in added:
        text = recv.instructions[j]
        add("added_instruction", WARNING, f'"{text}" was not in sent', received=text)

    # --- Value rules -------------------------------------------------------
    for key, value in sent.values.items():
        if key not in recv.values:
            add("missing_value", ERROR, f"{key}: {_show(value)} missing in received",
                key=key, sent=value)

    for key, value in sent.values.items():
        if key in recv.values and not _same(value, recv.values[key]):
            got = recv.values[key]
            add("changed_value", ERROR, f"{key}: {_show(value)} -> {_show(got)}",
                key=key, sent=value, received=got)

    for key, value in recv.values.items():
        if key not in sent.values:
            add("added_value", INFO, f"{key}: {_show(value)} was not in sent",
                key=key, received=value)

    # --- Task rules --------------------------------------------------------
    recv_tasks = {t.id: t for t in recv.tasks}

    for task in sent.tasks:
        if task.id not in recv_tasks:
            add("missing_task", ERROR, f'task {task.id} "{task.title}" missing in received',
                task_id=task.id, title=task.title)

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
