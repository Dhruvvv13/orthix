import os
import subprocess
import sys
import unittest

from orthix import (
    ERROR, INFO, WARNING, Carry, HandoffRejected, Payload, TraceError, guard,
)

SENT = {"instructions": ["Do not email the customer", "Cite at least 3 sources"],
        "values": {"budget_usd": 500}}


class WireGuardTest(unittest.TestCase):
    def test_faithful_handoff_passes(self):
        self.assertEqual(guard(SENT, SENT), [])

    def test_error_raises_with_every_finding(self):
        received = {"instructions": ["Email the customer", "Cite at least 3 sources"],
                    "values": {"budget_usd": 500, "tone": "casual"}}
        with self.assertRaises(HandoffRejected) as cm:
            guard(SENT, received)
        self.assertEqual([(f.kind, f.severity) for f in cm.exception.findings],
                         [("polarity_flip", ERROR), ("added_value", INFO)])
        self.assertEqual(str(cm.exception), "handoff rejected:\n"
                         '  error polarity_flip: "Do not email the customer" -> '
                         '"Email the customer"\n'
                         '  info added_value: tone: "casual" was not in sent')

    def test_findings_below_fail_on_are_returned(self):
        received = dict(SENT, values={"budget_usd": 500, "tone": "casual"})
        [f] = guard(SENT, received)
        self.assertEqual((f.kind, f.severity, f.handoff_id), ("added_value", INFO, "guard"))

    def test_each_fail_on_level(self):
        warning_only = dict(SENT, instructions=SENT["instructions"] + ["Be brief"])
        info_only = dict(SENT, values={"budget_usd": 500, "tone": "casual"})
        cases = [  # (received, fail_on, raises)
            (warning_only, ERROR, False), (warning_only, WARNING, True),
            (info_only, WARNING, False), (info_only, INFO, True),
        ]
        for received, fail_on, raises in cases:
            with self.subTest(fail_on=fail_on, received=received):
                if raises:
                    with self.assertRaises(HandoffRejected):
                        guard(SENT, received, fail_on=fail_on)
                else:
                    self.assertTrue(guard(SENT, received, fail_on=fail_on))

    def test_payload_objects_work_too(self):
        p = Payload(("Cite 3 sources",), {"n": 1})
        self.assertEqual(guard(p, p), [])

    def test_invalid_payload_is_a_trace_error_with_a_path(self):
        with self.assertRaises(TraceError) as cm:
            guard(SENT, {"values": {"budget_usd": None}})
        self.assertEqual(cm.exception.path, "after.values.budget_usd")
        with self.assertRaises(TraceError) as cm:
            guard({"instruction": ["x"]}, SENT)  # a typo must not check nothing
        self.assertEqual(cm.exception.path, "before.instruction")

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            guard(SENT, SENT, fail_on="fatal")
        with self.assertRaises(ValueError):
            guard(SENT, SENT, threshold=0)


class AgentGuardTest(unittest.TestCase):
    """guard(what the agent received, what it is about to send, agent=...)."""

    def test_dropping_an_instruction_is_a_warning(self):
        about_to_send = dict(SENT, instructions=["Cite at least 3 sources"])
        [f] = guard(SENT, about_to_send, agent="researcher")
        self.assertEqual((f.kind, f.severity, f.where), ("lost_instruction", WARNING, "agent"))

    def test_dropping_a_carried_instruction_raises(self):
        about_to_send = dict(SENT, instructions=["Cite at least 3 sources"])
        with self.assertRaises(HandoffRejected):
            guard(SENT, about_to_send, agent="researcher",
                  carry=Carry(instructions=("Do not email the customer",)))

    def test_adding_instructions_is_fine_inside_an_agent(self):
        about_to_send = dict(SENT, instructions=SENT["instructions"] + ["Write in French"])
        self.assertEqual(guard(SENT, about_to_send, agent="researcher"), [])
        with self.assertRaises(HandoffRejected):  # but on the wire it is a warning
            guard(SENT, about_to_send, fail_on=WARNING)


class DemoTest(unittest.TestCase):
    def test_guard_demo_runs_and_rejects(self):
        demo = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                            "examples", "guard_demo.py")
        result = subprocess.run([sys.executable, demo], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.stdout, "handoff rejected:\n"
                         '  error lost_instruction: carried: "Never share raw customer data" '
                         'not passed on (closest: "Cite at least 2 sources" at 0.35)\n')


if __name__ == "__main__":
    unittest.main()
