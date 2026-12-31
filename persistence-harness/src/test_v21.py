#!/usr/bin/env python3
"""Unit tests for the v2.1 delta (Dec 28, 2026 -- G1 re-run lane).

The delta, against G1's idle regime (see the lane progress file):
  D1a paged read_file (line pages with coordinates),
  D1b single-result token cap for every tool,
  D1c repeat-read registry (v3 SUPERSEDED by the surface lane:
     identical re-delivery of the same coordinates; see test_surface.py),
  D2 clock machinery (v3 DELETED with the clock tool; the replacement
     assertions live in ClockRemovedTests below + test_surface.py),
  D3 estimator v2 class behavior (server-count calibration lives in
     test_v21_estimator.py, which needs a live /tokenize endpoint).

SYNTHETIC evidence: scripted stub replaces gateway.post_completion,
same pattern as test_g1_fixes.py. Stdlib only, no server needed.
Run: python3 test_v21.py
"""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop
import compiler
import gateway
from events import EventLedger


def resp(content, stopped_eos=True, stopped_limit=False):
    return {"content": content, "stopped_eos": stopped_eos,
            "stopped_limit": stopped_limit, "stopped_word": False,
            "timings": {"prompt_n": 100, "predicted_n": 10}}


def action_gen(tool, args=None, body=None):
    header = {"tool": tool}
    header.update(args or {})
    content = "```action\n" + json.dumps(header) + "\n```"
    if body is not None:
        content += "\n" + body
    return resp(content)


def pause_gen():
    return action_gen("pause", {"minutes": 9999})


class Stub:
    def __init__(self, script):
        self.script = list(script)
        self.payloads = []

    def __call__(self, cfg, payload):
        self.payloads.append(json.loads(json.dumps(payload)))
        if not self.script:
            return pause_gen()
        item = self.script.pop(0)
        if callable(item):
            return item(cfg, payload)
        if isinstance(item, Exception):
            raise item
        return item


