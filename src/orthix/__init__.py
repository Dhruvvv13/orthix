"""orthix: check multi-agent handoffs for lost instructions, changed numbers, and unsupported claims."""

__version__ = "0.1.0"

from orthix.check import check_handoff, check_trace
from orthix.model import (
    ERROR, INFO, WARNING,
    Carry, Finding, Handoff, Payload, Task, Trace, TraceError,
    load_trace, parse_trace,
)

__all__ = [
    "ERROR", "INFO", "WARNING",
    "Carry", "Finding", "Handoff", "Payload", "Task", "Trace", "TraceError",
    "check_handoff", "check_trace", "load_trace", "parse_trace",
]
