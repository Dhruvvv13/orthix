import json
import unittest

from orthix import ERROR, check_text, lineage, parse_trace
from orthix.extract import changed_terms
from test_cli import run

T = {"check": ["terms"]}


class ChangedTermsTest(unittest.TestCase):
    def test_swaps(self):
        for a, b, expected in (
                ("Notify the sales team", "Notify the legal team", (["sales"], ["legal"])),
                ("Use the EU pricing sheet", "Use the US pricing sheet", (["eu"], ["us"])),
                ("Cite two sources", "Cite three sources", (["two"], ["three"])),
                ("Print the file, then close the file", "Print the file, then close the door",
                 (["file"], ["door"]))):
            with self.subTest(a):
                self.assertEqual(changed_terms(a, b), expected)

    def test_not_swaps(self):
        for a, b in (("Do not book flights over $800", "Don't book any flight over $800"),
                     ("Keep it under 800 words", "Keep it under 800 words, please"),  # only added
                     ("Book a table for 4 people", "Book a table for 4"),  # only left out
                     ("Summarise the file", "Summarize the files"),
                     ("Translate it into French", "Translate this to French"),
                     ("Tell us", "Tell them"),
                     ("Before deleting a file, ask", "Ask before deleting a file")):
            with self.subTest(a):
                self.assertIsNone(changed_terms(a, b))


class CheckTest(unittest.TestCase):
    def test_the_silent_swap_is_reported_when_asked_for(self):
        pair = ("Notify the sales team", "Notify the legal team")
        self.assertEqual(check_text(*pair), [])
        [f] = check_text(*pair, **T)
        self.assertEqual((f.kind, f.severity, f.message), (
            "changed_terms", ERROR,
            '"Notify the sales team" -> "Notify the legal team" (sales -> legal)'))

    def test_swapping_the_order_of_look_alikes_is_not_a_change(self):
        a, b = "Retry uploads 3 times", "Retry uploads 5 times"
        for options in ({}, T):
            self.assertEqual(check_text(f"{a}\n{b}", f"{b}\n{a}", **options), [])

    def test_blame_agrees_about_look_alikes(self):
        a, b = "Retry uploads 3 times", "Retry uploads 5 times"
        trace = parse_trace({"version": 1, "run_id": "r", "handoffs": [
            {"id": "h1", "from": "a", "to": "b", "sent": {"instructions": [a, b]},
             "received": {"instructions": [b, a]}}]})
        for options in ({}, T):
            self.assertEqual([f.events for f in lineage(trace, **options)], [[], []])

    def test_blame_names_the_step(self):
        p = [{"instructions": [f"Notify the {t} team"]} for t in ("sales", "legal")]
        obj = {"version": 1, "run_id": "r", "handoffs": [
            {"id": "h1", "from": "a", "to": "b", "sent": p[0], "received": p[0]},
            {"id": "h2", "from": "b", "to": "c", "sent": p[1], "received": p[1]}]}
        [fact] = lineage(parse_trace(obj), **T)
        self.assertEqual((fact.first.handoff_id, fact.first.where, fact.first.change),
                         ("h2", "agent", "swapped"))
        self.assertEqual(lineage(parse_trace(obj))[0].events, [])
        out = run("blame", "--check", "terms", "-", stdin=json.dumps(obj).encode())[1]
        self.assertIn('h1 => h2  inside b  words swapped: "Notify the legal team"', out)


if __name__ == "__main__":
    unittest.main()
