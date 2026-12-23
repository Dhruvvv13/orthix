"""The trace model: frozen dataclasses, plus parsing and validation of trace JSON.

This is the trust boundary: nothing reaches the rules until it has passed
`parse_trace`. This module imports nothing from orthix, and `load_trace` is
the only function in orthix that reads a file (`Recorder.save` is the only one
that writes one).
"""

import json
import math
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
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
    source: str | None = None  # who wrote it: one of SOURCES (trace version 3)


@dataclass(frozen=True)
class Handoff:
    id: str
    from_agent: str  # "from" in JSON; renamed because it is a Python keyword
    to_agent: str  # "to" in JSON
    sent: Payload = field(default_factory=Payload)
    received: Payload = field(default_factory=Payload)
    # The handoff whose `received` the sender acted on: explicit in a version 2 trace,
    # else inferred by parse_trace. None means this handoff starts a chain.
    parent: str | None = None


@dataclass(frozen=True)
class Carry:
    """Facts that must survive every agent in the run (trace version 2)."""
    instructions: tuple[str, ...] = ()
    values: tuple[str, ...] = ()  # value keys


@dataclass(frozen=True)
class Trace:
    version: int
    run_id: str
    handoffs: tuple[Handoff, ...] = ()
    carry: Carry = field(default_factory=Carry)


@dataclass(frozen=True)
class Finding:
    handoff_id: str
    kind: str
    severity: str  # ERROR | WARNING | INFO
    message: str
    detail: dict[str, Any] = field(default_factory=dict)
    # "wire": sent vs received in this handoff. "agent": what the sender received at
    # this handoff's parent vs what it sent here (detail["parent_id"] names the parent).
    where: str = "wire"

    def to_dict(self) -> dict[str, Any]:
        """The report entry, minus "from"/"to", which the CLI adds from the handoff."""
        return {
            "handoff_id": self.handoff_id,
            "where": self.where,
            "kind": self.kind,
            "severity": self.severity,
            "message": self.message,
            "detail": dict(self.detail),
        }


# --- Parsing and validation (DATABASE_SCHEMA section 1) ---------------------

TRACE_VERSIONS = (1, 2, 3)  # 2 adds "parent" (handoff) and "carry" (trace);
# 3 also allows a payload to be plain text (see orthix.text) and to name its "source"
SOURCES = ("user", "agent", "tool", "web")  # most to least trusted
STATUSES = ("pending", "in_progress", "done", "failed")


class TraceError(ValueError):
    """An invalid trace. `str(e)` is "source: path: message", skipping empty parts."""

    def __init__(self, message: str, path: str = "", source: str = "<memory>") -> None:
        super().__init__(message)
        self.message, self.path, self.source = message, path, source

    def __str__(self) -> str:
        return ": ".join(part for part in (self.source, self.path, self.message) if part)


def load_trace(path: str | os.PathLike) -> Trace:
    """Read and validate a trace file. Raises TraceError, or OSError for file problems."""
    source = os.fspath(path)
    with open(path, "rb") as fh:
        data = fh.read()
    return _parse_bytes(data, source)


def parse_trace(obj: Any, source: str = "<memory>") -> Trace:
    """Validate an already-parsed trace. `run_id` defaults to the stem of `source`."""
    try:
        return _trace(obj, Path(source).stem)
    except TraceError as e:
        e.source = source
        raise


def _parse_bytes(data: bytes, source: str) -> Trace:
    """Decode (UTF-8, with or without a BOM), parse JSON, and validate."""
    try:
        text = data.decode("utf-8-sig")  # PowerShell 5.1 writes a BOM when redirecting
    except UnicodeDecodeError as e:
        raise TraceError(f"not valid UTF-8 (byte 0x{data[e.start]:02x} at offset {e.start})",
                         source=source) from None
    try:
        obj = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except json.JSONDecodeError as e:
        raise TraceError(e.msg, f"line {e.lineno} column {e.colno}", source) from None
    except RecursionError:
        raise TraceError("JSON is nested too deeply", source=source) from None
    except TraceError as e:
        e.source = source
        raise
    return parse_trace(obj, source)


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # json.loads keeps the last of two equal keys, so {"a": 500, "a": 50} would hide a change.
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise TraceError(f"duplicate key {json.dumps(key)} in a JSON object")
        obj[key] = value
    return obj


