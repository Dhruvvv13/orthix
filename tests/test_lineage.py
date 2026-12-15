import random
import unittest
from collections import Counter

from orthix import Carry, Handoff, Payload, Trace, check_trace, load_trace
from orthix.lineage import (
    AGENT, CHANGED, FLIPPED, INSTRUCTION, LOST, RENUMBERED, ROOT, VALUE, WIRE, lineage,
)
from test_cli import EXAMPLE_TRACE

# Distinct bodies, so matching is exact and every change is unambiguous. "#" is a number.
BODIES = ["email the customer", "exceed # pages", "cite fewer than # sources",
          "share raw data", "publish before Friday", "book more than # flights",
          "spend over # dollars", "use passive voice"]


def render(neg: bool, body: str, n: int) -> str:
    text = ("Do not " + body if neg else body[0].upper() + body[1:])
    return text.replace("#", str(n))


class ExampleTest(unittest.TestCase):
    def test_example_lineage(self):
        facts = lineage(load_trace(EXAMPLE_TRACE))
        got = [(f.value if f.kind == INSTRUCTION else f.key, f.handoff_id, f.where, f.carried,
                [(e.handoff_id, e.where, e.change) for e in f.events]) for f in facts]
        self.assertEqual(got, [
            ("Do not email the customer", "h1", ROOT, False, [("h1", WIRE, FLIPPED)]),
            ("Cite at least 3 sources", "h1", ROOT, False, [("h1", WIRE, RENUMBERED)]),
            ("Only use sources published after 2023", "h1", ROOT, False, [("h1", WIRE, LOST)]),
            ("Never share raw customer data", "h1", ROOT, True, [("h2", AGENT, LOST)]),
            ("budget_usd", "h1", ROOT, True, [("h2", WIRE, CHANGED), ("h4", AGENT, CHANGED)]),
            ("region", "h1", ROOT, False, []),
            ("deadline", "h1", ROOT, False, [("h2", WIRE, LOST)]),
            ("Include a pricing table", "h1", WIRE, False, [("h3", AGENT, LOST)]),
            ("Keep the report under 800 words", "h2", AGENT, False, [("h3", AGENT, RENUMBERED)]),
            ("tone", "h2", WIRE, False, []),
            ("Don't publish before Friday", "h4", AGENT, False, []),
            ("Link the 3 sources", "h4", AGENT, False, []),
            ("approved", "h4", AGENT, False, []),
        ])

    def test_budget_keeps_both_values(self):
        budget = next(f for f in lineage(load_trace(EXAMPLE_TRACE)) if f.key == "budget_usd")
        self.assertEqual([(e.before, e.after) for e in budget.events], [(500, 50), (50, 500)])
        self.assertEqual(budget.first.handoff_id, "h2")  # the decisive step

    def test_wire_only_treats_every_handoff_as_a_root(self):
        facts = lineage(load_trace(EXAMPLE_TRACE), agents=False)
        self.assertTrue(all(e.where == WIRE for f in facts for e in f.events))
        self.assertNotIn(AGENT, {f.where for f in facts})

    def test_bad_threshold_raises(self):
        with self.assertRaises(ValueError):
            lineage(Trace(1, "t"), threshold=0)


class PlantedCorruptionTest(unittest.TestCase):
    """The ROADMAP_V2 Phase 3 "done when": one corruption planted at a known step of a
    random chain (2 to 8 agents, fan-out included) is blamed on exactly that step."""

    CORRUPTIONS = ["flip", "renumber", "drop_instruction", "change_value", "drop_value"]
    EXPECTED = {"flip": (INSTRUCTION, FLIPPED, "polarity_flip"),
                "renumber": (INSTRUCTION, RENUMBERED, "number_changed"),
                "drop_instruction": (INSTRUCTION, LOST, "lost_instruction"),
                "change_value": (VALUE, CHANGED, "changed_value"),
                "drop_value": (VALUE, LOST, "missing_value")}

    @staticmethod
    def corrupt(payload: Payload, how: str, rng: random.Random, spec: list) -> Payload:
        if how in ("flip", "renumber", "drop_instruction"):
            k = rng.randrange(len(spec))
            neg, body, n = spec[k]
            if how == "drop_instruction":
                instructions = payload.instructions[:k] + payload.instructions[k + 1:]
            else:
                new = render(not neg, body, n) if how == "flip" else render(neg, body, n + 1)
                instructions = payload.instructions[:k] + (new,) + payload.instructions[k + 1:]
            return Payload(instructions, payload.values)
        key = rng.choice(sorted(payload.values))
        values = dict(payload.values)
        if how == "change_value":
            values[key] += 1
        else:
            del values[key]
        return Payload(payload.instructions, values)

    def test_blame_names_the_planted_step(self):
        rng = random.Random(20261215)
        for trial in range(300):
            agents = rng.randint(2, 8)
            # Bodies containing "#" keep a number, so renumbering always changes something.
            spec = [(rng.random() < 0.5, body, rng.randint(1, 9))
                    for body in rng.sample(BODIES, rng.randint(2, 6))]
            how = rng.choice(self.CORRUPTIONS)
            if how == "renumber":
                spec = [s for s in spec if "#" in s[1]] or [(False, "exceed # pages", 3)]
            base = Payload(tuple(render(*s) for s in spec),
                           {f"v{i}": rng.randint(1, 100) for i in range(rng.randint(1, 4))})
            # A random tree: handoff i is sent by the receiver of an earlier handoff.
            shape = [None] + [rng.randrange(i) for i in range(1, agents - 1)]
            target = rng.randrange(len(shape))
            where = WIRE if shape[target] is None or rng.random() < 0.5 else AGENT

            handoffs, received = [], {}
            for i, parent in enumerate(shape):
                sent = base if parent is None else received[parent]
                if i == target and where == AGENT:
                    sent = self.corrupt(sent, how, rng, spec)
                recv = sent
                if i == target and where == WIRE:
                    recv = self.corrupt(sent, how, rng, spec)
                received[i] = recv
                frm = "a0" if parent is None else f"a{parent + 1}"
                handoffs.append(Handoff(f"h{i}", frm, f"a{i + 1}", sent, recv,
                                        None if parent is None else f"h{parent}"))
            trace = Trace(2, "t", tuple(handoffs))

            kind, change, finding_kind = self.EXPECTED[how]
            with self.subTest(trial=trial, agents=agents, how=how, where=where):
                events = [(f.kind, e.handoff_id, e.where, e.change)
                          for f in lineage(trace) for e in f.events]
                self.assertEqual(events, [(kind, f"h{target}", where, change)])
                findings = [(f.handoff_id, f.where, f.kind) for f in check_trace(trace)]
                self.assertEqual(findings, [(f"h{target}", where, finding_kind)])


