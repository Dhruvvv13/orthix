import random
import unittest

from orthix import Carry, HandoffRejected, Payload, guard

RULES = ("Do not email the customer", "Cite at least 3 sources", "Cite at least 5 sources",
         "Keep the report under 800 words", "Only use the EU pricing sheet",
         "Never share raw customer data", "Write in plain English")
DAMAGE = {"Do not email the customer": "Email the customer",
          "Cite at least 3 sources": "Cite at least 2 sources",
          "Keep the report under 800 words": "Keep the report under 8000 words",
          "Only use the EU pricing sheet": "Use the EU pricing sheet"}


class RepairTest(unittest.TestCase):
    def test_restores_dropped_and_changed_carried_facts(self):
        before = {"instructions": list(RULES[:2]), "values": {"budget": 500, "region": "EU"}}
        after = {"instructions": ["Email the customer"], "values": {"budget": 50, "region": "EU"}}
        fixed, found = guard(before, after, agent="a", repair=True,
                             carry=Carry(RULES[:2], ("budget",)))
        self.assertEqual(fixed, Payload(RULES[:2], {"budget": 500, "region": "EU"}))
        self.assertEqual([f.kind for f in found],
                         ["lost_instruction", "polarity_flip", "changed_value"])

    def test_harmless_rewording_and_uncarried_drops_are_left_alone(self):
        after = Payload(("Don't email the customer!",))
        fixed, _ = guard(Payload(RULES[:2]), after, agent="a", repair=True, carry=Carry(RULES[:1]))
        self.assertEqual(fixed, after)
        fixed, _ = guard(Payload(RULES[:1], {"a": 1, "b": 2}), Payload(), agent="a", repair=True,
                         carry=Carry(RULES[:1], ("a",)))
        self.assertEqual(fixed.values, {"a": 1})

    def test_what_cannot_be_repaired_still_raises(self):
        after = Payload((RULES[0], "Cite at least 2 sources"))
        with self.assertRaises(HandoffRejected) as cm:
            guard(Payload(RULES[:2]), after, agent="a", repair=True, carry=Carry(RULES[:1]))
        self.assertEqual([f.kind for f in cm.exception.findings], ["number_changed"])

    def test_the_error_lists_only_what_is_left(self):
        after = Payload(("Email the customer", "Cite at least 2 sources"))
        with self.assertRaises(HandoffRejected) as cm:
            guard(Payload(RULES[:2]), after, agent="a", repair=True, carry=Carry(RULES[:1]))
        self.assertEqual([f.kind for f in cm.exception.findings], ["number_changed"])

    def test_look_alikes_in_another_order_are_not_damage(self):
        a, b = RULES[1:3]
        fixed, found = guard(Payload((a, b)), Payload((b, a)), agent="a", repair=True,
                             carry=Carry((a, b)))
        self.assertEqual((fixed.instructions, found), ((b, a), []))

    def test_needs_a_carry_list(self):
        with self.assertRaises(ValueError):
            guard(Payload(), Payload(), repair=True)

    def test_random_damage(self):
        """Repairing always passes again when only carried facts were damaged, and facts
        that aren't carried come out exactly as they went in."""
        rng = random.Random(4)
        for n in range(400):
            rules = rng.sample(RULES, rng.randint(1, len(RULES)))
            values = {k: rng.randint(1, 9) for k in "abc"}
            carry = Carry(tuple(rng.sample(rules, rng.randint(1, len(rules)))),
                          tuple(rng.sample("abc", rng.randint(0, 3))))
            # The two "Cite" rules share a skeleton, so carrying one carries both.
            carried = {r for r in rules if r in carry.instructions
                       or (r.startswith("Cite") and any(c.startswith("Cite")
                                                        for c in carry.instructions))}
            after, after_values = [], {}
            for r in rules:
                roll = rng.random() if r in carried else 1
                if roll > 0.6:
                    after.append(r)
                elif roll > 0.3 and r in DAMAGE:
                    after.append(DAMAGE[r])
            for k, v in values.items():
                roll = rng.random() if k in carry.values else 1
                if roll > 0.3:
                    after_values[k] = v + (roll < 0.6)
            after.append("Send it on Monday")
            rng.shuffle(after)
            agent = rng.choice(["a", None])
            args = dict(agent=agent, carry=carry, repair=True, check=["qualifiers"])
            before = Payload(tuple(rules), values)
            with self.subTest(n=n):
                fixed, _ = guard(before, Payload(tuple(after), after_values), **args)
                again, left = guard(before, fixed, **args)
                self.assertEqual(again, fixed)
                self.assertEqual({f.kind for f in left} - {"added_instruction"}, set())
                self.assertIn("Send it on Monday", fixed.instructions)
                self.assertEqual([i for i in fixed.instructions if i in after and i not in carried],
                                 [i for i in after if i not in carried
                                  and i not in DAMAGE.values()])


if __name__ == "__main__":
    unittest.main()
