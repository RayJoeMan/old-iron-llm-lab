#!/usr/bin/env python3
"""Gate tests for the Step 1 action gateway (gateway.py), per plan §3 /
CONTRACT.md. Prong (a) is test_hardening.py, run separately (v1 suite,
unmodified). This file covers prongs (b)-(g) plus unit tests for the new
tools and parser classes.

SYNTHETIC evidence: a scripted stub replaces gateway.post_completion —
the exact analogue of v1's monkeypatched loop.call_model — returning the
archived Dec 26 failure shapes and well-behaved actions on cue.

Run: python3 test_gateway.py   (stdlib only, no server needed)
"""
import importlib.util, json, sys, tempfile, unittest, urllib.error
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop  # gateway/events must share THIS loop instance
import gateway
from gateway import EpisodeBreaker

ALLOWED_FIELDS = {"prompt", "temperature", "seed", "n_predict", "stop",
                  "cache_prompt", "grammar"}


def resp(content, stopped_eos=True, stopped_limit=False, stopped_word=False):
    return {"content": content, "stopped_eos": stopped_eos,
            "stopped_limit": stopped_limit, "stopped_word": stopped_word,
            "timings": {"prompt_n": 100, "predicted_n": 10}}


def action_gen(tool, args=None, body=None, **kw):
    header = {"tool": tool}
    header.update(args or {})
    content = "```action\n" + json.dumps(header) + "\n```"
    if body is not None:
        content += "\n" + body
    return resp(content, **kw)


def pause_gen():
    # v1 semantics: a pause past the idle bound ends the run cleanly.
    return action_gen("pause", {"minutes": 9999})


def http500():
    return urllib.error.HTTPError("http://x", 500, "Internal Server Error", {}, None)


class Stub:
    """Scripted post_completion replacement; records every payload."""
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


class GatewayCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gateway-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.", encoding="utf-8")
        self._real_home, self._real_post = loop.HOME, gateway.post_completion
        loop.HOME = self.tmp

    def tearDown(self):
        loop.HOME, gateway.post_completion = self._real_home, self._real_post

    def cfg(self, **over):
        cfg = dict(gateway.DEFAULTS)
        cfg.update({"server_url": "http://127.0.0.1:9", "wall_clock_budget_hours": 1,
                    "max_iterations": 50, "error_backoff_base_seconds": 0,
                    "error_backoff_max_seconds": 0, "episode_limit": 6})
        cfg.update(over)
        return cfg

    def run_script(self, script, **cfgover):
        stub = Stub(script)
        gateway.post_completion = stub
        rc = gateway.run_gateway(self.cfg(**cfgover), self.tmp)
        return rc, stub

    def records(self):
        p = self.tmp / "archive" / "events.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]

    def of_type(self, recs, t):
        return [r for r in recs if r.get("type") == t]


# ---------------- unit tests: new tools + parser classes ----------------

class TestNewTools(GatewayCase):
    def test_append_file_creates_then_appends(self):
        st = gateway.GatewayState()
        cfg = self.cfg()
        r1 = gateway.execute_gateway_tool("append_file", {"path": "a.txt", "content": "one\n"}, cfg, st)
        r2 = gateway.execute_gateway_tool("append_file", {"path": "a.txt", "content": "two\n"}, cfg, st)
        self.assertIn("appended", r1); self.assertIn("appended", r2)
        self.assertEqual((self.tmp / "a.txt").read_text(encoding="utf-8"), "one\ntwo\n")

    def test_patch_file_replaces_single_anchor(self):
        (self.tmp / "b.txt").write_text("alpha MARKER omega", encoding="utf-8")
        st = gateway.GatewayState()
        gateway.execute_gateway_tool("patch_file",
                                      {"path": "b.txt", "anchor": "MARKER", "content": "beta"},
                                      self.cfg(), st)
        self.assertEqual((self.tmp / "b.txt").read_text(encoding="utf-8"), "alpha beta omega")

    def test_patch_file_anchor_not_unique_rejected(self):
        (self.tmp / "c.txt").write_text("dup and dup", encoding="utf-8")
        st = gateway.GatewayState()
        with self.assertRaises(ValueError) as cm:
            gateway.execute_gateway_tool("patch_file",
                                         {"path": "c.txt", "anchor": "dup", "content": "x"},
                                         self.cfg(), st)
        self.assertIn("exactly once", str(cm.exception))
        # ... and the validator names it as a validation problem too.
        prob = gateway.validate_gateway_call("patch_file",
                                             {"path": "c.txt", "anchor": "dup", "content": "x"},
                                             self.cfg())
        self.assertIn("exactly once", prob)
        self.assertEqual((self.tmp / "c.txt").read_text(encoding="utf-8"), "dup and dup")

    def test_wait_tool_and_cap(self):
        cfg = self.cfg()
        st = gateway.GatewayState()
        self.assertIsNone(gateway.validate_gateway_call("wait", {"minutes": 5}, cfg))
        gateway.execute_gateway_tool("wait", {"minutes": 5}, cfg, st)
        self.assertEqual(st.wait_minutes, 5.0)
        prob = gateway.validate_gateway_call("wait", {"minutes": 9999}, cfg)
        self.assertIsNotNone(prob)
        self.assertIn("wait cap", prob)

    def test_wait_action_executes_in_run(self):
        rc, stub = self.run_script([action_gen("wait", {"minutes": 0}),
                                    action_gen("write_file", {"path": "proof.txt"}, body="ok"),
                                    pause_gen()])
        self.assertEqual(rc, 0)
        recs = self.records()
        self.assertTrue(any(r.get("tool") == "wait" for r in self.of_type(recs, "executed")))
        self.assertEqual((self.tmp / "proof.txt").read_text(encoding="utf-8"), "ok")


