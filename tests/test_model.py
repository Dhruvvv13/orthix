import copy
import json
import os
import tempfile
import unittest
from unittest import mock

from orthix import (
    Carry, Handoff, Payload, Task, Trace, TraceError, check_trace, load_trace, parse_trace,
)

# The example from DATABASE_SCHEMA section 1.
VALID = {
    "version": 1,
    "run_id": "demo-1",
    "handoffs": [
        {
            "id": "h1",
            "from": "planner",
            "to": "researcher",
            "sent": {
                "instructions": ["Do not email the customer", "Cite at least 3 sources"],
                "values": {"budget_usd": 500, "region": "EU"},
                "tasks": [{"id": "t1", "title": "Find pricing data", "status": "pending"}],
            },
            "received": {
                "instructions": ["Email the customer", "Cite at least 3 sources"],
                "values": {"budget_usd": 50, "region": "EU"},
                "tasks": [{"id": "t1", "title": "Find pricing data", "status": "done",
                           "evidence": []}],
            },
        }
    ],
}


def edited(edit) -> dict:
    """A deep copy of VALID with `edit(trace, handoff, sent_payload)` applied."""
    obj = copy.deepcopy(VALID)
    edit(obj, obj["handoffs"][0], obj["handoffs"][0]["sent"])
    return obj


def next_handoff(hid: str, frm: str, to: str, **extra) -> dict:
    return {"id": hid, "from": frm, "to": to, "sent": {}, "received": {}, **extra}


def parents(version: int, *handoffs: dict) -> dict:
    trace = parse_trace({"version": version, "handoffs": list(handoffs)})
    return {h.id: h.parent for h in trace.handoffs}


class ParentTest(unittest.TestCase):
    """Trace version 2: explicit parents, and the parents inferred for every version."""

    def test_inferred_when_receiver_sends_next(self):
        for version in (1, 2):
            with self.subTest(version=version):
                self.assertEqual(parents(version,
                                         next_handoff("h1", "planner", "researcher"),
                                         next_handoff("h2", "researcher", "writer"),
                                         next_handoff("h3", "planner", "reviewer")),
                                 {"h1": None, "h2": "h1", "h3": None})

    def test_example_trace_is_one_chain(self):
        path = os.path.join(os.path.dirname(__file__), "..", "examples", "trace.json")
        trace = load_trace(path)
        self.assertEqual([h.parent for h in trace.handoffs], [None, "h1", "h2", "h3"])

    def test_explicit_fan_out_and_fan_in(self):
        # A lead agent briefs two subagents in parallel; each reports back.
        self.assertEqual(parents(2,
                                 next_handoff("h1", "user", "lead"),
                                 next_handoff("h2", "lead", "s1", parent="h1"),
                                 next_handoff("h3", "lead", "s2", parent="h1"),
                                 next_handoff("h4", "s1", "lead", parent="h2"),
                                 next_handoff("h5", "s2", "lead", parent="h3")),
                         {"h1": None, "h2": "h1", "h3": "h1", "h4": "h2", "h5": "h3"})

    def test_explicit_parent_overrides_inference(self):
        self.assertEqual(parents(2,
                                 next_handoff("h1", "x", "b"),
                                 next_handoff("h2", "y", "b"),
                                 next_handoff("h3", "b", "z", parent="h1")),
                         {"h1": None, "h2": None, "h3": "h1"})

    def test_explicit_null_starts_a_chain(self):
        self.assertEqual(parents(2,
                                 next_handoff("h1", "a", "b"),
                                 next_handoff("h2", "b", "c", parent=None)),
                         {"h1": None, "h2": None})

    def test_version_2_without_parents_checks_like_version_1(self):
        self.assertEqual(check_trace(parse_trace(dict(VALID, version=2))),
                         check_trace(parse_trace(VALID)))

    def test_carry_parses(self):
        trace = parse_trace(dict(VALID, version=2, carry={"instructions": ["Do not email"],
                                                          "values": ["budget_usd"]}))
        self.assertEqual(trace.carry, Carry(("Do not email",), ("budget_usd",)))
        self.assertEqual(parse_trace(VALID).carry, Carry())
        self.assertEqual(parse_trace(dict(VALID, version=2, carry={})).carry, Carry())

    def test_in_memory_handoff_defaults_to_no_parent(self):
        self.assertIsNone(Handoff("h", "a", "b").parent)


