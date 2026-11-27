import unittest

from orthix.extract import is_negated, normalize, numbers, skeleton


class NormalizeTest(unittest.TestCase):
    def test_cases(self):
        cases = [
            ("Email the customer.", "email the customer"),
            ("  Cite   at least\t3 sources!  ", "cite at least 3 sources"),
            ("Don\u2019t email", "do not email"),  # curly apostrophe
            ("\u201cQuoted\u201d text", '"quoted" text'),
            ("It isn't done", "it is not done"),
            ("Won't stop", "will not stop"),
            ("Can't stop", "can not stop"),
            ("Shan't stop", "shall not stop"),
            ("Wait...", "wait"),
            ("", ""),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(normalize(text), expected)


class NumbersTest(unittest.TestCase):
    def test_cases(self):
        cases = [
            ("$1,200", [1200.0]),
            ("1.2k", [1200.0]),
            ("1.2K", [1200.0]),
            ("1.1m", [1100000.0]),
            ("1.005k", [1005.0]),  # exact, thanks to Decimal (float gives 1004.99...)
            ("5-10", [5.0, 10.0]),  # range, not 5 and -10
            ("-3", [-3.0]),
            ("from -3 to 5", [-3.0, 5.0]),
            ("1,2", [1.0, 2.0]),  # comma joins digits only before exactly 3
            ("1,2345", [1.0, 2345.0]),
            ("10%", [10.0]),
            ("5m", [5000000.0]),  # known false reading, documented
            ("5km", [5.0]),  # suffix must not start a word
            ("v2", [2.0]),  # glued to a word: documented limitation
            ("abc123def", [123.0]),
            ("budget 500 or 50", [50.0, 500.0]),  # sorted
            ("3.50", [3.5]),
            ("no numbers here", []),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(numbers(text), expected)

    def test_equal_values_compare_equal(self):
        self.assertEqual(numbers("500"), numbers("500.0"))


class IsNegatedTest(unittest.TestCase):
    def test_cases(self):
        cases = [
            ("Do not email the customer", True),
            ("Don\u2019t email the customer", True),
            ("Never email the customer", True),
            ("Send it without a cover note", True),
            ("Avoid the EU region", True),
            ("You cannot skip review", True),
            ("No refunds", True),
            ("Email the customer", False),
            ("Do not skip, not ever", False),  # "not ... not": even count
            ("Notify the team", False),  # "not" inside a word is not a negation
            ("Note the cannon", False),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(is_negated(text), expected)


class SkeletonTest(unittest.TestCase):
    def test_negation_and_numbers_removed(self):
        self.assertEqual(skeleton("Do not spend more than $500"), "spend more than $#")
        self.assertEqual(skeleton("Spend more than $50"), "spend more than $#")

    def test_flipped_and_changed_pairs_share_a_skeleton(self):
        pairs = [
            ("Do not email the customer", "Email the customer"),
            ("Don\u2019t email the customer.", "email the customer"),
            ("Cite at least 3 sources", "Cite at least 2 sources"),
            ("Budget is 1.2k", "Budget is 500"),
        ]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                self.assertEqual(skeleton(a), skeleton(b))

    def test_percent_and_units_stay_in_skeleton(self):
        self.assertEqual(skeleton("Grow 10%"), "grow #%")
        self.assertEqual(skeleton("Run 5km"), "run #km")
        self.assertNotEqual(skeleton("Grow 10%"), skeleton("Grow 10"))

    def test_different_instructions_keep_different_skeletons(self):
        self.assertNotEqual(skeleton("Email the customer"), skeleton("Call the customer"))


if __name__ == "__main__":
    unittest.main()
