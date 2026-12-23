"""Lineage: follow every instruction and value through the chain, and say where it changed.

A fact starts in a root handoff's `sent` (or appears later: on a wire, or inside an
agent) and is followed through each step: the wire of a handoff, then inside the next
agent, then the next wire. The steps use the same matcher as `check.py`, so every
change here is also a finding there, at the same place (tested).

Pure functions only: nothing here reads files or prints.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from orthix.check import _Carried, _Opts, _match, _same, _check_threshold
from orthix.extract import changed_terms, dropped_qualifiers, is_negated, numbers, skeleton
from orthix.model import SOURCES, Handoff, Payload, Trace, Value

INSTRUCTION, VALUE = "instruction", "value"
ROOT, WIRE, AGENT = "root", "wire", "agent"  # where a fact entered or an event happened
LOST, FLIPPED, RENUMBERED, CHANGED = "lost", "flipped", "renumbered", "changed"
UNQUALIFIED, SWAPPED = "unqualified", "swapped"  # with check="qualifiers" and "terms"


@dataclass(frozen=True)
class Event:
    handoff_id: str  # for AGENT: the handoff the agent sent; its parent is where it received
    where: str  # WIRE | AGENT
    change: str  # LOST | FLIPPED | RENUMBERED | UNQUALIFIED | SWAPPED (instructions) | CHANGED (values)
    before: Value
    after: Value | None  # None when lost


@dataclass
class Fact:
    kind: str  # INSTRUCTION | VALUE
    key: str | None  # the value key; None for instructions
    value: Value  # the instruction text or value as it first appeared
    handoff_id: str  # where it first appeared
    where: str  # ROOT (sent by a chain's first agent) | WIRE | AGENT
    carried: bool
    events: list[Event]
    # The least trusted source among the payloads it was in (SOURCES); None if none named one.
    source: str | None = None

    @property
    def first(self) -> Event | None:
        """The decisive event: where the fact first changed or was lost."""
        return self.events[0] if self.events else None


def _least_trusted(a: str | None, b: str | None) -> str | None:
    return max((s for s in (a, b) if s), key=SOURCES.index, default=None)


def lineage(trace: Trace, *, threshold: float = 0.8, agents: bool = True,
            check: Iterable[str] = (), qualifiers: Iterable[str] = ()) -> list[Fact]:
    """Every fact in the trace, in order of first appearance, with its events in order.

    With `agents=False`, every handoff is checked on its own, as `check_trace` does.
    `check` and `qualifiers` are those of `check_trace`.
    """
    return _follow(trace, threshold, agents, _Opts.of(check, qualifiers))[0]


def _follow(trace: Trace, threshold: float, agents: bool, opts: _Opts = _Opts()
            ) -> tuple[list[Fact], dict[str, dict[int, str]]]:
    """The facts, and for each handoff the instructions its agent received (by index in the
    parent's `received`) that came from a named source."""
    _check_threshold(threshold)
    carried = _Carried(tuple(skeleton(c) for c in trace.carry.instructions),
                       frozenset(trace.carry.values))
    facts: list[Fact] = []
    sources: dict[str, dict[int, str]] = {}
    # For each handoff, which fact each received instruction and value is.
    at_received: dict[str, tuple[list[Fact], dict[str, Fact]]] = {}

    def new(kind: str, key: str | None, value: Value, hid: str, where: str) -> Fact:
        is_carried = (carried.instruction(skeleton(value), threshold) if kind == INSTRUCTION
                      else key in carried.values)
        fact = Fact(kind, key, value, hid, where, is_carried, [])
        facts.append(fact)
        return fact

    def step(h: Handoff, where: str, before: Payload, after: Payload,
             state: tuple[list[Fact], dict[str, Fact]]) -> tuple[list[Fact], dict[str, Fact]]:
        """Move facts from `before` to `after`, recording events and new facts."""
        instr_facts, value_facts = state
        b_skel = [skeleton(s) for s in before.instructions]
        a_skel = [skeleton(s) for s in after.instructions]
        pairs, lost, _ = _match(
            b_skel, a_skel, threshold, {},
            (before.instructions, after.instructions) if opts.checks else None)
        next_instr: list[Fact | None] = [None] * len(after.instructions)

        for i in lost:
            instr_facts[i].events.append(Event(h.id, where, LOST, before.instructions[i], None))
        for i, j in pairs:
            a, b = before.instructions[i], after.instructions[j]
            if is_negated(a) != is_negated(b):
                instr_facts[i].events.append(Event(h.id, where, FLIPPED, a, b))
            elif "qualifiers" in opts.checks and dropped_qualifiers(a, b, opts.qualifiers):
                instr_facts[i].events.append(Event(h.id, where, UNQUALIFIED, a, b))
            if numbers(a) != numbers(b):
                instr_facts[i].events.append(Event(h.id, where, RENUMBERED, a, b))
            if "terms" in opts.checks and changed_terms(a, b):
                instr_facts[i].events.append(Event(h.id, where, SWAPPED, a, b))
            next_instr[j] = instr_facts[i]
        for j, text in enumerate(after.instructions):
            if next_instr[j] is None:
                next_instr[j] = new(INSTRUCTION, None, text, h.id, where)

        next_values: dict[str, Fact] = {}
        for key, value in before.values.items():
            fact = value_facts[key]
            if key not in after.values:
                fact.events.append(Event(h.id, where, LOST, value, None))
            else:
                if not _same(value, after.values[key]):
                    fact.events.append(Event(h.id, where, CHANGED, value, after.values[key]))
                next_values[key] = fact
        for key, value in after.values.items():
            if key not in next_values:
                next_values[key] = new(VALUE, key, value, h.id, where)
        mark((next_instr, next_values), after)
        return next_instr, next_values  # type: ignore[return-value]

    def mark(state: tuple[list[Fact], dict[str, Fact]], payload: Payload) -> None:
        for fact in [*state[0], *state[1].values()]:
            fact.source = _least_trusted(fact.source, payload.source)

    by_id = {h.id: h for h in trace.handoffs}
    for h in trace.handoffs:
        if agents and h.parent is not None:
            sources[h.id] = {i: f.source for i, f in enumerate(at_received[h.parent][0])
                             if f.source}
            state = step(h, AGENT, by_id[h.parent].received, h.sent, at_received[h.parent])
        else:
            state = ([new(INSTRUCTION, None, t, h.id, ROOT) for t in h.sent.instructions],
                     {k: new(VALUE, k, v, h.id, ROOT) for k, v in h.sent.values.items()})
            mark(state, h.sent)
        at_received[h.id] = step(h, WIRE, h.sent, h.received, state)
    return facts, sources