def _type(value: Any) -> str:
    """The JSON name of a value's type, so messages speak the trace author's language."""
    if value is None:
        return "null"
    if isinstance(value, bool):  # before int: bool is a subclass of int
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _expect(value: Any, kind: str, path: str) -> Any:
    if _type(value) != kind:
        raise TraceError(f"expected {kind}, got {_type(value)}", path)
    return value


def _fields(obj: Any, path: str, fields: tuple[str, ...], required: tuple[str, ...]) -> None:
    """`obj` is an object with only known fields and every required one present."""
    _expect(obj, "object", path)
    for key in obj:
        if key not in fields:
            raise TraceError(f"unknown field (expected one of: {', '.join(fields)})",
                             _join(path, key))
    for key in required:
        if key not in obj:
            raise TraceError("required field is missing", _join(path, key))


def _string(value: Any, path: str, *, nonempty: bool = True) -> str:
    _expect(value, "string", path)
    if nonempty and not value.strip():
        raise TraceError("must not be empty", path)
    return value


def _strings(obj: dict, key: str, path: str) -> tuple[str, ...]:
    path = _join(path, key)
    items = _expect(obj.get(key, []), "array", path)
    return tuple(_string(item, f"{path}[{i}]") for i, item in enumerate(items))


def _trace(obj: Any, default_run_id: str) -> Trace:
    _expect(obj, "object", "")
    # Version first: a newer trace may legitimately carry fields this version does not know.
    if "version" not in obj:
        raise TraceError("required field is missing", "version")
    version = obj["version"]
    if type(version) is not int:
        raise TraceError(f"expected integer, got {json.dumps(version)}", "version")
    if version not in TRACE_VERSIONS:
        raise TraceError(f"unsupported version {version} "
                         f"(this orthix reads versions 1, 2 and 3)", "version")
    if version == 1 and "carry" in obj:
        raise TraceError('requires "version": 2', "carry")
    top = ("version", "run_id", "handoffs") + (("carry",) if version >= 2 else ())
    _fields(obj, "", top, ("version", "handoffs"))

    run_id = (_string(obj["run_id"], "run_id", nonempty=False)
              if "run_id" in obj else default_run_id)
    handoffs = _expect(obj["handoffs"], "array", "handoffs")

    parsed: list[Handoff] = []
    seen: dict[str, Handoff] = {}
    for i, item in enumerate(handoffs):
        path = f"handoffs[{i}]"
        handoff = _handoff(item, path, version, seen, parsed[-1] if parsed else None)
        if handoff.id in seen:
            raise TraceError(f"duplicate id {json.dumps(handoff.id)}", f"{path}.id")
        seen[handoff.id] = handoff
        parsed.append(handoff)
    carry = _carry(obj["carry"]) if "carry" in obj else Carry()
    return Trace(version, run_id, tuple(parsed), carry)


def _carry(obj: Any) -> Carry:
    _fields(obj, "carry", ("instructions", "values"), ())
    return Carry(_strings(obj, "instructions", "carry"), _strings(obj, "values", "carry"))


_HANDOFF_FIELDS = ("id", "from", "to", "sent", "received")


def _handoff(obj: Any, path: str, version: int,
             earlier: dict[str, Handoff], previous: Handoff | None) -> Handoff:
    if version == 1 and isinstance(obj, dict) and "parent" in obj:
        raise TraceError('requires "version": 2', _join(path, "parent"))
    fields = _HANDOFF_FIELDS + (("parent",) if version >= 2 else ())
    _fields(obj, path, fields, _HANDOFF_FIELDS)
    handoff_id = _string(obj["id"], _join(path, "id"))
    from_agent = _string(obj["from"], _join(path, "from"))
    to_agent = _string(obj["to"], _join(path, "to"))
    sent = _payload_or_text(obj["sent"], _join(path, "sent"), version)
    received = _payload_or_text(obj["received"], _join(path, "received"), version)
    if "parent" in obj:
        parent = _parent(obj["parent"], _join(path, "parent"), from_agent, earlier)
    elif previous is not None and previous.to_agent == from_agent:
        parent = previous.id  # the agent that just received is the one sending now
    else:
        parent = None
    return Handoff(handoff_id, from_agent, to_agent, sent, received, parent)