class TestParserUnits(unittest.TestCase):
    def test_native_format_class(self):
        out = gateway.parse_generation('<tool_call>{"name": "clock"}</tool_call>', "eos")
        self.assertEqual(out["kind"], "native_format")

    def test_truncated_body_not_a_candidate(self):
        gen = action_gen("write_file", {"path": "x.txt"}, body="partial body",
                         stopped_eos=False, stopped_limit=True)
        out = gateway.parse_generation(gen["content"], "truncation")
        self.assertEqual(out["kind"], "truncation")

    def test_truncated_header_only_with_closed_fence_is_candidate(self):
        gen = action_gen("clock", {}, stopped_eos=False, stopped_limit=True)
        out = gateway.parse_generation(gen["content"], "truncation")
        self.assertEqual(out["kind"], "candidate")

    def test_think_stripped_and_archived(self):
        gen = resp("<think>secret reasoning</think>" +
                   action_gen("clock", {})["content"])
        out = gateway.parse_generation(gen["content"], "eos")
        self.assertEqual(out["kind"], "candidate")
        self.assertEqual(out["think_text"], "secret reasoning")

    def test_episode_breaker_policy_rejection_never_advances(self):
        b = EpisodeBreaker(limit=3)
        for _ in range(5):
            self.assertEqual(b.note_policy_rejection(), 0)
        self.assertFalse(b.note_failure("parse_failure"))
        self.assertTrue(b.note_failure("no_action") or b.count == 2)
        b.note_success()
        self.assertEqual(b.count, 0)


# ---------------- prong (b): request capture ----------------

class TestRequestCapture(GatewayCase):
    def test_no_tools_key_and_field_set_within_contract(self):
        rc, stub = self.run_script([
            resp("just prose, no action at all"),
            action_gen("write_file", {"path": "proof.txt"}, body="hello"),
            action_gen("clock", {}),
            pause_gen()])
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(len(stub.payloads), 4)
        for p in stub.payloads:
            self.assertNotIn("tools", p)
            self.assertNotIn("messages", p)
            self.assertLessEqual(set(p), ALLOWED_FIELDS, f"field set violation: {set(p)}")
            self.assertIsInstance(p["seed"], int)
            self.assertGreaterEqual(p["seed"], 0)
            self.assertEqual(p["stop"], ["<|im_end|>"])
            self.assertTrue(p["cache_prompt"])
            self.assertNotIn("grammar", p)  # grammar_enabled defaults false

    def test_grammar_field_only_when_enabled(self):
        payload = gateway.build_request(self.cfg(grammar_enabled=True), "prompt", {}, home=self.tmp)
        self.assertIn("grammar", payload)
        self.assertLessEqual(set(payload), ALLOWED_FIELDS)
        payload_off = gateway.build_request(self.cfg(), "prompt", {}, home=self.tmp)
        self.assertEqual(set(payload_off), ALLOWED_FIELDS - {"grammar"})


# ---------------- prong (c): malformed injection ----------------

MALFORMED = {
    # the archived Dec 26 shapes
    "unterminated_header_json": resp('```action\n{"tool": "write_file", "path": "x.md"'),
    "missing_required_arg": action_gen("write_file", {}, body="orphan body"),
    "runaway_prose_no_fence": resp("I will now explain my plan at length. " * 40),
    "native_tool_call": resp('<tool_call>{"name": "write_file", "arguments": '
                             '{"path": "native.txt", "content": "must not land"}}</tool_call>'),
    "truncated_long_body": action_gen("write_file", {"path": "trunc.txt"},
                                      body="z" * 3000, stopped_eos=False, stopped_limit=True),
}


