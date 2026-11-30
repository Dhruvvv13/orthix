import random
import unittest

from orthix import ERROR, INFO, WARNING, Finding, Handoff, Payload, Task, check_handoff
from orthix.check import _closest, _score
from orthix.extract import skeleton


def handoff(sent=None, received=None) -> Handoff:
    return Handoff("h1", "planner", "researcher", sent or Payload(), received or Payload())


def instr(sent: list[str], received: list[str], **kw) -> list[Finding]:
    return check_handoff(handoff(Payload(tuple(sent)), Payload(tuple(received))), **kw)


def values(sent: dict, received: dict) -> list[Finding]:
    return check_handoff(handoff(Payload(values=sent), Payload(values=received)))


def tasks(sent: list[Task], received: list[Task]) -> list[Finding]:
    return check_handoff(handoff(Payload(tasks=tuple(sent)), Payload(tasks=tuple(received))))


def kinds(findings: list[Finding]) -> list[str]:
    return [f.kind for f in findings]


class LostInstructionTest(unittest.TestCase):
    def test_fires_with_closest_candidate(self):
        found = instr(["Cite at least 3 sources"], ["Book a flight"])
        self.assertEqual(kinds(found), ["lost_instruction", "added_instruction"])
        f = found[0]
        self.assertEqual(f.severity, ERROR)
        self.assertEqual(f.detail["best_candidate"], "Book a flight")
        self.assertLess(f.detail["best_score"], 0.8)
        self.assertRegex(f.message, r'^"Cite at least 3 sources" not found in received '
                                    r'\(closest: "Book a flight" at 0\.\d\d\)$')

    def test_fires_with_nothing_received(self):
        [f] = instr(["Cite at least 3 sources"], [])
        self.assertEqual(f.message, '"Cite at least 3 sources" not found in received')
        self.assertIsNone(f.detail["best_candidate"])
        self.assertIsNone(f.detail["best_score"])

    def test_faithful_rewording_above_threshold_is_not_lost(self):
        self.assertEqual(instr(["Cite at least 3 sources"], ["Please cite at least 3 sources."]), [])

    def test_threshold_controls_matching(self):
        pair = (["Cite at least 3 sources"], ["Please cite at least 3 sources."])
        self.assertEqual(kinds(instr(*pair, threshold=1.0)),
                         ["lost_instruction", "added_instruction"])

    def test_closest_ties_pick_first_received(self):
        # Both candidates score exactly the same against the sent instruction.
        [f, *_] = instr(["Email the customer"], ["Call the vendor x", "Call the vendor z"])
        self.assertEqual(f.detail["best_candidate"], "Call the vendor x")

    def test_score_equal_to_threshold_matches(self):
        a, b = "Send the weekly report", "Send the weekly reports"
        exact = _score(skeleton(a), skeleton(b))
        self.assertEqual(instr([a], [b], threshold=exact), [])


class PolarityFlipTest(unittest.TestCase):
    def test_fires(self):
        [f] = instr(["Do not email the customer"], ["Email the customer"])
        self.assertEqual((f.kind, f.severity), ("polarity_flip", ERROR))
        self.assertEqual(f.message, '"Do not email the customer" -> "Email the customer"')
        self.assertEqual(f.detail, {"sent": "Do not email the customer",
                                    "received": "Email the customer"})

    def test_different_negation_words_same_polarity(self):
        self.assertEqual(instr(["Do not email the customer"], ["Never email the customer"]), [])
        self.assertEqual(instr(["Don\u2019t email the customer"], ["do not email the customer"]), [])


class NumberChangedTest(unittest.TestCase):
    def test_fires(self):
        [f] = instr(["Cite at least 3 sources"], ["Cite at least 2 sources"])
        self.assertEqual((f.kind, f.severity), ("number_changed", ERROR))
        self.assertEqual(f.detail["sent_numbers"], [3.0])
        self.assertEqual(f.detail["received_numbers"], [2.0])

    def test_repeated_number_dropped(self):
        [f] = instr(["Book 2 rooms for 2 adults"], ["Book 2 rooms for adults"])
        self.assertEqual((f.kind, f.detail["sent_numbers"], f.detail["received_numbers"]),
                         ("number_changed", [2.0, 2.0], [2.0]))

    def test_same_number_written_differently(self):
        self.assertEqual(instr(["Keep the budget at $1,200"], ["Keep the budget at $1.2k"]), [])

    def test_flip_and_number_change_both_reported(self):
        found = instr(["Do not spend more than $500"], ["Spend more than $50"])
        self.assertEqual(kinds(found), ["polarity_flip", "number_changed"])


