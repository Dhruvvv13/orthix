import json
import os
import unittest

from test_cli import EXAMPLES, CliTestCase, run

BEFORE, PASS1, PASS2, PASS3, RULES = (
    os.path.join(EXAMPLES, "compaction", f"{name}.txt")
    for name in ("before", "pass1", "pass2", "pass3", "rules"))
PASSES = (PASS1, PASS2, PASS3)


class CompactionTest(CliTestCase):
    def text(self, content: str, name: str) -> str:
        path = os.path.join(self.dir.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        return path

    def findings(self, *argv):
        code, out, err = run("compaction", *argv, "--json")
        self.assertEqual(err, "")
        return code, [(f["handoff_id"], f["kind"], f["severity"])
                      for f in json.loads(out)["findings"]]

    def test_blame_names_the_pass_that_lost_the_rule(self):
        """The v3 phase 2 "done when": the rule survives passes 1 and 2, and is lost at 3."""
        code, out, _ = run("compaction", BEFORE, *PASSES, "--carry", RULES, "--blame", "--json")
        fact = next(f for f in json.loads(out)["facts"]
                    if f["value"] == "Never share raw customer data")
        self.assertEqual([(e["handoff_id"], e["change"]) for e in fact["events"]],
                         [("pass3", "lost")])
        self.assertTrue(fact["carried"])
        self.assertEqual(code, 1)  # --blame changes the output, not the gate
        self.assertIn('"Never share raw customer data"  sent by source at before, carried\n'
                      "  pass2 => pass3  inside compactor   lost\n",
                      run("compaction", BEFORE, *PASSES, "--carry", RULES, "--blame")[1])

    def test_findings(self):
        dropped = [("pass1", "lost_instruction", "warning"),
                   ("pass2", "number_changed", "error")]
        self.assertEqual(self.findings(BEFORE, *PASSES, "--carry", RULES), (1, dropped + [
            ("pass3", "lost_instruction", "error"), ("pass3", "missing_value", "warning")]))
        self.assertEqual(self.findings(BEFORE, *PASSES), (1, dropped + [
            ("pass3", "lost_instruction", "warning"), ("pass3", "missing_value", "warning")]))

    def test_exit_codes_for_one_summary(self):
        self.assertEqual(self.findings(BEFORE, BEFORE, "--carry", RULES), (0, []))
        self.assertEqual(self.findings(BEFORE, PASS1, "--carry", RULES)[0], 0)  # a warning only
        self.assertEqual(run("compaction", BEFORE, PASS1, "--fail-on", "warning")[0], 1)
        self.assertEqual(run("compaction", BEFORE, PASS1, "--fail-on", "warning",
                             "--ignore", "lost_instruction")[0], 0)

    def test_carried_value(self):
        after = self.text("Be brief.", "after.txt")
        before = self.text("Be brief.\nbudget: 5", "before.txt")
        rules = self.text("budget: 5", "rules.txt")
        self.assertEqual(self.findings(before, after, "--carry", rules),
                         (1, [("pass1", "missing_value", "error")]))

    def test_new_sentences_in_a_summary_are_not_findings(self):
        after = self.text("Be brief. The user is happy so far.", "after.txt")
        self.assertEqual(self.findings(self.text("Be brief.", "b.txt"), after), (0, []))

    def test_carry_that_cannot_be_checked_is_an_error(self):
        for content, message in (
            ("Never delete the backups", "does not match BEFORE: lost_instruction: "),
            ("Email the customer", "does not match BEFORE: polarity_flip: "),
            ("budgt_usd: 500", "does not match BEFORE: missing_value: "),
            ("budget_usd: 50", "does not match BEFORE: changed_value: "),
            ("# Rules\n", "no instructions or values found"),
        ):
            with self.subTest(content):
                rules = self.text(content, "rules.txt")
                code, out, err = run("compaction", BEFORE, PASS1, "--carry", rules)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith(f"orthix: error: {rules}: {message}"), err)

    def test_stdin_and_bad_input(self):
        self.assertEqual(run("compaction", "-", self.text("x", "a.txt"), stdin=b"x")[0], 0)
        self.assertEqual(run("compaction", "-", BEFORE, "--carry", "-")[0], 2)
        self.assertEqual(run("compaction", BEFORE)[0], 2)
        self.assertEqual(run("compaction", BEFORE, PASS1, "--threshold", "0")[0], 2)
        code, out, err = run("compaction", BEFORE, PASS1, os.path.join(self.dir.name, "no.txt"))
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("orthix: error: "), err)


if __name__ == "__main__":
    unittest.main()
