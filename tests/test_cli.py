import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from orthix import __version__, check_trace, load_trace
from orthix.check import KINDS
from orthix.cli import main
from test_model import VALID

EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "examples")
EXAMPLE_TRACE = os.path.join(EXAMPLES, "trace.json")
EXAMPLE_EXPECTED = os.path.join(EXAMPLES, "trace.expected.txt")
EXAMPLE_BLAME = os.path.join(EXAMPLES, "trace.blame.expected.txt")

EXPECTED_TEXT = """\
orthix: run demo-1 | 1 handoff | 4 findings (3 error, 1 warning)

h1  planner -> researcher
  error    polarity_flip     "Do not email the customer" -> "Email the customer"
  error    changed_value     budget_usd: 500 -> 50
  warning  status_changed    task t1: pending -> done
  error    unsupported_done  task t1 "Find pricing data" is done with no evidence
"""

CLEAN = {"version": 1, "run_id": "clean", "handoffs": [
    {"id": "h1", "from": "a", "to": "b",
     "sent": {"instructions": ["Cite at least 3 sources"]},
     "received": {"instructions": ["Cite at least 3 sources"]}}]}

# Only an added_value (info) and an added_instruction (warning).
SOFT = {"version": 1, "run_id": "soft", "handoffs": [
    {"id": "h1", "from": "a", "to": "b", "sent": {},
     "received": {"instructions": ["Be brief"], "values": {"tone": "formal"}}}]}