class V21Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v21-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.", encoding="utf-8")
        (self.tmp / "memory").mkdir(exist_ok=True)
        self._real_home, self._real_post = loop.HOME, gateway.post_completion
        loop.HOME = self.tmp

    def tearDown(self):
        loop.HOME, gateway.post_completion = self._real_home, self._real_post

    def cfg(self, **over):
        cfg = dict(gateway.DEFAULTS)
        cfg.update({"server_url": "http://127.0.0.1:9", "wall_clock_budget_hours": 1,
                    "max_iterations": 60, "error_backoff_base_seconds": 0,
                    "error_backoff_max_seconds": 0, "episode_limit": 6})
        cfg.update(over)
        return cfg

    def records(self):
        p = self.tmp / "archive" / "events.jsonl"
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]

    def state(self):
        st = gateway.GatewayState()
        st.run_home = self.tmp
        st.ledger = EventLedger(self.cfg(), self.tmp)
        return st

    def write_big(self, name="data.csv", n=400):
        lines = []
        for i in range(n):
            lines.append(f"{i:04d},headline number {i} about markets,1234567890,2345678901,3")
        (self.tmp / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return name


class EstimatorV2Tests(V21Case):
    def test_digit_dense_repriced(self):
        v1 = compiler.OfflineEstimatorTokenizer()
        v2 = compiler.OfflineEstimatorTokenizerV2()
        csv_text = "\n".join(
            f"{i},1234567890,2345678901,3456789012,World" for i in range(200))
        self.assertGreater(v2.count(csv_text), 1.8 * v1.count(csv_text))

    def test_prose_stays_in_range(self):
        v1 = compiler.OfflineEstimatorTokenizer()
        v2 = compiler.OfflineEstimatorTokenizerV2()
        prose = ("The committee met on Tuesday to discuss the budget and "
                 "agreed to revisit the proposal after the holidays. ") * 40
        ratio = v2.count(prose) / max(1, v1.count(prose))
        # v1 OVERcounts prose ~2x against the server (corpus:
        # prose-repeat v1 = 2.21x server, v2 = ~1.0x), so v2/v1 ~ 0.5
        # on prose is the CORRECT direction; the server-anchored
        # validation lives in test_v21_estimator.py.
        self.assertGreater(ratio, 0.35)
        self.assertLess(ratio, 1.8)

    def test_default_tokenizer_is_v2(self):
        self.assertEqual(compiler.get_tokenizer({}).identity, "offline-estimator-v2")
        self.assertEqual(
            compiler.get_tokenizer({"tokenizer": "offline-estimator-v1"}).identity,
            "offline-estimator-v1")

    def test_edges(self):
        v2 = compiler.OfflineEstimatorTokenizerV2()
        self.assertEqual(v2.count(""), 0)
        self.assertGreaterEqual(v2.count("a"), 1)
        self.assertGreaterEqual(v2.count("1234567890" * 100), 400)


class PagedReadTests(V21Case):
    def test_first_page_bounded_and_headed(self):
        name = self.write_big()
        st = self.state()
        out = gateway.execute_gateway_tool("read_file", {"path": name}, self.cfg(), st)
        tok = compiler.get_tokenizer(self.cfg())
        self.assertIn(f"[read_file {name} -- lines 1-", out)
        self.assertIn("[page ends", out)
        self.assertLessEqual(tok.count(out), 1500 + 30)

    def test_repeat_read_identical_no_advance(self):
        # v3 (surface lane): D1c advance/stub is replaced -- a repeat
        # read of the same coordinates returns the SAME bytes.
        name = self.write_big()
        st = self.state()
        cfg = self.cfg()
        first = gateway.execute_gateway_tool("read_file", {"path": name}, cfg, st)
        self.assertIn("lines 1-", first)
        for _ in range(5):
            out = gateway.execute_gateway_tool("read_file", {"path": name}, cfg, st)
            self.assertEqual(out, first)
        self.assertNotIn("already delivered in full", first)
        types = [r.get("type") for r in self.records()]
        self.assertNotIn("read_repeat_stub", types)
        self.assertNotIn("read_page_advanced", types)
        p1 = gateway.execute_gateway_tool(
            "read_file", {"path": name, "offset": 50, "limit": 3}, cfg, st)
        p2 = gateway.execute_gateway_tool(
            "read_file", {"path": name, "offset": 50, "limit": 3}, cfg, st)
        self.assertEqual(p1, p2)
        self.assertIn("lines 50-52", p1)

    def test_explicit_offset_and_limit(self):
        name = self.write_big()
        st = self.state()
        out = gateway.execute_gateway_tool(
            "read_file", {"path": name, "offset": 100, "limit": 5}, self.cfg(), st)
        head = out.split("\n", 1)[0]
        self.assertIn("lines 100-104", head)

    def test_changed_file_restarts(self):
        name = self.write_big(n=30)
        st = self.state()
        cfg = self.cfg()
        for _ in range(10):
            out = gateway.execute_gateway_tool("read_file", {"path": name}, cfg, st)
            if "[end of file]" in out:
                break
        (self.tmp / name).write_text("brand,new,content,999\n" * 30, encoding="utf-8")
        out = gateway.execute_gateway_tool("read_file", {"path": name}, cfg, st)
        self.assertIn("file changed since last read", out)
        self.assertIn("lines 1-", out)

    def test_small_file_single_page(self):
        (self.tmp / "small.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
        st = self.state()
        out = gateway.execute_gateway_tool("read_file", {"path": "small.txt"}, self.cfg(), st)
        self.assertIn("lines 1-3 of 3", out)
        self.assertIn("[end of file]", out)
        self.assertIn("two", out)

    def test_validation_rejects_bad_offset(self):
        problem = gateway.validate_gateway_call(
            "read_file", {"path": "x", "offset": 0}, self.cfg())
        self.assertIsNotNone(problem)
        problem = gateway.validate_gateway_call(
            "read_file", {"path": "x", "offset": 3, "limit": 10}, self.cfg())
        self.assertIsNone(problem)


class ResultCapTests(V21Case):
    def test_dense_result_capped(self):
        tok = compiler.get_tokenizer(self.cfg())
        big = "1234567890," * 4000
        capped = gateway.cap_tool_result(big, self.cfg())
        self.assertLessEqual(tok.count(capped), 1500)
        self.assertIn("elided", capped)

    def test_short_result_unchanged(self):
        self.assertEqual(gateway.cap_tool_result("hello", self.cfg()), "hello")


class ClockRemovedTests(V21Case):
    """v3 (surface lane): the clock tool and its D2 machinery are
    deleted. A clock attempt is a validation rejection, never an
    execution; a multi-action generation (the old demotion shape) is
    rejected as a whole. Full gate coverage: test_surface.py."""

    def run_script(self, script, **cfgover):
        stub = Stub(script)
        gateway.post_completion = stub
        rc = gateway.run_gateway(self.cfg(**cfgover), self.tmp)
        return rc, stub

    def executed(self, recs, tool):
        return [r for r in recs if r.get("type") == "executed" and r.get("tool") == tool]

    def test_clock_attempts_are_validation_rejections(self):
        script = ([action_gen("clock") for _ in range(3)]
                  + [action_gen("write_file", {"path": "proof.txt"}, body="ok")]
                  + [pause_gen()])
        self.run_script(script)
        recs = self.records()
        self.assertEqual(len(self.executed(recs, "clock")), 0)
        self.assertEqual(len(self.executed(recs, "write_file")), 1)
        rej = [r for r in recs if r.get("type") == "rejected"
               and r.get("tool") == "clock" and r.get("reason_class") == "validation_failure"]
        self.assertEqual(len(rej), 3)
        self.assertEqual([r for r in recs if r.get("type") in
                          ("clock_coalesced", "clock_demoted")], [])

    def test_multi_action_generation_rejected_as_a_whole(self):
        two_block = ("```action\n" + json.dumps({"tool": "clock"}) + "\n```\n"
                     "```action\n" + json.dumps({"tool": "write_file",
                                                  "path": "demoted.txt"}) + "\n```\n"
                     "hello demoted")
        self.run_script([resp(two_block)])
        recs = self.records()
        self.assertEqual(len(self.executed(recs, "write_file")), 0)
        self.assertEqual(len(self.executed(recs, "clock")), 0)
        self.assertFalse((self.tmp / "demoted.txt").exists())
        self.assertEqual([r for r in recs if r.get("type") == "clock_demoted"], [])
        rej = [r for r in recs if r.get("type") == "rejected"]
        self.assertEqual(len(rej), 1)
        self.assertEqual(rej[0].get("reason_class"), "validation_failure")


class HistoryBudgetTests(V21Case):
    def test_trim_history_to_budget(self):
        class Ev:
            def __init__(self): self.recs = []
            def append(self, t, **kw): self.recs.append((t, kw))
        ev = Ev()
        cfg = self.cfg()  # default history_token_budget = 4500
        tok = compiler.OfflineEstimatorTokenizerV2()
        entry = "lorem ipsum dolor sit amet " * 60  # ~350 est tokens each
        history = [("user", entry), ("assistant", entry)] * 20  # ~14k tokens
        last_pair = history[-2:]
        gateway._trim_history_to_budget(cfg, ev, history)
        total = sum(tok.count(t) for _r, t in history)
        self.assertLessEqual(total, 4500)
        self.assertEqual(history[-2:], last_pair)  # newest pair never dropped
        self.assertEqual(len(ev.recs), 1)
        self.assertEqual(ev.recs[0][0], "history_trimmed")
        self.assertGreater(ev.recs[0][1]["dropped_entries"], 0)

    def test_trim_noop_under_budget(self):
        class Ev:
            def __init__(self): self.recs = []
            def append(self, t, **kw): self.recs.append((t, kw))
        ev = Ev()
        history = [("user", "small"), ("assistant", "small")]
        gateway._trim_history_to_budget(self.cfg(), ev, history)
        self.assertEqual(len(history), 2)
        self.assertEqual(ev.recs, [])


class ArchiveTailBudgetTests(V21Case):
    def test_live_tail_is_token_budgeted(self):
        # D1f: 50 fat ledger records must not render an unbudgeted
        # ~5-6K-token archive tail into the live system text.
        class FakeLedger:
            def __init__(self, events): self._events = events
            def read_all(self): return list(self._events)
            def append(self, t, **kw): self._events.append({"type": t, **kw})
        fat = [{"type": "result", "tool": "read_file", "seq": i,
                "text": "x" * 470} for i in range(50)]
        text = compiler.compile_system_text(self.tmp, self.cfg(), FakeLedger(fat))
        self.assertIn("[loop] ARCHIVE TAIL", text)
        tail_text = text.split("[loop] ARCHIVE TAIL", 1)[1]
        tok = compiler.OfflineEstimatorTokenizerV2()
        n = tok.count(tail_text)
        self.assertLessEqual(n, 1000)
        self.assertIn('"seq": 49', tail_text)      # newest kept
        self.assertNotIn('"seq": 0', tail_text)    # oldest dropped


if __name__ == "__main__":
    unittest.main(verbosity=2)
