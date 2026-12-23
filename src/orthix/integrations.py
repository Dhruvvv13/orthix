"""Get handoffs out of agent frameworks: record them, and stop one that loses a rule.

Neither framework is imported: the hooks are plain callables that take and return what
the framework documents, so orthix stays dependency-free.

Claude Agent SDK:

    hooks = ClaudeHooks("Never share raw customer data.", path="run.json")
    options = ClaudeAgentOptions(hooks={
        "PreToolUse": [HookMatcher(matcher="Agent|Task", hooks=[hooks])],
        "PostToolUse": [HookMatcher(matcher="Agent|Task|SubagentHandback", hooks=[hooks])],
    })

Claude Code runs the same class as a command: `orthix hook --rules rules.txt`.

OpenAI Agents SDK:

    handoff(billing, input_filter=openai_filter(recorder, "triage", "billing"))
"""

import inspect
import os
from collections.abc import Callable
from typing import Any

from orthix.check import HandoffRejected, _coerce, guard
from orthix.model import Carry, Payload
from orthix.recorder import Recorder

LEAD = "lead"
_SPAWN = ("Agent", "Task")  # Task is the tool's previous name, still accepted as an alias


def _carry_all(rules: str | dict) -> tuple[Payload, Carry]:
    payload = _coerce(rules, "rules")
    return payload, Carry(payload.instructions, tuple(payload.values))


class ClaudeHooks:
    """A hook callback that checks and records every subagent brief.

    `rules` is a plain-text message or payload dict; every instruction and value in it must
    be in every brief. A brief that drops or changes one is denied, and the lead agent is
    told which. `enforce=False` only records. With `path`, the trace is saved after every
    step. `options` go to `orthix.guard` (threshold, check, qualifiers).
    """

    def __init__(self, rules: str | dict, *, path: str | os.PathLike | None = None,
                 enforce: bool = True, resume: bool = False, **options: Any) -> None:
        self._rules, self._carry = _carry_all(rules)
        self._enforce, self._options = enforce, options
        guard(self._rules, self._rules, **options)  # a bad option fails here, not in a hook
        if resume and path is not None and os.path.exists(path):
            self.recorder = Recorder.resume(path)
        else:
            self.recorder = Recorder(path, run_id="claude", carry=self._carry)
            self.recorder.handoff("user", LEAD, sent=rules, id="rules")

    async def __call__(self, input_data: dict, tool_use_id: str | None, context: Any) -> dict:
        return self.handle(input_data)

    def handle(self, event: dict) -> dict:
        """The hook output for one hook input; {} means "no opinion"."""
        name, tool = event.get("hook_event_name"), event.get("tool_name")
        if name == "PreToolUse" and tool in _SPAWN:
            return self._check(event)
        if name == "PostToolUse" and tool in _SPAWN:
            self._record(event)
        elif name == "PostToolUse" and tool == "SubagentHandback":
            # In auto mode a subagent reports through this tool, not in Agent's result.
            self._result(event.get("agent_type") or "subagent", event.get("agent_id"),
                         event["tool_input"].get("message", ""))
        return {}

    def _check(self, event: dict) -> dict:
        if not self._enforce:
            return {}
        try:
            guard(self._rules, event["tool_input"].get("prompt", ""), agent=LEAD,
                  carry=self._carry, **self._options)
        except HandoffRejected as e:
            problems = "\n".join(f"- {f.message}" for f in e.findings if f.severity == "error")
            return {"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason":
                    f"This subagent brief lost or changed required rules:\n{problems}\n"
                    "Send it again with each of these rules word for word, one per line.",
            }}
        return {}

    def _record(self, event: dict) -> None:
        tool_input, response = event["tool_input"], event.get("tool_response")
        agent = tool_input.get("subagent_type") or "general-purpose"
        sender = event.get("agent_type") or LEAD  # set when a subagent spawns a subagent
        call = event.get("tool_use_id") or str(len(self.recorder.trace.handoffs))
        self._add(f"brief-{call}", sender, agent, tool_input.get("prompt", ""),
                  parent="rules" if sender == LEAD else False)
        if isinstance(response, dict) and response.get("status") == "completed":
            text = "\n".join(block.get("text", "") for block in response.get("content") or []
                             if isinstance(block, dict))
            self._result(agent, response.get("agentId") or call, text)
        # A background launch has no result here; only SubagentHandback reports it.

    def _result(self, agent: str, agent_id: str | None, text: str) -> None:
        # No parent: a report answers a brief, it doesn't pass the brief's rules on.
        self._add(f"result-{agent_id}", agent, LEAD, text, parent=False)

    def _add(self, hid: str, frm: str, to: str, text: str, parent: str | bool) -> None:
        if any(h.id == hid for h in self.recorder.trace.handoffs):
            return  # handed back already; the Agent result only holds a note about that
        self.recorder.handoff(frm, to, sent=text, id=hid, parent=parent)
        self.recorder.save()


def openai_filter(recorder: Recorder, frm: str, to: str, *, rules: str | dict | None = None,
                  inner: Callable[[Any], Any] | None = None, **options: Any
                  ) -> Callable[[Any], Any]:
    """An `input_filter` for an OpenAI Agents SDK handoff from `frm` to `to`.

    Records the messages before and after `inner` (your own filter, sync or async), so
    `orthix` shows what that filter dropped. The data passes through unchanged. With
    `rules`, a handoff whose messages lost one raises HandoffRejected, which ends the run.
    Tool calls and tool outputs are not recorded, only messages.
    """
    required = _carry_all(rules) if rules is not None else None

    def finish(before: str, data: Any) -> Any:
        after = _openai_text(data)
        recorder.handoff(frm, to, sent=before, received=after)
        recorder.save()
        if required:
            guard(required[0], after, agent=frm, carry=required[1], **options)
        return data

    def input_filter(data: Any) -> Any:
        before = _openai_text(data)
        out = inner(data) if inner else data
        if inspect.isawaitable(out):
            async def wait() -> Any:
                return finish(before, await out)
            return wait()
        return finish(before, out)

    return input_filter


def _openai_text(data: Any) -> str:
    """The messages the next agent gets from a HandoffInputData, one block per message."""
    history = data.input_history
    if isinstance(history, str):
        history = ({"role": "user", "content": history},)
    override = getattr(data, "input_items", None)
    items = [*data.pre_handoff_items, *(data.new_items if override is None else override)]
    texts = []
    for item in [*history, *(i.to_input_item() for i in items)]:
        if not isinstance(item, dict) or "role" not in item:
            continue  # a tool call, a tool output, or reasoning
        content = item.get("content") or ""
        texts.append(content if isinstance(content, str) else
                     "\n".join(part.get("text") or "" for part in content
                               if isinstance(part, dict)))
    return "\n".join(texts)