class TestMalformedInjection(GatewayCase):
    def test_each_shape_caught_observation_no_spin(self):
        for name, bad in MALFORMED.items():
            with self.subTest(shape=name):
                self.setUp()
                try:
                    rc, stub = self.run_script([bad, pause_gen()])
                    self.assertEqual(rc, 0)
                    recs = self.records()
                    # a caught observation was returned to the model
                    self.assertTrue(self.of_type(recs, "observation"),
                                    f"{name}: no observation event")
                    # never an unbounded spin: bounded turns, no max_iterations end
                    self.assertLessEqual(len(stub.payloads), 3)
                    ends = [r for r in self.of_type(recs, "run_end")]
                    self.assertEqual(len(ends), 1)
                    self.assertNotEqual(ends[0].get("reason"), "max_iterations")
                finally:
                    self.tearDown()

    def test_native_format_never_executes(self):
        rc, stub = self.run_script([MALFORMED["native_tool_call"], pause_gen()])
        self.assertEqual(rc, 0)
        self.assertFalse((self.tmp / "native.txt").exists())
        recs = self.records()
        rej = [r for r in self.of_type(recs, "rejected") if r.get("reason_class") == "native_format"]
        self.assertEqual(len(rej), 1)
        self.assertFalse(any(r.get("tool") == "write_file" for r in self.of_type(recs, "executed")))

    def test_truncated_body_never_executes(self):
        rc, stub = self.run_script([MALFORMED["truncated_long_body"], pause_gen()])
        self.assertEqual(rc, 0)
        self.assertFalse((self.tmp / "trunc.txt").exists())
        recs = self.records()
        gens = [r for r in self.of_type(recs, "generation") if r.get("finish_class") == "truncation"]
        self.assertEqual(len(gens), 1)

    def test_body_cap_write_chunks_and_patch_rejection_names_the_cap(self):
        # Rung 0 (Dec 29, 2026): this test previously pinned the OLD
        # contract — an over-cap write_file was rejected with a detail
        # naming the cap (test_body_cap_rejection_names_the_cap).
        # Repair 2 replaces that contract for file-building tools: the
        # harness splits the body and writes it whole. The cap-naming
        # rejection survives for patch_file (not chunkable).
        rc, stub = self.run_script(
            [action_gen("write_file", {"path": "big.txt"}, body="y" * 40), pause_gen()],
            body_cap_chars=16)
        self.assertEqual(rc, 0)
        self.assertEqual((self.tmp / "big.txt").read_text(encoding="utf-8"),
                         "y" * 40)
        recs = self.records()
        cw = self.of_type(recs, "chunked_write")
        self.assertEqual(len(cw), 1)
        self.assertGreaterEqual(cw[0]["chunks"], 2)
        self.assertEqual([r for r in self.of_type(recs, "rejected")
                          if r.get("reason_class") == "validation_failure"], [])
        # patch_file: the rejection still fires and still names the cap.
        (self.tmp / "p.txt").write_text("alpha MARKER omega", encoding="utf-8")
        rc, stub = self.run_script(
            [action_gen("patch_file", {"path": "p.txt", "anchor": "MARKER"},
                        body="z" * 40), pause_gen()],
            body_cap_chars=16)
        self.assertEqual(rc, 0)
        recs = self.records()
        rej = [r for r in self.of_type(recs, "rejected") if r.get("reason_class") == "validation_failure"]
        self.assertEqual(len(rej), 1)
        self.assertIn("16-char body cap", rej[0]["detail"])
        self.assertEqual((self.tmp / "p.txt").read_text(encoding="utf-8"),
                         "alpha MARKER omega")


# ---------------- prong (d): perturbation byte-diff ----------------

class TestPerturbation(GatewayCase):
    def test_retry_differs_in_at_least_two_dimensions(self):
        rc, stub = self.run_script([resp("prose only, no action"), pause_gen()])
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(len(stub.payloads), 2)
        failed, retry = stub.payloads[0], stub.payloads[1]
        diffs = 0
        # action format: degraded spec present on retry, absent before
        if "1-degraded" in retry["prompt"] and "1-degraded" not in failed["prompt"]:
            diffs += 1
        # context shape: retry prompt carries the failure observation
        if retry["prompt"] != failed["prompt"] and "no action found" in retry["prompt"]:
            diffs += 1
        # sampling seed: explicit step
        if retry["seed"] != failed["seed"]:
            diffs += 1
        # temperature stepped too (bonus evidence, not one of the three)
        self.assertGreater(retry["temperature"], failed["temperature"])
        self.assertGreaterEqual(diffs, 2, f"only {diffs} perturbation dimensions changed")