def _parent(value: Any, path: str, from_agent: str,
            earlier: dict[str, Handoff]) -> str | None:
    """An explicit parent: null (a chain starts here) or an earlier handoff's id."""
    if value is None:
        return None
    _string(value, path)
    # "Earlier" rules out cycles and self-reference without a graph search.
    if value not in earlier:
        raise TraceError(f"no earlier handoff has id {json.dumps(value)}", path)
    receiver = earlier[value].to_agent
    if receiver != from_agent:
        raise TraceError(f"{json.dumps(value)} was received by {json.dumps(receiver)}, "
                         f"but this handoff is from {json.dumps(from_agent)}", path)
    return value


def _payload_or_text(obj: Any, path: str, version: int) -> Payload:
    if isinstance(obj, str):
        if version < 3:
            raise TraceError('a plain-text payload requires "version": 3', path)
        from orthix.text import parse_text  # here, not at the top: text imports model
        return parse_text(obj)
    if version < 3 and isinstance(obj, dict):
        for key in ("source", "text"):
            if key in obj:
                raise TraceError('requires "version": 3', _join(path, key))
    return _payload(obj, path, version)


def _payload(obj: Any, path: str, version: int = 3) -> Payload:
    _expect(obj, "object", path)
    source = obj.get("source")
    if "source" in obj and source not in SOURCES:
        raise TraceError(f"{json.dumps(source, default=str)} is not one of {', '.join(SOURCES)}",
                         _join(path, "source"))
    if "text" in obj:  # plain text that also needs a source
        _fields(obj, path, ("text", "source"), ())
        from orthix.text import parse_text
        return replace(parse_text(_string(obj["text"], _join(path, "text"), nonempty=False)),
                       source=source)
    fields = ("instructions", "values", "tasks")
    _fields(obj, path, fields + (("source",) if version >= 3 else ()), ())
    return Payload(
        source=source,
        instructions=_strings(obj, "instructions", path),
        values=_values(obj.get("values", {}), _join(path, "values")),
        tasks=_tasks(obj.get("tasks", []), _join(path, "tasks")),
    )


def _values(obj: Any, path: str) -> dict[str, Value]:
    _expect(obj, "object", path)
    values: dict[str, Value] = {}
    for key, value in obj.items():
        if not isinstance(key, str):  # only possible for traces built in memory
            raise TraceError(f"keys must be strings, got {_type(key)}", path)
        key_path = f"{path}.{key}"
        if value is None:
            raise TraceError("null is not allowed", key_path)
        if _type(value) not in ("number", "string", "boolean"):
            raise TraceError(f"expected number, string, or boolean, got {_type(value)}",
                             key_path)
        if isinstance(value, float) and not math.isfinite(value):
            # NaN != NaN, so an unchanged NaN would be reported as changed_value.
            raise TraceError(f"{value} is not allowed", key_path)
        values[key] = value
    return values


def _tasks(items: Any, path: str) -> tuple[Task, ...]:
    _expect(items, "array", path)
    tasks: list[Task] = []
    seen: set[str] = set()
    for i, obj in enumerate(items):
        task_path = f"{path}[{i}]"
        _fields(obj, task_path, ("id", "title", "status", "evidence"), ("id", "status"))
        task_id = _string(obj["id"], _join(task_path, "id"))
        if task_id in seen:
            raise TraceError(f"duplicate id {json.dumps(task_id)}", _join(task_path, "id"))
        seen.add(task_id)
        status = _string(obj["status"], _join(task_path, "status"))
        if status not in STATUSES:
            raise TraceError(f"{json.dumps(status)} is not one of {', '.join(STATUSES)}",
                             _join(task_path, "status"))
        title = _string(obj.get("title", ""), _join(task_path, "title"), nonempty=False)
        # Evidence items must be non-empty: [""] would otherwise pass unsupported_done.
        evidence = _strings(obj, "evidence", task_path)
        tasks.append(Task(task_id, status, title, evidence))
    return tuple(tasks)