class AddedInstructionTest(unittest.TestCase):
    def test_fires(self):
        [f] = instr([], ["Email the customer"])
        self.assertEqual((f.kind, f.severity), ("added_instruction", WARNING))
        self.assertEqual(f.message, '"Email the customer" was not in sent')

    def test_matched_instruction_is_not_added(self):
        self.assertEqual(instr(["Email the customer"], ["email the customer."]), [])


class ValueRulesTest(unittest.TestCase):
    def test_missing_value(self):
        [f] = values({"budget_usd": 500}, {})
        self.assertEqual((f.kind, f.severity), ("missing_value", ERROR))
        self.assertEqual(f.message, "budget_usd: 500 missing in received")

    def test_changed_value(self):
        [f] = values({"region": "EU"}, {"region": "US"})
        self.assertEqual((f.kind, f.severity), ("changed_value", ERROR))
        self.assertEqual(f.message, 'region: "EU" -> "US"')
        self.assertEqual(f.detail, {"key": "region", "sent": "EU", "received": "US"})

    def test_added_value(self):
        [f] = values({}, {"region": "EU"})
        self.assertEqual((f.kind, f.severity), ("added_value", INFO))
        self.assertEqual(f.message, 'region: "EU" was not in sent')

    def test_numbers_compare_as_numbers(self):
        self.assertEqual(values({"budget_usd": 500}, {"budget_usd": 500.0}), [])

    def test_booleans_are_not_numbers(self):
        self.assertEqual(kinds(values({"refundable": True}, {"refundable": 1})), ["changed_value"])
        self.assertEqual(kinds(values({"limit": 0}, {"limit": False})), ["changed_value"])
        self.assertEqual(values({"refundable": True}, {"refundable": True}), [])

    def test_string_is_not_a_number(self):
        self.assertEqual(kinds(values({"budget_usd": 500}, {"budget_usd": "500"})),
                         ["changed_value"])


class TaskRulesTest(unittest.TestCase):
    def test_missing_task(self):
        [f] = tasks([Task("t1", "pending", "Find pricing data")], [])
        self.assertEqual((f.kind, f.severity), ("missing_task", ERROR))
        self.assertEqual(f.message, 'task t1 "Find pricing data" missing in received')

    def test_task_matched_by_id_not_title(self):
        self.assertEqual(tasks([Task("t1", "pending", "Find pricing")],
                               [Task("t1", "pending", "Find prices")]), [])

    def test_status_changed(self):
        [f] = tasks([Task("t1", "pending")], [Task("t1", "in_progress")])
        self.assertEqual((f.kind, f.severity), ("status_changed", WARNING))
        self.assertEqual(f.message, "task t1: pending -> in_progress")

    def test_unsupported_done(self):
        found = tasks([Task("t1", "pending", "Find pricing data")],
                      [Task("t1", "done", "Find pricing data")])
        self.assertEqual(kinds(found), ["status_changed", "unsupported_done"])
        self.assertEqual(found[1].severity, ERROR)
        self.assertEqual(found[1].message, 'task t1 "Find pricing data" is done with no evidence')

    def test_done_with_evidence_is_supported(self):
        self.assertEqual(tasks([Task("t1", "done", evidence=("report.pdf",))],
                               [Task("t1", "done", evidence=("report.pdf",))]), [])

    def test_done_without_evidence_on_sent_side_only_is_not_flagged(self):
        self.assertEqual(kinds(tasks([Task("t1", "done")], [Task("t1", "failed")])),
                         ["status_changed"])


