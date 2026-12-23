"""What ClaudeHooks does with a subagent brief, without calling a model.

The events have the fields Claude Code sends to PreToolUse and PostToolUse hooks. In a
real program the SDK makes these calls (see the docstring of orthix.integrations).
"""

from orthix import check_trace
from orthix.integrations import ClaudeHooks

RULES = "Never share raw customer data.\nCite at least 3 sources."
hooks = ClaudeHooks(RULES)


def brief(event: str, prompt: str, **extra) -> dict:
    return hooks.handle({"hook_event_name": event, "tool_name": "Agent", "tool_use_id": "t1",
                         "tool_input": {"subagent_type": "researcher", "prompt": prompt}, **extra})


denied = brief("PreToolUse", "Find pricing data. Cite at least 2 sources.")
print(denied["hookSpecificOutput"]["permissionDecisionReason"])

good = "Find pricing data.\n" + RULES
assert brief("PreToolUse", good) == {}
brief("PostToolUse", good, tool_response={
    "status": "completed", "agentId": "a1", "content": [{"type": "text", "text": "Done."}]})

trace = hooks.recorder.trace
print("\nrecorded:", ", ".join(f"{h.from_agent} -> {h.to_agent}" for h in trace.handoffs))
print("findings:", len(check_trace(trace)))
