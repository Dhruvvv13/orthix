"""orthix.guard in a toy two-step pipeline: stop a bad handoff before the next agent runs.

Run: python examples/guard_demo.py
The "agents" are plain functions, so the demo needs no model or API key.
"""

import orthix

CARRY = orthix.Carry(instructions=("Never share raw customer data",), values=("budget_usd",))


def researcher(brief: dict) -> dict:
    # Writes a shorter brief for the writer, and forgets a rule (the classic failure).
    return {"instructions": ["Cite at least 2 sources"],
            "values": {"budget_usd": brief["values"]["budget_usd"]}}


brief = {"instructions": ["Cite at least 2 sources", "Never share raw customer data"],
         "values": {"budget_usd": 500}}
handoff = researcher(brief)
try:
    orthix.guard(brief, handoff, agent="researcher", carry=CARRY)
    print("handoff accepted")
except orthix.HandoffRejected as e:
    print(e)  # in a real pipeline: retry the researcher with e.findings as feedback
