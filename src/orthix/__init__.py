"""orthix: check multi-agent handoffs for lost instructions, changed numbers, and unsupported claims."""

__version__ = "0.2.0"

from orthix.check import HandoffRejected, check_handoff, check_text, check_trace, guard
from orthix.lineage import Event, Fact, lineage
from orthix.recorder import Recorder
from orthix.text import parse_text
from orthix.model import (
    ERROR, INFO, WARNING,
    Carry, Finding, Handoff, Payload, Task, Trace, TraceError,
    load_trace, parse_trace,
)

__all__ = [
    "ERROR", "INFO", "WARNING",
    "Carry", "Finding", "Handoff", "Payload", "Task", "Trace", "TraceError",
    "Event", "Fact", "HandoffRejected", "Recorder",
    "check_handoff", "check_text", "check_trace", "guard", "lineage", "load_trace", "parse_text", "parse_trace",
]
