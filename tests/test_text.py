import os
import unittest

from orthix import (
    HandoffRejected, Payload, Recorder, check_text, check_trace, guard, lineage, load_trace,
    parse_text,
)
from test_cli import EXAMPLE_TRACE, EXAMPLES, CliTestCase, run

EXAMPLE_TEXT = os.path.join(EXAMPLES, "trace_text.json")


class ParseTextTest(unittest.TestCase):
    """Every extraction rule, with a case that applies it and a near miss that doesn't."""

    CASES = [  # (name, text, instructions, values)
        ("sentences split", "Do not email. Cite 3 sources.", ("Do not email", "Cite 3 sources"), {}),
        ("! and ? end sentences", "Stop now! Is it done? yes", ("Stop now!", "Is it done? yes"), {}),
        ("decimal not split", "Reply in 2.4 hours.", ("Reply in 2.4 hours",), {}),
        ("lowercase after . not split", "Use tools e.g. search.", ("Use tools e.g. search",), {}),
        ("digit starts a sentence", "Be brief. 3 sources max.", ("Be brief", "3 sources max"), {}),
        ("one trailing period only", "Wait...", ("Wait..",), {}),
        ("bullets", "- Be brief\n* Be kind\n+ Be fast\n\u2022 Be right",
         ("Be brief", "Be kind", "Be fast", "Be right"), {}),
        ("numbered", "1. First step\n2) Second step", ("First step", "Second step"), {}),
        ("number without space is text", "2.5 is the ratio", ("2.5 is the ratio",), {}),
        ("heading skipped", "# Brief\n## Rules\nBe brief", ("Be brief",), {}),
        ("label skipped", "Constraints:\nBe brief", ("Be brief",), {}),
        ("long line ending in : kept", "Please follow these five rules below:",
         ("Please follow these five rules below:",), {}),
        ("blank lines and CRLF", "Be brief\r\n\r\n  \r\nBe kind", ("Be brief", "Be kind"), {}),
        ("int value", "budget_usd: 500", (), {"budget_usd": 500}),
        ("equals sign", "region = EU", (), {"region": "EU"}),
        ("float value", "ratio: 0.5", (), {"ratio": 0.5}),
        ("500.0 stays a float", "budget: 500.0", (), {"budget": 500.0}),
        ("thousands separator", "total: 1,500", (), {"total": 1500}),
        ("negative", "delta: -3", (), {"delta": -3}),
        ("boolean any case", "approved: TRUE\nsent: false", (), {"approved": True, "sent": False}),
        ("key lowercased", "Budget: 500", (), {"budget": 500}),
        ("date stays a string", "deadline: 2026-12-05", (), {"deadline": "2026-12-05"}),
        ("currency stays a string", "price: $500", (), {"price": "$500"}),
        ("three words is a value", "tone: casual and warm", (), {"tone": "casual and warm"}),
        ("four words is an instruction", "Note: never share raw data",
         ("Note: never share raw data",), {}),
        ("two-word key is an instruction", "Remember this: be brief",
         ("Remember this: be brief",), {}),
        ("bulleted value", "- budget: 500", (), {"budget": 500}),
        ("repeated key keeps the last", "n: 1\nn: 2", (), {"n": 2}),
        ("value mid-line is text", "Be brief. budget: 5", ("Be brief. budget: 5",), {}),
        ("empty", "", (), {}),
    ]

    def test_each_rule(self):
        for name, text, instructions, values in self.CASES:
            with self.subTest(name):
                self.assertEqual(parse_text(text), Payload(instructions, values))

    def test_value_types_are_exact(self):
        values = parse_text("a: 500\nb: 500.0\nc: true").values
        self.assertEqual([type(values[k]) for k in "abc"], [int, float, bool])


class ProseExampleTest(unittest.TestCase):
    """ROADMAP_V3 Phase 1 "done when": the example written as prose gives the same
    findings as the JSON version."""

    @staticmethod
    def shape(trace):
        return [(f.handoff_id, f.where, f.kind, f.severity) for f in check_trace(trace)]

    def test_same_findings_as_json(self):
        self.assertEqual(self.shape(load_trace(EXAMPLE_TEXT)), self.shape(load_trace(EXAMPLE_TRACE)))

    def test_same_lineage_as_json(self):
        def events(trace):
            return [(f.kind, f.key, [(e.handoff_id, e.where, e.change) for e in f.events])
                    for f in lineage(trace)]
        self.assertEqual(events(load_trace(EXAMPLE_TEXT)), events(load_trace(EXAMPLE_TRACE)))

    def test_trace_mixes_text_and_json_payloads(self):
        trace = load_trace(EXAMPLE_TEXT)
        self.assertEqual(trace.version, 3)
        self.assertEqual(trace.handoffs[2].received.tasks[1].id, "t2")  # JSON tasks
        self.assertEqual(trace.handoffs[0].sent.values["budget_usd"], 500)  # from prose


