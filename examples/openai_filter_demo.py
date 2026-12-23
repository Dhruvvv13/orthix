"""What openai_filter records when a handoff filter drops a message, without calling a
model. HandoffInputData here is a stand-in with the SDK's field names; in a real program
pass the filter to `agents.handoff(agent, input_filter=...)`.
"""

from dataclasses import dataclass, replace

from orthix import Recorder, check_trace
from orthix.integrations import openai_filter


@dataclass(frozen=True)
class HandoffInputData:
    input_history: tuple
    pre_handoff_items: tuple = ()
    new_items: tuple = ()


def last_message_only(data: HandoffInputData) -> HandoffInputData:
    return replace(data, input_history=data.input_history[-1:])


recorder = Recorder()
input_filter = openai_filter(recorder, "triage", "billing", inner=last_message_only)
input_filter(HandoffInputData((
    {"role": "user", "content": "Never refund more than $50."},
    {"role": "user", "content": "The customer wants a refund for order 81."},
)))
for finding in check_trace(recorder.trace):
    print(finding.severity, finding.kind, finding.message)