def run(*argv: str, stdin: bytes = b"") -> tuple[int, str, str]:
    """Run the CLI in-process; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    fake_stdin = io.TextIOWrapper(io.BytesIO(stdin))
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
            mock.patch("sys.stdin", fake_stdin):
        try:
            code = main(list(argv))
        except SystemExit as e:  # argparse usage errors and --version
            code = e.code
    return code, out.getvalue(), err.getvalue()


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, obj, name: str) -> str:
        path = os.path.join(self.dir.name, name)
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        with open(path, "wb") as fh:
            fh.write(data)
        return path


class VersionTest(unittest.TestCase):
    def test_version_flag_prints_version_and_exits_0(self):
        self.assertEqual(run("--version"), (0, f"orthix {__version__}\n", ""))

    def test_python_dash_m_runs_installed_package(self):
        result = subprocess.run(
            [sys.executable, "-m", "orthix", "--version"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"orthix {__version__}")


class TextReportTest(CliTestCase):
    def test_api_design_example_exactly(self):
        self.assertEqual(run(self.write(VALID, "demo.json")), (1, EXPECTED_TEXT, ""))

    def test_clean_trace(self):
        self.assertEqual(run(self.write(CLEAN, "c.json")),
                         (0, "orthix: run clean | 1 handoff | no findings\n", ""))

    def test_plurals_and_empty_trace(self):
        path = self.write({"version": 1, "handoffs": []}, "empty.json")
        self.assertEqual(run(path)[1], "orthix: run empty | 0 handoffs | no findings\n")
        two = dict(CLEAN, handoffs=[CLEAN["handoffs"][0], dict(CLEAN["handoffs"][0], id="h2")])
        self.assertEqual(run(self.write(two, "two.json"))[1],
                         "orthix: run clean | 2 handoffs | no findings\n")

    def test_only_handoffs_with_findings_are_listed(self):
        bad = copy.deepcopy(VALID["handoffs"][0]) | {"id": "h2"}
        trace = dict(VALID, handoffs=[CLEAN["handoffs"][0], bad])
        code, out, _ = run(self.write(trace, "mixed.json"))
        self.assertIn("\nh2  planner -> researcher\n", out)
        self.assertNotIn("h1  a -> b", out)
        self.assertTrue(out.startswith("orthix: run demo-1 | 2 handoffs | 4 findings"))

    def test_several_traces_separated_by_blank_line(self):
        code, out, _ = run(self.write(CLEAN, "c.json"), self.write(VALID, "v.json"))
        self.assertEqual(out, "orthix: run clean | 1 handoff | no findings\n\n" + EXPECTED_TEXT)
        self.assertEqual(code, 1)

    def test_long_instruction_text_is_not_truncated(self):
        long = "Do not " + "really " * 60 + "email the customer"
        trace = copy.deepcopy(CLEAN)
        trace["handoffs"][0]["sent"]["instructions"] = [long]
        trace["handoffs"][0]["received"]["instructions"] = [long[7:]]
        self.assertIn(long, run(self.write(trace, "long.json"))[1])


class JsonReportTest(CliTestCase):
    def test_report_format(self):
        code, out, err = run(self.write(VALID, "demo.json"), "--json")
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(out.count("\n"), 1)  # one compact line
        report = json.loads(out)
        self.assertEqual(list(report), ["version", "run_id", "summary", "findings"])
        self.assertEqual(report["summary"], {"handoffs": 1, "findings": 4,
                                             "error": 3, "warning": 1, "info": 0})
        self.assertEqual(report["findings"][0], {
            "handoff_id": "h1", "from": "planner", "to": "researcher", "where": "wire",
            "kind": "polarity_flip", "severity": "error",
            "message": '"Do not email the customer" -> "Email the customer"',
            "detail": {"sent": "Do not email the customer", "received": "Email the customer"},
        })

    def test_json_lines_one_per_trace(self):
        out = run(self.write(CLEAN, "c.json"), self.write(VALID, "v.json"), "--json")[1]
        lines = out.splitlines()
        self.assertEqual([json.loads(line)["run_id"] for line in lines], ["clean", "demo-1"])

    def test_json_is_ascii(self):
        trace = copy.deepcopy(SOFT)
        trace["handoffs"][0]["received"]["values"] = {"fee": "\u20b9500"}
        out = run(self.write(trace, "u.json"), "--json")[1]
        self.assertTrue(out.isascii())
        self.assertEqual(json.loads(out)["findings"][1]["detail"]["received"], "\u20b9500")


class FlagTest(CliTestCase):
    def test_fail_on(self):
        path = self.write(SOFT, "soft.json")
        self.assertEqual(run(path)[0], 0)  # default: error
        self.assertEqual(run(path, "--fail-on", "error")[0], 0)
        self.assertEqual(run(path, "--fail-on", "warning")[0], 1)
        self.assertEqual(run(path, "--fail-on", "info")[0], 1)
        only_info = self.write(dict(SOFT, handoffs=[dict(SOFT["handoffs"][0], received={
            "values": {"tone": "formal"}})]), "info.json")
        self.assertEqual(run(only_info, "--fail-on", "warning")[0], 0)
        self.assertEqual(run(only_info, "--fail-on", "info")[0], 1)

    def test_ignore_filters_findings_counts_and_exit_code(self):
        path = self.write(VALID, "demo.json")
        code, out, _ = run(path, "--ignore", "polarity_flip", "--ignore", "changed_value",
                           "--ignore", "unsupported_done")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0],
                         "orthix: run demo-1 | 1 handoff | 1 finding (1 warning)")
        summary = json.loads(run(path, "--json", "--ignore", "status_changed")[1])["summary"]
        self.assertEqual(summary, {"handoffs": 1, "findings": 3, "error": 3, "warning": 0,
                                   "info": 0})

    def test_threshold_is_passed_to_the_matcher(self):
        trace = copy.deepcopy(CLEAN)
        trace["handoffs"][0]["received"]["instructions"] = ["Please cite at least 3 sources."]
        path = self.write(trace, "t.json")
        self.assertEqual(run(path)[0], 0)
        code, out, _ = run(path, "--threshold", "1")
        self.assertEqual(code, 1)
        self.assertIn("lost_instruction", out)

    def test_stdin(self):
        code, out, _ = run("-", stdin=json.dumps(VALID).encode())
        self.assertEqual((code, out), (1, EXPECTED_TEXT))
        code, out, _ = run("-", stdin=json.dumps({"version": 1, "handoffs": []}).encode())
        self.assertEqual(out, "orthix: run stdin | 0 handoffs | no findings\n")

    def test_stdin_with_bom(self):
        self.assertEqual(run("-", stdin=b"\xef\xbb\xbf" + json.dumps(VALID).encode())[0], 1)


class UsageErrorTest(CliTestCase):
    def assert_usage_error(self, argv, message):
        code, out, err = run(*argv)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err.splitlines()[-1], f"orthix: error: {message}")
        self.assertNotIn("Traceback", err)

    def test_no_trace(self):
        self.assert_usage_error([], "the following arguments are required: TRACE")

    def test_unknown_ignore_kind(self):
        path = self.write(VALID, "demo.json")
        code, _, err = run(path, "--ignore", "lost_instructions")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice: 'lost_instructions'", err)

    def test_threshold_out_of_range(self):
        path = self.write(VALID, "demo.json")
        for bad in ("0", "1.5", "-1", "nan"):
            with self.subTest(threshold=bad):
                self.assert_usage_error([path, "--threshold", bad],
                                        f"argument --threshold: must be in (0, 1], got {float(bad)}")
        code, _, err = run(path, "--threshold", "high")
        self.assertEqual(code, 2)

    def test_stdin_twice(self):
        self.assert_usage_error(["-", "-"], "argument TRACE: '-' (stdin) can be given at most once")

    def test_bad_fail_on(self):
        self.assertEqual(run(self.write(VALID, "demo.json"), "--fail-on", "fatal")[0], 2)


class InputErrorTest(CliTestCase):
    def assert_input_error(self, argv, message, stdin=b""):
        self.assertEqual(run(*argv, stdin=stdin), (2, "", f"orthix: error: {message}\n"))

    def test_missing_file(self):
        missing = os.path.join(self.dir.name, "missing.json")
        self.assert_input_error([missing], f"{missing}: No such file or directory")

    def test_bad_json(self):
        path = self.write(b'{\n  "version": 1\n  "handoffs": []\n}', "bad.json")
        self.assert_input_error([path], f"{path}: line 3 column 3: Expecting ',' delimiter")

    def test_invalid_trace(self):
        path = self.write(dict(VALID, handoffs=[VALID["handoffs"][0]] * 2), "dup.json")
        self.assert_input_error([path], f'{path}: handoffs[1].id: duplicate id "h1"')

    def test_invalid_stdin(self):
        self.assert_input_error(["-"], "stdin: line 1 column 1: Expecting value", stdin=b"")

    def test_bad_later_file_prints_no_partial_report(self):
        good = self.write(VALID, "good.json")
        bad = self.write(b"{", "bad.json")
        code, out, err = run(good, bad)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith(f"orthix: error: {bad}: "))


class GoldenTest(unittest.TestCase):
    """examples/trace.json is the README example; its report must not drift."""

    def test_report_matches_expected_file_exactly(self):
        # Text mode reads with universal newlines, so a CRLF checkout still compares equal.
        with open(EXAMPLE_EXPECTED, encoding="utf-8") as fh:
            expected = fh.read()
        self.assertEqual(run(EXAMPLE_TRACE), (1, expected, ""))

    def test_example_covers_every_kind_and_a_clean_handoff(self):
        trace = load_trace(EXAMPLE_TRACE)
        wire = [f for f in check_trace(trace) if f.where == "wire"]
        self.assertEqual(sorted(f.kind for f in wire), sorted(KINDS[:10]))  # the rest are opt-in
        self.assertIn("h4", {h.id for h in trace.handoffs})
        self.assertNotIn("h4", {f.handoff_id for f in wire})

    def test_example_shows_each_agent_side_case_once(self):
        agent = [(f.handoff_id, f.kind, f.severity, f.detail.get("carried"))
                 for f in check_trace(load_trace(EXAMPLE_TRACE)) if f.where == "agent"]
        self.assertEqual(agent, [
            ("h2", "lost_instruction", "error", True),     # researcher drops a carried rule
            ("h3", "lost_instruction", "warning", False),  # writer drops an ordinary one
            ("h3", "number_changed", "error", None),       # writer rewrites 800 as 1500
            ("h4", "changed_value", "error", None),        # reviewer turns 50 back into 500
            ("h4", "added_value", "info", None),           # reviewer adds approved
        ])

    def test_wire_only_reports_exactly_the_wire_findings(self):
        code, out, _ = run(EXAMPLE_TRACE, "--wire-only", "--json")
        wire = [f.to_dict() for f in check_trace(load_trace(EXAMPLE_TRACE)) if f.where == "wire"]
        got = json.loads(out)["findings"]
        for entry in got:
            del entry["from"], entry["to"]
        self.assertEqual((code, got), (1, wire))


class BlameTest(CliTestCase):
    def test_example_matches_expected_file_exactly(self):
        with open(EXAMPLE_BLAME, encoding="utf-8") as fh:
            expected = fh.read()
        self.assertEqual(run("blame", EXAMPLE_TRACE), (0, expected, ""))

    def test_clean_trace_lists_nothing(self):
        out = run("blame", self.write(CLEAN, "clean.json"))[1]
        self.assertEqual(out, "orthix blame: run clean | 1 fact | 0 changed or lost | "
                              "0 added after the start\n")

    def test_json(self):
        code, out, err = run("blame", EXAMPLE_TRACE, "--json")
        self.assertEqual((code, err, out.count("\n")), (0, "", 1))
        report = json.loads(out)
        self.assertEqual(list(report), ["version", "run_id", "facts"])
        budget = next(f for f in report["facts"] if f["key"] == "budget_usd")
        self.assertEqual(budget, {
            "kind": "value", "key": "budget_usd", "value": 500, "handoff_id": "h1",
            "where": "root", "carried": True, "events": [
                {"handoff_id": "h2", "where": "wire", "change": "changed",
                 "before": 500, "after": 50},
                {"handoff_id": "h4", "where": "agent", "change": "changed",
                 "before": 50, "after": 500}]})

    def test_threshold_is_passed_through(self):
        # At 0.3, unrelated instructions pair up, so fewer facts are lost or added.
        default = run("blame", EXAMPLE_TRACE)[1].splitlines()[0]
        low = run("blame", EXAMPLE_TRACE, "--threshold", "0.3")[1].splitlines()[0]
        self.assertNotEqual(default, low)

    def test_wire_only(self):
        out = run("blame", EXAMPLE_TRACE, "--wire-only")[1]
        self.assertNotIn("inside", out)

    def test_bad_input_and_usage(self):
        self.assertEqual(run("blame", self.write([], "bad.json"))[0], 2)
        self.assertEqual(run("blame", EXAMPLE_TRACE, "--fail-on", "error")[0], 2)
        self.assertEqual(run("blame", EXAMPLE_TRACE, "--threshold", "0")[0], 2)
        self.assertEqual(run("blame")[0], 2)

    def test_check_still_reads_a_file_named_blame_via_a_path(self):
        path = self.write(CLEAN, "blame")
        self.assertEqual(run(path)[0], 0)


class EncodingTest(CliTestCase):
    def test_redirected_output_on_a_legacy_code_page_does_not_crash(self):
        # Windows sends redirected output through the legacy code page (for example
        # cp1252), which cannot encode the rupee sign.
        trace = copy.deepcopy(SOFT)
        trace["handoffs"][0]["received"]["instructions"] = ["Pay \u20b9500 now"]
        path = self.write(trace, "rupee.json")
        result = subprocess.run([sys.executable, "-m", "orthix", path, "--fail-on", "warning"],
                                capture_output=True,
                                env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(b'"Pay \\u20b9500 now" was not in sent', result.stdout)
        self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
