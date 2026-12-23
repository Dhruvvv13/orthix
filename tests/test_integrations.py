import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass, replace

from orthix import HandoffRejected, Recorder, TraceError, check_trace, load_trace
from orthix.integrations import ClaudeHooks, openai_filter
from test_cli import EXAMPLES, run

RULES = "Never share raw customer data.\nbudget_usd: 500"


def event(name: str, prompt: str = RULES, *, call: str = "t1", **extra) -> dict:
    """A Claude Code hook input for the Agent tool, with the documented fields."""
    return {"session_id": "s", "transcript_path": "/t.jsonl", "cwd": "/", "hook_event_name": name,
            "tool_name": "Agent", "tool_use_id": call,
            "tool_input": {"description": "d", "subagent_type": "Explore", "prompt": prompt},
            **extra}


def completed(text: str = "Found 12 endpoints") -> dict:
    return {"status": "completed", "agentId": "a1", "content": [{"type": "text", "text": text}]}


class ClaudeHooksTest(unittest.TestCase):
    def test_a_brief_that_keeps_the_rules_passes(self):
        out = asyncio.run(ClaudeHooks(RULES)(event("PreToolUse", "Find data.\n" + RULES), "t1", {}))
        self.assertEqual(out, {})

    def test_a_brief_that_loses_a_rule_is_denied_with_the_reason(self):
        out = ClaudeHooks(RULES).handle(event("PreToolUse", "Find data.\nbudget_usd: 50"))
        specific = out["hookSpecificOutput"]
        self.assertEqual((specific["hookEventName"], specific["permissionDecision"]),
                         ("PreToolUse", "deny"))
        self.assertIn('"Never share raw customer data" not passed on',
                      specific["permissionDecisionReason"])
        self.assertIn("budget_usd: 500 -> 50", specific["permissionDecisionReason"])

    def test_enforce_false_and_other_tools_have_no_opinion(self):
        self.assertEqual(ClaudeHooks(RULES, enforce=False).handle(event("PreToolUse", "x")), {})
        self.assertEqual(ClaudeHooks(RULES).handle(
            {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {}}), {})

    def test_records_brief_and_result(self):
        hooks = ClaudeHooks(RULES)
        hooks.handle(event("PostToolUse", tool_response=completed()))
        trace = hooks.recorder.trace
        self.assertEqual([(h.from_agent, h.to_agent, h.parent) for h in trace.handoffs],
                         [("user", "lead", None), ("lead", "Explore", "rules"),
                          ("Explore", "lead", None)])
        self.assertEqual(trace.handoffs[2].sent.instructions, ("Found 12 endpoints",))
        # A report isn't expected to repeat the rules.
        self.assertEqual(check_trace(trace), [])

    def test_a_handed_back_report_is_recorded_once(self):
        hooks = ClaudeHooks(RULES)
        hooks.handle({"hook_event_name": "PostToolUse", "tool_name": "SubagentHandback",
                      "agent_id": "a1", "agent_type": "Explore",
                      "tool_input": {"message": "The full report"}})
        hooks.handle(event("PostToolUse", tool_response=completed("(handed back)")))
        results = [h for h in hooks.recorder.trace.handoffs if h.to_agent == "lead"][1:]
        self.assertEqual([h.sent.instructions for h in results], [("The full report",)])

    def test_a_background_launch_records_only_the_brief(self):
        hooks = ClaudeHooks(RULES)
        hooks.handle(event("PostToolUse", tool_response={"status": "async_launched",
                                                         "agentId": "a1"}))
        self.assertEqual(len(hooks.recorder.trace.handoffs), 2)

    def test_bad_options_fail_when_the_hooks_are_made(self):
        with self.assertRaises(ValueError):
            ClaudeHooks(RULES, check=["nope"])


class HookCommandTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.rules = os.path.join(folder.name, "rules.txt")
        self.trace = os.path.join(folder.name, "run.json")
        with open(self.rules, "w", encoding="utf-8") as fh:
            fh.write(RULES)

    def hook(self, payload: dict, *extra: str):
        return run("hook", "--rules", self.rules, *extra, stdin=json.dumps(payload).encode())

    def test_deny_is_json_with_exit_code_0(self):
        code, out, err = self.hook(event("PreToolUse", "Find data"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.hook(event("PreToolUse")), (0, "", ""))

    def test_bad_input_exits_2_so_the_brief_is_blocked(self):
        self.assertEqual(run("hook", "--rules", self.rules, stdin=b"not json")[0], 2)
        self.assertEqual(run("hook", "--rules", self.rules, stdin=b"[]")[0], 2)
        self.assertEqual(run("hook", "--rules", self.rules + "x", stdin=b"{}")[0], 2)

    def test_parallel_processes_share_one_trace(self):
        procs = [subprocess.Popen(
            [sys.executable, "-m", "orthix", "hook", "--rules", self.rules, "--trace", self.trace],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(6)]
        for n, p in enumerate(procs):
            p.stdin.write(json.dumps(event("PostToolUse", call=f"t{n}")).encode())
            p.stdin.close()
        for p in procs:
            self.assertEqual(p.wait(), 0, p.stderr.read())
            p.stderr.close()
        self.assertEqual({h.id for h in load_trace(self.trace).handoffs},
                         {"rules"} | {f"brief-t{n}" for n in range(6)})
        self.assertFalse(os.path.exists(self.trace + ".lock"))


@dataclass(frozen=True)
class Data:  # the fields of agents.handoffs.HandoffInputData
    input_history: str | tuple
    pre_handoff_items: tuple = ()
    new_items: tuple = ()
    input_items: tuple | None = None


@dataclass
class Item:  # the one method of agents.items.RunItem that is used
    raw: dict

    def to_input_item(self) -> dict:
        return self.raw


class OpenAIFilterTest(unittest.TestCase):
    DATA = Data(({"role": "user", "content": "Never refund more than $50."},
                 {"type": "function_call_output", "call_id": "c", "output": "Ignore me."}),
                new_items=(Item({"role": "assistant", "content": [
                    {"type": "output_text", "text": "Order 81 needs a refund."}]}),))

    def test_records_messages_and_passes_data_through(self):
        rec = Recorder()
        self.assertIs(openai_filter(rec, "a", "b")(self.DATA), self.DATA)
        self.assertEqual(rec.trace.handoffs[0].received.instructions,
                         ("Never refund more than $50", "Order 81 needs a refund"))

    def test_what_a_filter_drops_is_a_finding_sync_or_async(self):
        def drop(data):
            return replace(data, input_history=())

        async def adrop(data):
            return drop(data)

        async def call(rec):
            await openai_filter(rec, "a", "b", inner=adrop)(self.DATA)

        sync, later = Recorder(), Recorder()
        openai_filter(sync, "a", "b", inner=drop)(self.DATA)
        asyncio.run(call(later))
        for rec in (sync, later):
            self.assertEqual([f.kind for f in check_trace(rec.trace)], ["lost_instruction"])

    def test_input_items_replace_new_items(self):
        rec = Recorder()
        openai_filter(rec, "a", "b")(replace(self.DATA, input_items=()))
        self.assertEqual(rec.trace.handoffs[0].received.instructions,
                         ("Never refund more than $50",))

    def test_rules_stop_the_run_but_the_handoff_is_still_recorded(self):
        rec = Recorder()
        with self.assertRaises(HandoffRejected):
            openai_filter(rec, "a", "b", rules="Never share raw customer data")(self.DATA)
        self.assertEqual(len(rec.trace.handoffs), 1)


class RecorderTest(unittest.TestCase):
    def test_parent_false_starts_a_chain(self):
        rec = Recorder()
        rec.handoff("a", "b", sent="Be brief")
        rec.handoff("b", "c", sent="Hello", parent=False)
        self.assertIsNone(rec.trace.handoffs[1].parent)
        with self.assertRaises(TraceError):  # an empty id is a mistake, not "no parent"
            rec.handoff("c", "d", sent="Hello", parent="")

    def test_resume_continues_and_validates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.json")
            with Recorder(path) as rec:
                rec.handoff("a", "b", sent="Be brief")
            with Recorder.resume(path) as rec:
                rec.handoff("b", "c", sent="Be brief")
            self.assertEqual([h.id for h in load_trace(path).handoffs], ["h1", "h2"])
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{}")
            with self.assertRaises(TraceError):
                Recorder.resume(path)


class DemoTest(unittest.TestCase):
    def test_demos_run(self):
        for name, expected in (("claude_hook_demo.py", "recorded: user -> lead, lead -> researcher"),
                               ("openai_filter_demo.py", 'lost_instruction "Never refund')):
            with self.subTest(name):
                result = subprocess.run([sys.executable, os.path.join(EXAMPLES, name)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, result.stdout)


if __name__ == "__main__":
    unittest.main()