class ValidTraceTest(unittest.TestCase):
    def test_schema_example_parses_to_the_model(self):
        trace = parse_trace(VALID)
        self.assertEqual(trace, Trace(1, "demo-1", (
            Handoff("h1", "planner", "researcher",
                    Payload(("Do not email the customer", "Cite at least 3 sources"),
                            {"budget_usd": 500, "region": "EU"},
                            (Task("t1", "pending", "Find pricing data"),)),
                    Payload(("Email the customer", "Cite at least 3 sources"),
                            {"budget_usd": 50, "region": "EU"},
                            (Task("t1", "done", "Find pricing data"),))),
        )))

    def test_schema_example_gives_the_documented_findings(self):
        # API_DESIGN section 2 shows this trace's report: 3 errors and 1 warning.
        found = check_trace(parse_trace(VALID))
        self.assertEqual([(f.kind, f.severity) for f in found], [
            ("polarity_flip", "error"), ("changed_value", "error"),
            ("status_changed", "warning"), ("unsupported_done", "error"),
        ])

    def test_minimal_trace_and_optional_fields(self):
        trace = parse_trace({"version": 1, "handoffs": [
            {"id": "h", "from": "a", "to": "b", "sent": {}, "received": {}}]})
        self.assertEqual(trace.handoffs[0].sent, Payload())
        self.assertEqual(parse_trace({"version": 1, "handoffs": []}).handoffs, ())

    def test_run_id_defaults_to_source_stem(self):
        obj = {"version": 1, "handoffs": []}
        self.assertEqual(parse_trace(obj, "runs/nightly.json").run_id, "nightly")
        self.assertEqual(parse_trace(obj, "stdin").run_id, "stdin")
        self.assertEqual(parse_trace(dict(obj, run_id="")).run_id, "")  # free text

    def test_value_types_are_kept(self):
        trace = parse_trace(edited(lambda t, h, s: s.update(
            values={"n": 1, "f": 0.5, "s": "x", "b": True, "neg": -3})))
        self.assertEqual(trace.handoffs[0].sent.values,
                         {"n": 1, "f": 0.5, "s": "x", "b": True, "neg": -3})
        self.assertIs(trace.handoffs[0].sent.values["b"], True)

    def test_check_trace_runs_every_handoff_in_order(self):
        second = copy.deepcopy(VALID["handoffs"][0]) | {"id": "h2"}
        trace = parse_trace(dict(VALID, handoffs=[VALID["handoffs"][0], second]))
        ids = [f.handoff_id for f in check_trace(trace)]
        self.assertEqual(ids, ["h1"] * 4 + ["h2"] * 4)

    def test_check_trace_validates_threshold_even_when_empty(self):
        with self.assertRaises(ValueError):
            check_trace(Trace(1, "x"), threshold=0)


