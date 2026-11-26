"""Command-line interface: the only module that touches argv, stdout, and exit codes."""

import argparse

from orthix import __version__


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the exit code. `argv=None` means "use sys.argv"."""
    parser = argparse.ArgumentParser(
        prog="orthix",
        description="Check a recorded multi-agent trace for handoff errors.",
    )
    parser.add_argument("--version", action="version", version=f"orthix {__version__}")
    parser.parse_args(argv)
    return 0
