import os
import subprocess
import sys
import unittest

RUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "bench", "run.py")


class BenchmarkTest(unittest.TestCase):
    def test_benchmark_md_is_up_to_date(self):
        # Seeded, so any change to orthix's behavior or the corpus shows up here: rerun
        # `python bench/run.py` and review the new numbers.
        result = subprocess.run([sys.executable, RUN, "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         "BENCHMARK.md is out of date: run python bench/run.py")


if __name__ == "__main__":
    unittest.main()
