import json
import os
import tempfile
import unittest

from orthix import Carry, Recorder, TraceError, check_trace, load_trace

BRIEF = {"instructions": ["Do not email the customer"], "values": {"budget_usd": 500}}
RUPEE = "Pay \u20b9500"


class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "run.json")

    def test_round_trip(self):
        with Recorder(self.path, run_id="nightly") as rec:
            h1 = rec.handoff("planner", "researcher", sent=BRIEF)
            rec.handoff("researcher", "writer", sent=BRIEF, received={"values": {}})
        self.assertEqual(h1, "h1")
        loaded = load_trace(self.path)
        self.assertEqual(loaded, rec.trace)
        self.assertEqual(loaded.version, 1)  # nothing needed version 2
        self.assertEqual([h.parent for h in loaded.handoffs], [None, "h1"])  # inferred
        self.assertEqual([(f.handoff_id, f.kind) for f in check_trace(loaded)],
                         [("h2", "lost_instruction"), ("h2", "missing_value")])

    def test_received_defaults_to_sent(self):
        rec = Recorder()
        rec.handoff("a", "b", sent=BRIEF)
        self.assertEqual(rec.trace.handoffs[0].sent, rec.trace.handoffs[0].received)

    def test_parent_and_carry_make_version_2(self):
        rec = Recorder(carry=Carry(values=("budget_usd",)))
        self.assertEqual(rec.trace.version, 2)
        self.assertEqual(rec.trace.carry, Carry((), ("budget_usd",)))
        rec = Recorder()
        h1 = rec.handoff("user", "lead", sent=BRIEF)
        rec.handoff("lead", "s1", sent=BRIEF, parent=h1)
        rec.handoff("lead", "s2", sent=BRIEF, parent=h1, id="fan-2")
        self.assertEqual(rec.trace.version, 2)
        self.assertEqual([(h.id, h.parent) for h in rec.trace.handoffs],
                         [("h1", None), ("h2", "h1"), ("fan-2", "h1")])

    def test_invalid_handoff_raises_at_the_call_and_records_nothing(self):
        rec = Recorder()
        rec.handoff("a", "b", sent=BRIEF)
        cases = [
            (dict(sent={"instruction": ["typo"]}), "handoffs[1].sent.instruction"),
            (dict(sent={"values": {"x": None}}), "handoffs[1].sent.values.x"),
            (dict(sent=BRIEF, parent="nope"), "handoffs[1].parent"),
            (dict(sent=BRIEF, id="h1"), "handoffs[1].id"),
        ]
        for kwargs, path in cases:
            with self.subTest(path=path):
                with self.assertRaises(TraceError) as cm:
                    rec.handoff("b", "c", **kwargs)
                self.assertEqual(cm.exception.path, path)
                self.assertEqual(len(rec.trace.handoffs), 1)
        self.assertEqual(rec.trace.version, 1)  # the failed parent= did not stick

    def test_payloads_are_copied_when_recorded(self):
        brief = {"instructions": ["Cite 3 sources"]}
        with Recorder(self.path) as rec:
            rec.handoff("a", "b", sent=brief)
            brief["instructions"].append("mutated later")
            rec.handoff("b", "c", sent=brief)
        first = load_trace(self.path).handoffs[0]
        self.assertEqual(first.sent.instructions, ("Cite 3 sources",))
        self.assertEqual(first.received.instructions, ("Cite 3 sources",))

    def test_saves_even_when_the_run_crashes(self):
        with self.assertRaises(RuntimeError):
            with Recorder(self.path) as rec:
                rec.handoff("a", "b", sent=BRIEF)
                raise RuntimeError("agent crashed")
        self.assertEqual(len(load_trace(self.path).handoffs), 1)

    def test_file_is_utf8_json_and_no_temp_file_is_left(self):
        with Recorder(self.path) as rec:
            rec.handoff("a", "b", sent={"instructions": [RUPEE]})
        with open(self.path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(f'"{RUPEE}"', text)  # readable UTF-8, not a backslash-u escape
        self.assertEqual(json.loads(text)["handoffs"][0]["sent"]["instructions"], [RUPEE])
        self.assertEqual(os.listdir(self.dir.name), ["run.json"])

    def test_in_memory_recorder_writes_nothing(self):
        cwd = os.getcwd()
        os.chdir(self.dir.name)  # so a stray relative write would show up here
        self.addCleanup(os.chdir, cwd)
        with Recorder() as rec:
            rec.handoff("a", "b", sent=BRIEF)
        self.assertEqual(os.listdir(self.dir.name), [])


if __name__ == "__main__":
    unittest.main()
