"""Recorder: build a valid trace from inside a running multi-agent program.

    with orthix.Recorder("run.json") as rec:
        h1 = rec.handoff("planner", "researcher", sent=brief, received=brief_as_parsed)
        rec.handoff("researcher", "writer", sent=next_brief, parent=h1)

Every call is validated at once, so a mistake raises where it was made, not later at
check time. The file is written when the `with` block ends, even if it ends with an
exception: a crashed run's trace is the one most worth checking.
"""

import copy
import json
import os
import tempfile
from typing import Any

from orthix.model import Carry, Trace, load_trace, parse_trace


class Recorder:
    def __init__(self, path: str | os.PathLike | None = None, *, run_id: str = "run",
                 carry: Carry | None = None) -> None:
        """`path=None` keeps the trace in memory only (read it from `.trace`)."""
        self.path = path
        self._obj: dict[str, Any] = {"version": 1, "run_id": run_id, "handoffs": []}
        if carry is not None and (carry.instructions or carry.values):
            self._obj["version"] = 2
            self._obj["carry"] = {"instructions": list(carry.instructions),
                                  "values": list(carry.values)}
        self._trace = parse_trace(self._obj, "recorder")

    @classmethod
    def resume(cls, path: str | os.PathLike) -> "Recorder":
        """Continue the trace already saved at `path`. Raises TraceError or OSError."""
        recorder = cls(path)
        recorder._trace = load_trace(path)  # validates, duplicate keys included
        with open(path, encoding="utf-8-sig") as fh:
            recorder._obj = json.load(fh)
        return recorder

    def handoff(self, frm: str, to: str, *, sent: dict | str, received: dict | str | None = None,
                parent: str | bool | None = None, id: str | None = None) -> str:
        """Record one handoff and return its id ("h1", "h2", ... unless given).

        `sent` and `received` are payload dicts or plain-text messages.
        `received=None` means the receiver got exactly what was sent (an in-process
        handoff), so only the checks inside agents apply. `parent` names the handoff whose
        `received` the sender acted on; leave it out for a plain pipeline, where it is
        inferred; `parent=False` says this handoff starts a new chain. Raises TraceError, and records nothing, if the handoff is invalid.
        """
        hid = id if id is not None else f"h{len(self._obj['handoffs']) + 1}"
        entry: dict[str, Any] = {
            "id": hid, "from": frm, "to": to,
            # Copies: agents often mutate the dicts they pass on.
            "sent": copy.deepcopy(sent),
            "received": copy.deepcopy(sent if received is None else received),
        }
        candidate = copy.copy(self._obj)
        if parent is not None:
            entry["parent"] = None if parent is False else parent
            candidate["version"] = max(candidate["version"], 2)
        if any(isinstance(p, str) or isinstance(p, dict) and ("source" in p or "text" in p)
               for p in (entry["sent"], entry["received"])):
            candidate["version"] = 3  # plain text, or a named source
        candidate["handoffs"] = self._obj["handoffs"] + [entry]
        # ponytail: re-validates the whole trace per call, O(n^2) over a run; fine for
        # hundreds of handoffs, validate only the new entry if runs reach the thousands.
        self._trace = parse_trace(candidate, "recorder")
        self._obj = candidate
        return hid

    @property
    def trace(self) -> Trace:
        """The trace so far, validated."""
        return self._trace

    def save(self) -> None:
        """Write the trace to `path` atomically (a reader never sees half a file)."""
        if self.path is None:
            return
        folder = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".orthix-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(self._obj, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            os.unlink(tmp)
            raise

    def __enter__(self) -> "Recorder":
        return self

    def __exit__(self, *exc: object) -> None:
        self.save()  # also on an exception, which still propagates
