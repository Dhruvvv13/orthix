"""The in-memory trace model: frozen dataclasses for traces, handoffs, and findings.

This module imports nothing from orthix. Parsing and validation of trace JSON
arrive in Phase 4; until then these types are built directly in code.
"""

from dataclasses import dataclass, field
from typing import Any

ERROR = "error"
WARNING = "warning"
INFO = "info"

Value = int | float | str | bool


@dataclass(frozen=True)
class Task:
    id: str
    status: str  # pending | in_progress | done | failed
    title: str = ""
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class Payload:
    instructions: tuple[str, ...] = ()
    values: dict[str, Value] = field(default_factory=dict)
    tasks: tuple[Task, ...] = ()


@dataclass(frozen=True)
class Handoff:
    id: str
    from_agent: str  # "from" in JSON; renamed because it is a Python keyword
    to_agent: str  # "to" in JSON
    sent: Payload = field(default_factory=Payload)
    received: Payload = field(default_factory=Payload)


@dataclass(frozen=True)
class Trace:
    version: int
    run_id: str
    handoffs: tuple[Handoff, ...] = ()


@dataclass(frozen=True)
class Finding:
    handoff_id: str
    kind: str
    severity: str  # ERROR | WARNING | INFO
    message: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """The report entry, minus "from"/"to", which the CLI adds from the handoff."""
        return {
            "handoff_id": self.handoff_id,
            "kind": self.kind,
            "severity": self.severity,
            "message": self.message,
            "detail": dict(self.detail),
        }