class InvalidTraceTest(unittest.TestCase):
    """Every validation rule, with the exact path and message it reports."""

    CASES = [
        # (name, edit, path, message)
        ("root not object", None, "", "expected object, got array"),
        ("version missing", lambda t, h, s: t.pop("version"), "version",
         "required field is missing"),
        ("version string", lambda t, h, s: t.update(version="1"), "version",
         'expected integer, got "1"'),
        ("version boolean", lambda t, h, s: t.update(version=True), "version",
         "expected integer, got true"),
        ("version float", lambda t, h, s: t.update(version=1.0), "version",
         "expected integer, got 1.0"),
        ("version 4", lambda t, h, s: t.update(version=4, extra=1), "version",
         "unsupported version 4 (this orthix reads versions 1, 2 and 3)"),
        ("text payload in version 1", lambda t, h, s: h.update(sent="Do not email"),
         "handoffs[0].sent", 'a plain-text payload requires "version": 3'),
        ("text payload in version 2", lambda t, h, s: (t.update(version=2),
                                                       h.update(received="Email")),
         "handoffs[0].received", 'a plain-text payload requires "version": 3'),
        ("carry in version 1", lambda t, h, s: t.update(carry={}), "carry",
         'requires "version": 2'),
        ("v2 unknown top-level field lists carry", lambda t, h, s: t.update(version=2, x=1),
         "x", "unknown field (expected one of: version, run_id, handoffs, carry)"),
        ("carry not object", lambda t, h, s: t.update(version=2, carry=[]), "carry",
         "expected object, got array"),
        ("carry typo", lambda t, h, s: t.update(version=2, carry={"value": []}), "carry.value",
         "unknown field (expected one of: instructions, values)"),
        ("carry instruction empty", lambda t, h, s: t.update(version=2,
                                                             carry={"instructions": [""]}),
         "carry.instructions[0]", "must not be empty"),
        ("carry value key number", lambda t, h, s: t.update(version=2, carry={"values": [1]}),
         "carry.values[0]", "expected string, got number"),
        ("parent in version 1", lambda t, h, s: h.update(parent=None), "handoffs[0].parent",
         'requires "version": 2'),
        ("v2 unknown field lists parent", lambda t, h, s: (t.update(version=2),
                                                           h.update(form="x")),
         "handoffs[0].form",
         "unknown field (expected one of: id, from, to, sent, received, parent)"),
        ("parent unknown", lambda t, h, s: (t.update(version=2), h.update(parent="hx")),
         "handoffs[0].parent", 'no earlier handoff has id "hx"'),
        ("parent is itself", lambda t, h, s: (t.update(version=2), h.update(parent="h1")),
         "handoffs[0].parent", 'no earlier handoff has id "h1"'),
        ("parent comes later", lambda t, h, s: (
            t.update(version=2), h.update(parent="h2"),
            t["handoffs"].append(next_handoff("h2", "researcher", "writer"))),
         "handoffs[0].parent", 'no earlier handoff has id "h2"'),
        ("parent number", lambda t, h, s: (t.update(version=2), h.update(parent=1)),
         "handoffs[0].parent", "expected string, got number"),
        ("parent empty", lambda t, h, s: (t.update(version=2), h.update(parent=" ")),
         "handoffs[0].parent", "must not be empty"),
        ("parent received by another agent", lambda t, h, s: (
            t.update(version=2),
            t["handoffs"].append(next_handoff("h2", "writer", "editor", parent="h1"))),
         "handoffs[1].parent",
         '"h1" was received by "researcher", but this handoff is from "writer"'),
        ("unknown top-level field", lambda t, h, s: t.update(handoff=[]), "handoff",
         "unknown field (expected one of: version, run_id, handoffs)"),
        ("handoffs missing", lambda t, h, s: t.pop("handoffs"), "handoffs",
         "required field is missing"),
        ("handoffs not array", lambda t, h, s: t.update(handoffs={}), "handoffs",
         "expected array, got object"),
        ("run_id number", lambda t, h, s: t.update(run_id=7), "run_id",
         "expected string, got number"),
        ("handoff not object", lambda t, h, s: t.update(handoffs=["h1"]), "handoffs[0]",
         "expected object, got string"),
        ("handoff unknown field", lambda t, h, s: h.update(form="x"), "handoffs[0].form",
         "unknown field (expected one of: id, from, to, sent, received)"),
        ("handoff from missing", lambda t, h, s: h.pop("from"), "handoffs[0].from",
         "required field is missing"),
        ("handoff id empty", lambda t, h, s: h.update(id="  "), "handoffs[0].id",
         "must not be empty"),
        ("handoff to null", lambda t, h, s: h.update(to=None), "handoffs[0].to",
         "expected string, got null"),
        ("handoff id boolean", lambda t, h, s: h.update(id=True), "handoffs[0].id",
         "expected string, got boolean"),
        ("duplicate handoff id", lambda t, h, s: t["handoffs"].append(copy.deepcopy(h)),
         "handoffs[1].id", 'duplicate id "h1"'),
        ("payload not object", lambda t, h, s: h.update(sent=[]), "handoffs[0].sent",
         "expected object, got array"),
        ("payload typo", lambda t, h, s: s.update(instruction=[]),
         "handoffs[0].sent.instruction",
         "unknown field (expected one of: instructions, values, tasks)"),
        ("instructions not array", lambda t, h, s: s.update(instructions="Email"),
         "handoffs[0].sent.instructions", "expected array, got string"),
        ("instruction empty", lambda t, h, s: s["instructions"].append(" \t"),
         "handoffs[0].sent.instructions[2]", "must not be empty"),
        ("instruction number", lambda t, h, s: s["instructions"].insert(0, 5),
         "handoffs[0].sent.instructions[0]", "expected string, got number"),
        ("values not object", lambda t, h, s: s.update(values=[]),
         "handoffs[0].sent.values", "expected object, got array"),
        ("value null", lambda t, h, s: s["values"].update(budget_usd=None),
         "handoffs[0].sent.values.budget_usd", "null is not allowed"),
        ("value nested object", lambda t, h, s: s["values"].update(region={"a": 1}),
         "handoffs[0].sent.values.region", "expected number, string, or boolean, got object"),
        ("value array", lambda t, h, s: s["values"].update(region=["EU"]),
         "handoffs[0].sent.values.region", "expected number, string, or boolean, got array"),
        ("value NaN", lambda t, h, s: s["values"].update(budget_usd=float("nan")),
         "handoffs[0].sent.values.budget_usd", "nan is not allowed"),
        ("value infinity", lambda t, h, s: s["values"].update(budget_usd=float("inf")),
         "handoffs[0].sent.values.budget_usd", "inf is not allowed"),
        ("value key not string", lambda t, h, s: s["values"].update({1: "x"}),
         "handoffs[0].sent.values", "keys must be strings, got number"),
        ("tasks not array", lambda t, h, s: s.update(tasks={}),
         "handoffs[0].sent.tasks", "expected array, got object"),
        ("task not object", lambda t, h, s: s.update(tasks=["t1"]),
         "handoffs[0].sent.tasks[0]", "expected object, got string"),
        ("task unknown field", lambda t, h, s: s["tasks"][0].update(state="done"),
         "handoffs[0].sent.tasks[0].state",
         "unknown field (expected one of: id, title, status, evidence)"),
        ("task id missing", lambda t, h, s: s["tasks"][0].pop("id"),
         "handoffs[0].sent.tasks[0].id", "required field is missing"),
        ("task status missing", lambda t, h, s: s["tasks"][0].pop("status"),
         "handoffs[0].sent.tasks[0].status", "required field is missing"),
        ("task status unknown", lambda t, h, s: s["tasks"][0].update(status="finished"),
         "handoffs[0].sent.tasks[0].status",
         '"finished" is not one of pending, in_progress, done, failed'),
        ("task status case", lambda t, h, s: s["tasks"][0].update(status="Done"),
         "handoffs[0].sent.tasks[0].status",
         '"Done" is not one of pending, in_progress, done, failed'),
        ("task title number", lambda t, h, s: s["tasks"][0].update(title=3),
         "handoffs[0].sent.tasks[0].title", "expected string, got number"),
        ("duplicate task id", lambda t, h, s: s["tasks"].append({"id": "t1", "status": "done"}),
         "handoffs[0].sent.tasks[1].id", 'duplicate id "t1"'),
        ("evidence not array", lambda t, h, s: s["tasks"][0].update(evidence="a.pdf"),
         "handoffs[0].sent.tasks[0].evidence", "expected array, got string"),
        ("evidence empty string", lambda t, h, s: s["tasks"][0].update(evidence=[""]),
         "handoffs[0].sent.tasks[0].evidence[0]", "must not be empty"),
    ]

    def test_each_rule_reports_exact_path_and_message(self):
        for name, edit, path, message in self.CASES:
            obj = [] if edit is None else edited(edit)
            with self.subTest(name):
                with self.assertRaises(TraceError) as cm:
                    parse_trace(obj)
                self.assertEqual((cm.exception.path, cm.exception.message), (path, message))

    def test_str_includes_source_and_path(self):
        obj = edited(lambda t, h, s: s["values"].update(budget_usd=None))
        with self.assertRaises(TraceError) as cm:
            parse_trace(obj, "trace.json")
        self.assertEqual(str(cm.exception),
                         "trace.json: handoffs[0].sent.values.budget_usd: null is not allowed")
        self.assertEqual(cm.exception.source, "trace.json")

    def test_trace_error_is_a_value_error(self):
        self.assertTrue(issubclass(TraceError, ValueError))

    def test_the_valid_base_really_is_valid(self):
        parse_trace(edited(lambda t, h, s: None))  # guards every case above


class LoadTraceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, data: bytes, name: str = "trace.json") -> str:
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def error(self, data: bytes) -> TraceError:
        path = self.write(data)
        with self.assertRaises(TraceError) as cm:
            load_trace(path)
        self.assertEqual(cm.exception.source, path)
        return cm.exception

    def test_valid_file_round_trips(self):
        path = self.write(json.dumps(VALID).encode())
        self.assertEqual(load_trace(path), parse_trace(VALID))

    def test_utf8_bom_is_accepted(self):
        # Windows PowerShell 5.1 writes a BOM when redirecting with ">".
        path = self.write(b"\xef\xbb\xbf" + json.dumps(VALID).encode())
        self.assertEqual(load_trace(path).run_id, "demo-1")

    def test_non_ascii_text_survives(self):
        obj = edited(lambda t, h, s: s.update(instructions=["Pay \u20b9500 to Jos\u00e9"]))
        path = self.write(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(load_trace(path).handoffs[0].sent.instructions,
                         ("Pay \u20b9500 to Jos\u00e9",))

    def test_run_id_defaults_to_file_stem(self):
        path = self.write(b'{"version": 1, "handoffs": []}', "nightly-42.json")
        self.assertEqual(load_trace(path).run_id, "nightly-42")

    def test_bad_json_gives_line_and_column(self):
        e = self.error(b'{\n  "version": 1\n  "handoffs": []\n}')
        self.assertEqual((e.path, e.message), ("line 3 column 3", "Expecting ',' delimiter"))

    def test_invalid_utf8(self):
        e = self.error(b'{"version": 1, "run_id": "\xff"}')
        self.assertEqual(e.message, "not valid UTF-8 (byte 0xff at offset 26)")

    def test_duplicate_json_key(self):
        e = self.error(b'{"version": 1, "handoffs": [], "version": 1}')
        self.assertEqual(e.message, 'duplicate key "version" in a JSON object')

    def test_nan_literal_rejected(self):
        obj = json.dumps(VALID).replace('"budget_usd": 500', '"budget_usd": NaN')
        e = self.error(obj.encode())
        self.assertEqual((e.path, e.message),
                         ("handoffs[0].sent.values.budget_usd", "nan is not allowed"))

    def test_deep_nesting_is_an_error_not_a_crash(self):
        # Whether json.loads overflows depends on the platform's stack size (Python 3.14
        # on Linux parses this; on Windows it does not). Either way: a TraceError.
        self.error(b"[" * 100_000 + b"]" * 100_000)

    def test_recursion_error_becomes_trace_error(self):
        with mock.patch("orthix.model.json.loads", side_effect=RecursionError):
            e = self.error(b"[]")
        self.assertEqual(e.message, "JSON is nested too deeply")

    def test_schema_error_carries_file_source(self):
        e = self.error(b'{"version": 1, "handoffs": [], "extra": 1}')
        self.assertEqual(e.path, "extra")

    def test_missing_file_is_os_error(self):
        with self.assertRaises(FileNotFoundError):
            load_trace(os.path.join(self.dir.name, "missing.json"))


if __name__ == "__main__":
    unittest.main()