class MatcherTest(unittest.TestCase):
    def test_one_to_one(self):
        # Two sent instructions compete for one received; the better one wins.
        found = instr(["Cite at least 3 sources", "Cite at least 3 good sources"],
                      ["Cite at least 3 sources"])
        self.assertEqual(kinds(found), ["lost_instruction"])
        self.assertEqual(found[0].detail["sent"], "Cite at least 3 good sources")

    def test_greedy_takes_best_score_first(self):
        # Both sent instructions clear 0.75 against the one received; 0.81 beats 0.79.
        found = instr(["Cite at least 3 good sources", "Cite at least 3 sources now"],
                      ["Please cite at least 3 sources"], threshold=0.75)
        self.assertEqual(kinds(found), ["lost_instruction"])
        self.assertEqual(found[0].detail["sent"], "Cite at least 3 good sources")

    def test_received_instruction_is_used_once(self):
        found = instr(["Please cite 3 sources"],
                      ["Please cite 3 sources now", "Kindly cite 3 sources"], threshold=0.75)
        self.assertEqual(kinds(found), ["added_instruction"])
        self.assertEqual(found[0].detail["received"], "Kindly cite 3 sources")

    def test_equal_scores_pair_the_earlier_sent(self):
        found = instr(["Call the vendor A", "Call the vendor B"], ["Call the vendor C"])
        self.assertEqual(kinds(found), ["lost_instruction"])
        self.assertEqual(found[0].detail["sent"], "Call the vendor B")

    def test_closest_equals_brute_force(self):
        # Branch and bound must give the same answer as scoring every candidate,
        # including first-index-wins on ties. Small alphabets make ties common.
        rng = random.Random(7)
        word = lambda: "".join(rng.choice("abc ") for _ in range(rng.randint(0, 8)))
        for case in range(300):
            a, received = word(), [word() for _ in range(rng.randint(1, 6))]
            scores = [_score(a, b) for b in received]
            expected = (scores.index(max(scores)), max(scores))
            with self.subTest(case=case, a=a, received=received):
                self.assertEqual(_closest(a, received, {}), expected)
                self.assertEqual(_closest(a, received, dict(enumerate(scores))), expected)

    def test_lost_closest_reuses_matcher_scores_correctly(self):
        # Shuffled word sets pass the quick prefilter but mostly fail the threshold, so
        # check_handoff reuses scores from the matcher. The result must match brute force.
        rng = random.Random(11)
        words = "send the weekly report to finance before noon".split()

        def phrase():
            picked = rng.sample(words, rng.randint(3, len(words)))
            return " ".join(picked)

        for case in range(60):
            sent = [phrase() for _ in range(rng.randint(1, 4))]
            received = [phrase() for _ in range(rng.randint(1, 4))]
            for f in instr(sent, received):
                if f.kind != "lost_instruction":
                    continue
                a = skeleton(f.detail["sent"])
                scores = [_score(a, skeleton(b)) for b in received]
                best = max(scores)
                with self.subTest(case=case, sent=f.detail["sent"]):
                    self.assertEqual(f.detail["best_candidate"], received[scores.index(best)])
                    self.assertEqual(f.detail["best_score"], round(best, 2))

    def test_exact_skeleton_beats_order(self):
        # Received order differs; exact skeletons still pair up correctly.
        found = instr(["Email the customer", "Cite at least 3 sources"],
                      ["Cite at least 4 sources", "Do not email the customer"])
        self.assertEqual(kinds(found), ["polarity_flip", "number_changed"])
        self.assertEqual(found[0].detail["received"], "Do not email the customer")

    def test_duplicates_pair_one_each(self):
        self.assertEqual(kinds(instr(["Email the customer"] * 2, ["Email the customer"])),
                         ["lost_instruction"])


class ContractTest(unittest.TestCase):
    FULL = Payload(
        instructions=("Do not email the customer", "Cite at least 3 sources", "Budget is $1.2k"),
        values={"budget_usd": 500, "region": "EU", "refundable": False, "ratio": 0.5},
        tasks=(Task("t1", "pending", "Find pricing data"),
               Task("t2", "done", "Draft summary", ("notes.md",)),
               Task("t3", "failed")),
    )

    def test_identical_payloads_give_no_findings(self):
        # Invariant from the roadmap. Note: unsupported_done looks at the received side
        # alone, so a done task with no evidence fires even when both sides match.
        self.assertEqual(check_handoff(handoff(self.FULL, self.FULL)), [])
        self.assertEqual(check_handoff(handoff()), [])

    def test_rule_catalog_order(self):
        sent = Payload(
            instructions=("Do not email the customer", "Cite at least 3 sources", "Book a hotel"),
            values={"a": 1, "b": "x"},
            tasks=(Task("t1", "pending"), Task("t2", "pending")),
        )
        received = Payload(
            instructions=("Email the customer", "Cite at least 2 sources", "Call the vendor"),
            values={"b": "y", "c": True},
            tasks=(Task("t2", "done"),),
        )
        self.assertEqual(kinds(check_handoff(handoff(sent, received))), [
            "lost_instruction", "polarity_flip", "number_changed", "added_instruction",
            "missing_value", "changed_value", "added_value",
            "missing_task", "status_changed", "unsupported_done",
        ])

    def test_output_is_deterministic(self):
        h = handoff(Payload(("A b c", "A b d", "x y z")), Payload(("A b e", "x y q", "A b c")))
        self.assertEqual(check_handoff(h), check_handoff(h))

    def test_bad_threshold_raises(self):
        for bad in (0, -0.1, 1.01):
            with self.subTest(threshold=bad), self.assertRaises(ValueError):
                check_handoff(handoff(), threshold=bad)

    def test_to_dict(self):
        [f] = values({"region": "EU"}, {"region": "US"})
        self.assertEqual(f.to_dict(), {
            "handoff_id": "h1", "kind": "changed_value", "severity": "error",
            "message": 'region: "EU" -> "US"',
            "detail": {"key": "region", "sent": "EU", "received": "US"},
        })


if __name__ == "__main__":
    unittest.main()
