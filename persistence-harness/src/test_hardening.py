#!/usr/bin/env python3
"""Unit tests for the Dec 26, 2026 harness hardening (loop.py).

SYNTHETIC evidence: these tests inject malformed tool calls and HTTP 500
server rejections at the harness boundary via a scripted fake model
(loop.call_model is monkeypatched). They prove the harness-side controls
— pre-dispatch validation, error feedback, recovery, circuit breaker —
without needing the real model to misbehave on cue. The live smoke in
the lane report is the natural-evidence counterpart.

Run: python3 test_hardening.py   (stdlib only, no server needed)
"""
import importlib.util, json, sys, tempfile, unittest, urllib.error
from pathlib import Path

SRC = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)


def tool_msg(call_id, name, arguments):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": name, "arguments": arguments}}]}


def pause_msg(call_id="p1"):
    return tool_msg(call_id, "pause", '{"minutes": 9999}')


class HarnessCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="harness-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.", encoding="utf-8")
        self._real_home, self._real_call = loop.HOME, loop.call_model
        loop.HOME = self.tmp

    def tearDown(self):
        loop.HOME, loop.call_model = self._real_home, self._real_call

    def cfg(self, **over):
        cfg = dict(loop.DEFAULTS)
        cfg.update({"server_url": "http://127.0.0.1:9/v1", "wall_clock_budget_hours": 1,
                    "max_iterations": 50, "error_backoff_base_seconds": 0,
                    "error_backoff_max_seconds": 0, "max_consecutive_failures": 6})
        cfg.update(over)
        return cfg

    def records(self):
        p = self.tmp / "archive" / "archive.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]


class TestValidate(unittest.TestCase):
    def test_missing_required_names_the_argument(self):
        prob = loop.validate_tool_call("write_file", {"content": "x"})
        self.assertIn("missing required argument 'path'", prob)

    def test_wrong_type_named(self):
        prob = loop.validate_tool_call("pause", {"minutes": "five"})
        self.assertIn("'minutes'", prob)
        self.assertIn("number", prob)

    def test_unknown_tool(self):
        self.assertIn("unknown tool", loop.validate_tool_call("nope", {}))

    def test_unparseable_arguments(self):
        prob = loop.validate_tool_call("shell", {}, args_parse_error="Expecting value: line 1")
        self.assertIn("not valid JSON", prob)

    def test_valid_calls_pass(self):
        self.assertIsNone(loop.validate_tool_call("write_file", {"path": "a.md", "content": "x"}))
        self.assertIsNone(loop.validate_tool_call("archive_search", {"query": "x"}))
        self.assertIn("unknown tool", loop.validate_tool_call("clock", {}))  # v3: clock deleted
        self.assertIsNone(loop.validate_tool_call("set_alarm", {"note": "n", "minutes_from_now": 5}))


class TestRecovery(HarnessCase):
    def test_malformed_call_rejected_with_feedback_then_recovers(self):
        calls = {"n": 0}
        def fake(cfg, messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return tool_msg("c1", "write_file", '{"content": "hello"}')  # missing path
            if calls["n"] == 2:
                tool_results = [m.get("content", "") for m in messages if m.get("role") == "tool"]
                assert any("validation_error" in t and "missing required argument 'path'" in t
                           for t in tool_results), f"feedback not visible to model: {tool_results}"
                assert not (self.tmp / "proof.txt").exists(), "rejected call must not execute"
                return tool_msg("c2", "write_file", '{"path": "proof.txt", "content": "recovered"}')
            return pause_msg()
        loop.call_model = fake
        self.assertEqual(loop.run(self.cfg()), 0)
        self.assertEqual((self.tmp / "proof.txt").read_text(encoding="utf-8"), "recovered")
        recs = self.records()
        self.assertEqual(sum(1 for r in recs if r.get("type") == "tool_validation_error"), 1)
        self.assertTrue(any(r.get("event") == "run_end" for r in recs))

    def test_http500_gets_feedback_notice_then_recovers(self):
        calls = {"n": 0}
        def fake(cfg, messages):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError("http://x", 500, "Internal Server Error", {}, None)
            notices = [m.get("content", "") for m in messages if m.get("role") == "user"]
            assert any("[harness notice]" in t and "server_http_500" in t for t in notices), \
                f"no feedback notice in context: {notices[-3:]}"
            return pause_msg()
        loop.call_model = fake
        self.assertEqual(loop.run(self.cfg()), 0)
        recs = self.records()
        errs = [r for r in recs if r.get("event") == "model_error"]
        self.assertEqual(len(errs), 1)
        self.assertEqual(errs[0].get("error_class"), "server_http_500")
        self.assertTrue(any(r.get("event") == "error_feedback" for r in recs))

    def test_circuit_breaker_trips_instead_of_spinning(self):
        def always500(cfg, messages):
            raise urllib.error.HTTPError("http://x", 500, "Internal Server Error", {}, None)
        loop.call_model = always500
        self.assertEqual(loop.run(self.cfg(max_consecutive_failures=3)), 0)
        recs = self.records()
        self.assertEqual(sum(1 for r in recs if r.get("event") == "model_error"), 3)
        brk = [r for r in recs if r.get("event") == "circuit_breaker"]
        self.assertEqual(len(brk), 1)
        self.assertEqual(brk[0].get("consecutive_failures"), 3)
        self.assertEqual(brk[0].get("error_class"), "server_http_500")
        self.assertTrue(any(r.get("event") == "run_end" for r in recs))
        self.assertFalse(any(r.get("event") == "max_iterations" for r in recs))

    def test_validation_streak_also_trips_breaker(self):
        def always_bad(cfg, messages):
            return tool_msg("cx", "write_file", '{"content": "x"}')  # always missing path
        loop.call_model = always_bad
        self.assertEqual(loop.run(self.cfg(max_consecutive_failures=2)), 0)
        recs = self.records()
        brk = [r for r in recs if r.get("event") == "circuit_breaker"]
        self.assertEqual(len(brk), 1)
        self.assertEqual(brk[0].get("error_class"), "tool_validation")


if __name__ == "__main__":
    unittest.main(verbosity=2)
