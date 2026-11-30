"""orthix: check multi-agent handoffs for lost instructions, changed numbers, and unsupported claims."""

__version__ = "0.1.0.dev0"

from orthix.check import check_handoff
from orthix.model import ERROR, INFO, WARNING, Finding, Handoff, Payload, Task, Trace

__all__ = [
    "ERROR", "INFO", "WARNING",
    "Finding", "Handoff", "Payload", "Task", "Trace",
    "check_handoff",
]