class TextApiTest(unittest.TestCase):
    def test_check_text(self):
        found = check_text("Do not email the customer.\nbudget: 500",
                           "Email the customer.\nbudget: 50")
        self.assertEqual([(f.kind, f.message) for f in found], [
            ("polarity_flip", '"Do not email the customer" -> "Email the customer"'),
            ("changed_value", "budget: 500 -> 50"),
        ])
        with self.assertRaises(ValueError):
            check_text("a", "a", threshold=0)

    def test_guard_accepts_text(self):
        self.assertEqual(guard("Cite 3 sources. Be brief.", "Be brief. Cite 3 sources."), [])
        with self.assertRaises(HandoffRejected):
            guard("Never share raw data. Be brief.", "Be brief.", agent="a",
                  carry=__import__("orthix").Carry(instructions=("Never share raw data",)))

    def test_recorder_accepts_text_and_uses_version_3(self):
        rec = Recorder()
        h1 = rec.handoff("a", "b", sent={"instructions": ["Be brief"]})
        self.assertEqual(rec.trace.version, 1)
        rec.handoff("b", "c", sent="Be brief.\nbudget: 5", parent=h1)
        self.assertEqual(rec.trace.version, 3)
        self.assertEqual(rec.trace.handoffs[1].sent, Payload(("Be brief",), {"budget": 5}))
        rec.handoff("c", "d", sent={"instructions": ["Be brief"]}, parent="h2")
        self.assertEqual(rec.trace.version, 3)  # a later parent= must not go back to 2


class CheckTextCliTest(CliTestCase):
    def text(self, content: str, name: str) -> str:
        path = os.path.join(self.dir.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        return path

    def test_report_and_exit_codes(self):
        sent = self.text("Do not email the customer.\nbudget_usd: 500\n", "sent.txt")
        same = self.text("Don't email the customer\nbudget_usd: 500.0\n", "same.txt")
        bad = self.text("Email the customer.\nbudget_usd: 500\n", "bad.txt")
        self.assertEqual(run("check-text", sent, same), (0, "orthix: run text | 1 handoff | "
                                                           "no findings\n", ""))
        self.assertEqual(run("check-text", sent, bad), (1, (
            "orthix: run text | 1 handoff | 1 finding (1 error)\n\n"
            "h1  sent -> received\n"
            '  error    polarity_flip  "Do not email the customer" -> "Email the customer"\n'), ""))

    def test_flags(self):
        sent = self.text("Be brief.\n", "s.txt")
        recv = self.text("Be brief. Be kind.\n", "r.txt")
        self.assertEqual(run("check-text", sent, recv)[0], 0)  # a warning only
        self.assertEqual(run("check-text", sent, recv, "--fail-on", "warning")[0], 1)
        self.assertEqual(run("check-text", sent, recv, "--fail-on", "warning",
                             "--ignore", "added_instruction")[0], 0)
        out = run("check-text", sent, recv, "--json")[1]
        self.assertIn('"kind":"added_instruction"', out)

    def test_stdin_and_bom(self):
        # A BOM left in place would turn "budget: 5" into an instruction, not a value.
        recv = self.text("budget: 5\n", "r.txt")
        code, out, _ = run("check-text", "-", recv, stdin=b"\xef\xbb\xbfbudget: 5\n")
        self.assertEqual((code, out), (0, "orthix: run text | 1 handoff | no findings\n"))

    def test_bad_input(self):
        recv = self.text("x", "r.txt")
        code, out, err = run("check-text", os.path.join(self.dir.name, "missing.txt"), recv)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("orthix: error: "), err)
        bad = os.path.join(self.dir.name, "bad.txt")
        with open(bad, "wb") as fh:
            fh.write(b"\xff")
        self.assertEqual(run("check-text", bad, recv)[2],
                         f"orthix: error: {bad}: not valid UTF-8 (byte 0xff at offset 0)\n")
        self.assertEqual(run("check-text", "-", "-")[0], 2)
        self.assertEqual(run("check-text", recv, recv, "--threshold", "2")[0], 2)
        self.assertEqual(run("check-text", recv)[0], 2)


if __name__ == "__main__":
    unittest.main()
