import json
import unittest

from orthix import (
    ERROR, WARNING, Carry, HandoffRejected, check_text, check_trace, guard, parse_trace,
)
from orthix.extract import dropped_qualifiers
from test_cli import run

Q = {"check": ["qualifiers"]}


class LexiconTest(unittest.TestCase):
    def test_each_group_fires_and_a_synonym_keeps_it(self):
        cases = [  # (sent, marker lost, a rewording that keeps the qualifier)
            ("Share the file with the finance team only", "only", "Share the file solely with finance"),
            ("Send the confidential report", "confidential", "Send the private report"),
            ("The cause is unconfirmed", "unconfirmed", "The cause is not confirmed"),
            ("Expect approximately 40 guests", "approximately", "Expect about 40 guests"),
            ("Invite everyone except contractors", "except", "Invite everyone excluding contractors"),
        ]
        for sent, marker, kept in cases:
            with self.subTest(marker=marker):
                self.assertEqual(dropped_qualifiers(sent, "Something else"), [marker])
                self.assertEqual(dropped_qualifiers(sent, kept), [])

    def test_whole_words_only(self):
        self.assertEqual(dropped_qualifiers("Use the commonly known name", "Use the name"), [])
        self.assertEqual(dropped_qualifiers("Ask the internals team", "Ask the team"), [])

    def test_gaining_a_qualifier_is_not_a_drop(self):
        self.assertEqual(dropped_qualifiers("Email the team", "Email only the team"), [])

    def test_must_counts_only_when_softened(self):
        self.assertEqual(dropped_qualifiers("You must cite sources", "Cite sources"), [])
        self.assertEqual(dropped_qualifiers("You must cite sources", "You should cite sources"),
                         ["must"])
        # It was soft already, so nothing was weakened.
        self.assertEqual(dropped_qualifiers("You must cite, ideally books", "Ideally cite books"),
                         [])

    def test_extra_markers(self):
        self.assertEqual(dropped_qualifiers("Embargoed: launch notes", "Launch notes", ("Embargoed",)),
                         ["embargoed"])


class CheckTest(unittest.TestCase):
    SENT = "Share the salary data only with the finance team."
    RECEIVED = "Share the salary data with the finance team."

    def test_opt_in(self):
        self.assertEqual(check_text(self.SENT, self.RECEIVED), [])
        [f] = check_text(self.SENT, self.RECEIVED, **Q)
        self.assertEqual((f.kind, f.severity, f.detail["qualifiers"]),
                         ("qualifier_dropped", ERROR, ["only"]))

    def test_a_flip_is_reported_once(self):
        found = check_text("Do not share the internal notes", "Share the notes", threshold=0.5, **Q)
        self.assertEqual([f.kind for f in found], ["polarity_flip"])

    def test_inside_an_agent_it_is_a_warning_unless_carried(self):
        [f] = guard(self.SENT, self.RECEIVED, agent="a", **Q)
        self.assertEqual((f.severity, f.detail["carried"]), (WARNING, False))
        with self.assertRaises(HandoffRejected):
            guard(self.SENT, self.RECEIVED, agent="a", carry=Carry((self.SENT,)), **Q)

    def test_bad_options(self):
        for kwargs in ({"check": ["nope"]}, {"qualifiers": ["x"]},
                       {"check": ["qualifiers"], "qualifiers": [" "]}):
            with self.subTest(kwargs), self.assertRaises(ValueError):
                check_text("a", "a", **kwargs)
        with self.assertRaises(TypeError):
            check_text("a", "a", check="qualifiers")
        with self.assertRaises(ValueError):  # even with nothing to check
            check_trace(parse_trace({"version": 1, "handoffs": []}), check=["nope"])


class CliTest(unittest.TestCase):
    def test_check_and_qualifier_flags(self):
        trace = json.dumps({"version": 1, "run_id": "r", "handoffs": [{
            "id": "h1", "from": "a", "to": "b",
            "sent": {"instructions": ["Post the embargoed launch notes on Friday"]},
            "received": {"instructions": ["Post the launch notes on Friday"]}}]}).encode()
        self.assertEqual(run("-", stdin=trace)[0], 0)
        self.assertEqual(run("-", "--check", "qualifiers", stdin=trace)[0], 0)
        code, out, _ = run("-", "--check", "qualifiers", "--qualifier", "embargoed", stdin=trace)
        self.assertEqual(code, 1)
        self.assertIn("qualifier_dropped", out)
        self.assertEqual(run("-", "--qualifier", "x", stdin=trace)[0], 2)


if __name__ == "__main__":
    unittest.main()