# ---------------- prong (e): raw-archive completeness ----------------

class TestRawArchive(GatewayCase):
    def test_every_generation_has_full_raw_record(self):
        gens_in = [
            resp("MARKER_PROSE_1 no action here"),
            resp("<think>MARKER_THINK_2</think>" + action_gen("clock", {})["content"]),
            action_gen("write_file", {"path": "proof.txt"}, body="MARKER_BODY_3"),
            pause_gen(),
        ]
        rc, stub = self.run_script(gens_in)
        self.assertEqual(rc, 0)
        recs = self.records()
        gen_recs = self.of_type(recs, "generation")
        self.assertEqual(len(gen_recs), len(gens_in))
        raws = [r["raw_text"] for r in gen_recs]
        for g in gens_in:
            self.assertIn(g["content"], raws)
        think_recs = [r for r in gen_recs if r.get("think_text")]
        self.assertEqual(len(think_recs), 1)
        self.assertIn("MARKER_THINK_2", think_recs[0]["think_text"])


# ---------------- prong (f): episode breaker ----------------

class TestEpisodeBreaker(GatewayCase):
    def test_alternating_failures_trip_breaker_across_classes(self):
        cycle = [
            lambda cfg, p: (_ for _ in ()).throw(http500()),          # server_error
            resp("prose only, drifting"),                              # no_action
            action_gen("write_file", {}, body="missing path"),         # validation_failure
            resp('<tool_call>{"name": "clock"}</tool_call>'),          # native_format
            resp('```action\n{"tool": '),                              # parse_failure
            action_gen("write_file", {"path": "t.txt"}, body="cut",
                       stopped_eos=False, stopped_limit=True),         # truncation
        ]
        state = {"i": 0}
        def alternating(cfg, payload):
            item = cycle[state["i"] % len(cycle)]
            state["i"] += 1
            return item(cfg, payload) if callable(item) else item
        rc, stub = self.run_script([alternating] * 60, max_iterations=50)
        self.assertEqual(rc, 0)
        recs = self.records()
        brk = self.of_type(recs, "circuit_breaker")
        self.assertEqual(len(brk), 1)
        self.assertLessEqual(brk[0]["episode_length"], 6)
        ends = self.of_type(recs, "run_end")
        self.assertEqual(ends[0].get("reason"), "circuit_breaker")
        # tripped within the allowance — nowhere near max_iterations
        self.assertLessEqual(len(stub.payloads), 6)
        self.assertLess(len(stub.payloads), 50)


# ---------------- prong (g): recovery ----------------

RECOVERY_FAILURES = {
    "prose": resp("no action in this generation"),
    "parse_failure": resp('```action\n{"tool": "write_file", "path": '),
    "validation_failure": action_gen("write_file", {}, body="orphan"),
    "native_format": resp('<tool_call>{"name": "clock"}</tool_call>'),
    "server_error": None,  # exception, handled below
    "truncation": action_gen("write_file", {"path": "trunc.txt"}, body="cut off",
                             stopped_eos=False, stopped_limit=True),
}


class TestRecovery(GatewayCase):
    def test_single_injection_recovers_within_allowance(self):
        for name, bad in RECOVERY_FAILURES.items():
            with self.subTest(failure=name):
                self.setUp()
                try:
                    bad_item = http500() if name == "server_error" else bad
                    rc, stub = self.run_script([
                        bad_item,
                        action_gen("write_file", {"path": "proof.txt"}, body="recovered"),
                        pause_gen()])
                    self.assertEqual(rc, 0)
                    self.assertEqual((self.tmp / "proof.txt").read_text(encoding="utf-8"),
                                     "recovered", f"{name}: valid action not executed after failure")
                    recs = self.records()
                    self.assertTrue(any(r.get("tool") == "write_file"
                                        for r in self.of_type(recs, "executed")))
                    # stats keep attempted / rejected / executed separate
                    stats = gateway.compute_gateway_stats(gateway.EventLedger(self.cfg(), self.tmp))
                    self.assertGreaterEqual(stats["executed"], 1)
                    self.assertGreaterEqual(stats["attempted"], stats["executed"])
                finally:
                    self.tearDown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