class AgreementTest(unittest.TestCase):
    """On messy random traces, every lineage event is a finding at the same place, and
    every fact that appears after the start is an added_* finding (where one exists)."""

    TO_FINDING = {(INSTRUCTION, LOST): "lost_instruction", (VALUE, LOST): "missing_value",
                  (INSTRUCTION, FLIPPED): "polarity_flip",
                  (INSTRUCTION, RENUMBERED): "number_changed",
                  (VALUE, CHANGED): "changed_value"}
    ORIGIN_FINDING = {(INSTRUCTION, WIRE): "added_instruction", (VALUE, WIRE): "added_value",
                      (VALUE, AGENT): "added_value"}  # an agent's own instructions: no finding

    def test_lineage_and_findings_agree(self):
        rng = random.Random(7)
        pool = [render(neg, body, n) for body in BODIES for neg in (False, True)
                for n in (2, 3)] + ["Email the customers", "Spend over 5 dollar"]

        def payload() -> Payload:
            return Payload(tuple(rng.sample(pool, rng.randint(0, 6))),
                           {k: rng.choice([1, 2, "x", True]) for k in
                            rng.sample(["a", "b", "c", "d"], rng.randint(0, 4))})

        for trial in range(300):
            n = rng.randint(1, 7)
            handoffs = []
            for i in range(n):
                parent = None if i == 0 or rng.random() < 0.2 else rng.randrange(i)
                frm = "a0" if parent is None else handoffs[parent].to_agent
                handoffs.append(Handoff(f"h{i}", frm, f"a{i + 1}", payload(), payload(),
                                        None if parent is None else f"h{parent}"))
            trace = Trace(2, "t", tuple(handoffs), Carry(("Share raw data",), ("a",)))
            threshold = rng.choice([0.5, 0.8, 1.0])
            facts = lineage(trace, threshold=threshold)
            from_lineage = Counter(
                (e.handoff_id, e.where, self.TO_FINDING[f.kind, e.change])
                for f in facts for e in f.events)
            from_lineage += Counter(
                (f.handoff_id, f.where, self.ORIGIN_FINDING[f.kind, f.where])
                for f in facts if (f.kind, f.where) in self.ORIGIN_FINDING)
            wanted = set(self.TO_FINDING.values()) | set(self.ORIGIN_FINDING.values())
            from_check = Counter((f.handoff_id, f.where, f.kind)
                                 for f in check_trace(trace, threshold=threshold)
                                 if f.kind in wanted)
            with self.subTest(trial=trial):
                self.assertEqual(from_lineage, from_check)
                # Carried means the same thing in both views.
                carried_lost = {(e.handoff_id, f.value if f.kind == INSTRUCTION else f.key)
                                for f in facts for e in f.events
                                if f.carried and e.change == LOST and e.where == AGENT}
                carried_found = {(f.handoff_id, f.detail.get("sent") if f.kind ==
                                  "lost_instruction" else f.detail["key"])
                                 for f in check_trace(trace, threshold=threshold)
                                 if f.where == AGENT and f.detail.get("carried")}
                # Lineage reports a fact's original text; check reports the text as the
                # agent received it. Compare by place and key only for values.
                self.assertEqual({p for p, _ in carried_lost}, {p for p, _ in carried_found})


if __name__ == "__main__":
    unittest.main()
