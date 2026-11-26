import contextlib
import io
import subprocess
import sys
import unittest

from orthix import __version__
from orthix.cli import main


class VersionTest(unittest.TestCase):
    def test_version_flag_prints_version_and_exits_0(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            main(["--version"])
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(out.getvalue(), f"orthix {__version__}\n")

    def test_python_dash_m_runs_installed_package(self):
        result = subprocess.run(
            [sys.executable, "-m", "orthix", "--version"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"orthix {__version__}")


if __name__ == "__main__":
    unittest.main()
