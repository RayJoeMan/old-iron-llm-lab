#!/usr/bin/env python3
"""Gate tests for Step 4 (plan §6): ledger store hardening, stats rewrite,
repetition guard, side-effect journal, and the hygiene bundle (D5/D6,
launch guards). Prongs (a)-(f) are the pre-registered §6 gate.

Run: python3 test_ledger.py   (stdlib only, no server needed)
"""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop
import gateway
import compiler
import ledger
from events import EventLedger, LedgerError


def resp(content, **kw):
    d = {"content": content, "stopped_eos": True, "stopped_limit": False,
         "stopped_word": False, "timings": {"prompt_n": 100, "predicted_n": 10}}
    d.update(kw)
    return d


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
        self.payloads.append(payload)
        if not self.script:
            return pause_gen()
        item = self.script.pop(0)
        return item(cfg, payload) if callable(item) else item


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ledger-test-"))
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

    def records(self):
        p = self.tmp / "archive" / "events.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]

    def of_type(self, recs, t):
        return [r for r in recs if r.get("type") == t]


# ---------------- (a) three-number reconciliation ----------------

class TestThreeNumbers(LedgerCase):
    def test_synthetic_ledger_reconciles_exactly(self):
        led = EventLedger(self.cfg(), self.tmp)
        body = {"body_sha256": "a" * 64, "body_chars": 3}
        led.append("attempted", tool="write_file",
                   args={"path": "x.txt", "content": body}, generation_ref="gen-1")
        led.append("attempted", tool="write_file",
                   args={"path": "x.txt", "content": body}, generation_ref="gen-2")
        led.append("attempted", tool="clock", args={}, generation_ref="gen-3")
        led.append("rejected", tool="write_file", reason_class="validation_failure",
                   detail="bad", generation_ref="gen-1")
        led.append("rejected", tool=None, reason_class="parse_failure",
                   detail="bad json", generation_ref="gen-4")
        led.append("rejected", tool="write_file", reason_class="policy",
                   detail="dup", generation_ref="gen-2")
        led.append("rejected", tool=None, reason_class="native_format",
                   detail="native", generation_ref="gen-5")
        led.append("executed", tool="clock", result_ref="gen-3-result", duration_ms=1)
        led.append("result", tool="clock", text="noon", result_ref="gen-3-result")
        led.append("no_action", generation_ref="gen-6")
        led.append("generation", raw_text="cut", finish_class="truncation", ref="gen-7")
        led.append("generation", raw_text="fine", finish_class="eos", ref="gen-8")
        led.append("episode", event="opened", length=0)
        led.append("episode", event="closed", length=2)
        led.append("circuit_breaker", episode_length=6, last_class="no_action")
        led.append("run_end", iterations=9, reason="circuit_breaker")
        s = ledger.compute_stats_v2(led)
        self.assertEqual(s["attempted"], 3)
        self.assertEqual(s["rejected"], 4)
        self.assertEqual(s["rejected_by_class"],
                         {"validation_failure": 1, "parse_failure": 1,
                          "policy": 1, "native_format": 1})
        # D1: rejected calls are provably absent from the executed count —
        # 3 attempted, 4 rejected, exactly 1 executed (only the clock call).
        self.assertEqual(s["executed"], 1)
        self.assertEqual(s["no_action"], 1)
        self.assertEqual(s["native_format"], 1)
        self.assertEqual(s["truncation"], 1)
        self.assertEqual(s["policy_rejections"], 1)
        self.assertEqual(s["exact_duplicates"], 1)  # gen-2 repeats gen-1's hash
        self.assertEqual(s["episodes_opened"], 1)
        self.assertEqual(s["episodes_closed"], 1)
        self.assertEqual(s["breaker_events"], 1)
        # terminal state mirrors the ledger's own event, never "complete"
        self.assertEqual(s["terminal_state"], "circuit_breaker")

    def test_stats_header_states_what_each_counter_counts(self):
        text = ledger.format_stats_v2([])
        self.assertIn("What each counter counts, exactly:", text)
        self.assertIn("NEVER counts here (D1)", text)
        self.assertIn("terminal_state", text)


# ---------------- (b) repetition guard ----------------

class TestGuard(LedgerCase):
    def test_guard_unit_window_semantics(self):
        g = ledger.RepetitionGuard(window=2)
        args = {"path": "a.txt", "content": "same"}
        self.assertFalse(g.check_and_record("write_file", args))
        self.assertTrue(g.is_duplicate("write_file", args))
        self.assertFalse(g.is_duplicate("write_file",
                                        {"path": "a.txt", "content": "different"}))
        self.assertFalse(g.is_duplicate("read_file", {"path": "a.txt"}))
        # window=2 per path: two other writes push the original out
        g.check_and_record("write_file", {"path": "a.txt", "content": "w2"})
        g.check_and_record("write_file", {"path": "a.txt", "content": "w3"})
        self.assertFalse(g.is_duplicate("write_file", args))

    def test_identical_repeat_write_rejected_policy_no_episode_advance(self):
        rc, stub = None, Stub([
            action_gen("write_file", {"path": "dup.txt"}, body="same body"),
            action_gen("write_file", {"path": "dup.txt"}, body="same body"),
            action_gen("write_file", {"path": "dup.txt"}, body="other body"),
            pause_gen()])
        gateway.post_completion = stub
        rc = gateway.run_gateway(self.cfg(), self.tmp)
        self.assertEqual(rc, 0)
        recs = self.records()
        pol = [r for r in self.of_type(recs, "rejected")
               if r.get("reason_class") == "policy"]
        self.assertEqual(len(pol), 1)
        executed = self.of_type(recs, "executed")
        self.assertEqual(len([e for e in executed if e.get("tool") == "write_file"]), 2)
        self.assertEqual((self.tmp / "dup.txt").read_text(encoding="utf-8"), "other body")
        # the policy rejection did not open/advance an episode, no breaker
        self.assertEqual(self.of_type(recs, "circuit_breaker"), [])
        self.assertEqual(self.of_type(recs, "episode"), [])
        s = ledger.compute_stats_v2(recs)
        self.assertEqual(s["policy_rejections"], 1)
        self.assertGreaterEqual(s["exact_duplicates"], 1)

    def test_policy_run_forces_context_intervention_not_breaker(self):
        script = [action_gen("write_file", {"path": "dup.txt"}, body="same body")]
        script += [action_gen("write_file", {"path": "dup.txt"}, body="same body")] * 3
        script += [pause_gen()]
        gateway.post_completion = Stub(script)
        rc = gateway.run_gateway(self.cfg(episode_limit=3), self.tmp)
        self.assertEqual(rc, 0)
        recs = self.records()
        pol = [r for r in self.of_type(recs, "rejected")
               if r.get("reason_class") == "policy"]
        self.assertEqual(len(pol), 3)
        interventions = [r for r in self.of_type(recs, "context_intervention")
                         if r.get("reason") == "policy_rejection_run"]
        self.assertEqual(len(interventions), 1)
        self.assertEqual(self.of_type(recs, "circuit_breaker"), [])
        ends = self.of_type(recs, "run_end")
        self.assertNotEqual(ends[0].get("reason"), "circuit_breaker")


# ---------------- (c) persisted run clock (D6) ----------------

class TestRunClock(LedgerCase):
    def test_restart_resumes_original_budget_end(self):
        cfg = self.cfg(wall_clock_budget_hours=2)
        first = ledger.load_or_start_run_clock(self.tmp, cfg, now_ts=1000.0)
        self.assertEqual(first["budget_end_epoch"], 1000.0 + 2 * 3600)
        self.assertFalse(first["resumed"])
        again = ledger.load_or_start_run_clock(self.tmp, cfg, now_ts=5000.0)
        self.assertEqual(again["budget_end_epoch"], first["budget_end_epoch"])
        self.assertEqual(again["started_at_epoch"], 1000.0)
        self.assertTrue(again["resumed"])
        self.assertEqual(ledger.run_clock_problems(self.tmp), [])

    def test_gateway_restart_keeps_budget_end(self):
        gateway.post_completion = Stub([pause_gen()])
        gateway.run_gateway(self.cfg(), self.tmp)
        clock1 = json.loads((self.tmp / "run_clock.json").read_text(encoding="utf-8"))
        gateway.post_completion = Stub([pause_gen()])
        gateway.run_gateway(self.cfg(), self.tmp)
        clock2 = json.loads((self.tmp / "run_clock.json").read_text(encoding="utf-8"))
        self.assertEqual(clock1, clock2)
        starts = [r for r in self.records() if r.get("type") == "run_start"]
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[0]["budget_end_epoch"], starts[1]["budget_end_epoch"])
        self.assertFalse(starts[0]["run_clock_resumed"])
        self.assertTrue(starts[1]["run_clock_resumed"])


# ---------------- (d) coherence (D5) + launch guards ----------------

class TestCoherence(LedgerCase):
    def shipped_cfg(self):
        cfg = dict(gateway.DEFAULTS)
        cfg.update(json.loads((SRC / "config.json").read_text(encoding="utf-8")))
        return cfg

    def test_shipped_config_diff_empty_and_launch_ok(self):
        (self.tmp / "OPENING_PROMPT.md").write_text(
            (SRC / "OPENING_PROMPT.md").read_text(encoding="utf-8"), encoding="utf-8")
        cfg = self.shipped_cfg()
        self.assertEqual(ledger.constitution_diff(self.tmp, cfg), [])
        check = ledger.launch_check(self.tmp, cfg)
        self.assertEqual(check["problems"], [])
        self.assertTrue(check["ok"])
        self.assertEqual(check["config_defaults"]["serve_ncmoe_default"], 32)

    def test_corrupted_stated_value_fails_launch(self):
        (self.tmp / "OPENING_PROMPT.md").write_text(
            "Context is finite. When context approaches its limit "
            "(~200K tokens), write handover.md.", encoding="utf-8")
        cfg = self.shipped_cfg()
        diffs = ledger.constitution_diff(self.tmp, cfg)
        self.assertTrue(diffs, "the ~200K lie must diff against the live config")
        self.assertTrue(any(d["key"] == "depth_ceiling_tokens" for d in diffs))
        self.assertFalse(ledger.launch_check(self.tmp, cfg)["ok"])

    def test_stop_file_fails_launch(self):
        (self.tmp / "STOP").write_text("", encoding="utf-8")
        check = ledger.launch_check(self.tmp, self.cfg())
        self.assertFalse(check["ok"])
        self.assertTrue(any("STOP" in p for p in check["problems"]))


# ---------------- (e) archive integrity ----------------

class TestArchiveIntegrity(LedgerCase):
    def test_torn_final_line_quarantined_and_named(self):
        led = EventLedger(self.cfg(), self.tmp)
        led.append("run_start", model="m")
        led.append("generation", raw_text="ok", finish_class="eos", ref="gen-1")
        torn = '{"type": "generation", "raw_text": "cut mid-wri'
        with (self.tmp / "archive" / "events.jsonl").open("a", encoding="utf-8") as f:
            f.write(torn)  # no newline: crash mid-append
        led2 = EventLedger(self.cfg(), self.tmp)  # startup pass
        recs = led2.read_all()
        types = [r["type"] for r in recs]
        self.assertIn("run_start", types)  # intact prefix readable
        sidecar = (self.tmp / "archive" / "events.quarantine.jsonl").read_text(encoding="utf-8")
        self.assertIn("cut mid-wri", sidecar)  # torn line preserved
        recon = [r for r in recs if r.get("type") == "reconciliation"]
        self.assertEqual(len(recon), 1)
        self.assertIn(torn, recon[0]["quarantined"])  # named in the event
        self.assertIn(torn, recon[0]["lost"])

    def test_malformed_mid_log_line_is_fail_stop(self):
        p = self.tmp / "archive" / "events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps({"type": "schema", "version": 2}),
                 json.dumps({"type": "run_start", "model": "m"}),
                 "THIS IS NOT JSON",
                 json.dumps({"type": "run_end", "reason": "run_end"})]
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaises(LedgerError):
            EventLedger(self.cfg(), self.tmp)

    def test_unknown_schema_version_is_fail_stop(self):
        p = self.tmp / "archive" / "events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"type": "schema", "version": 99}) + "\n",
                     encoding="utf-8")
        with self.assertRaises(LedgerError):
            EventLedger(self.cfg(), self.tmp)

    def test_missing_schema_header_is_fail_stop(self):
        p = self.tmp / "archive" / "events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"type": "run_start", "model": "m"}) + "\n",
                     encoding="utf-8")
        with self.assertRaises(LedgerError):
            EventLedger(self.cfg(), self.tmp)


# ---------------- (f) side-effect journal ----------------

class TestSideEffectJournal(LedgerCase):
    def test_intent_written_before_dispatch_and_linked(self):
        gateway.post_completion = Stub([
            action_gen("write_file", {"path": "proof.txt"}, body="hello"),
            pause_gen()])
        rc = gateway.run_gateway(self.cfg(), self.tmp)
        self.assertEqual(rc, 0)
        recs = self.records()
        intents = [r for r in self.of_type(recs, "intent")
                   if r.get("tool") == "write_file"]
        self.assertEqual(len(intents), 1)
        self.assertEqual(intents[0]["tool"], "write_file")
        self.assertEqual(intents[0]["idempotency_class"], "repeat_safe")
        idx_intent = recs.index(intents[0])
        executed = [r for r in self.of_type(recs, "executed")
                    if r.get("intent_ref") == intents[0]["intent_ref"]]
        self.assertEqual(len(executed), 1)
        self.assertLess(idx_intent, recs.index(executed[0]))
        # resolved intent -> no outcome_unknown
        self.assertEqual(self.of_type(recs, "outcome_unknown"), [])

    def test_unresolved_intent_exactly_one_outcome_unknown_and_context_states_it(self):
        led = EventLedger(self.cfg(), self.tmp)
        led.append("intent", tool="shell", args={"command": "make thing"},
                   idempotency_class="non_idempotent", intent_ref="gen-1-intent",
                   generation_ref="gen-1")
        new = ledger.recover_unresolved_intents(led)
        self.assertEqual(new, ["gen-1-intent"])
        again = ledger.recover_unresolved_intents(led)
        self.assertEqual(again, [])  # exactly one, ever
        recs = led.read_all()
        self.assertEqual(len([r for r in recs if r.get("type") == "outcome_unknown"]), 1)
        compiled = compiler.compile_context(self.tmp, self.cfg(), events=recs,
                                            ledger=led, emit=False)
        self.assertIn("outcome_unknown", compiled.text)
        self.assertIn("may or may not have taken effect", compiled.text)
        state = compiler.structured_state(recs)
        self.assertEqual(len(state["outcome_unknown"]), 1)

    def test_gateway_recovery_scan_on_restart(self):
        led = EventLedger(self.cfg(), self.tmp)
        led.append("intent", tool="shell", args={"command": "make thing"},
                   idempotency_class="non_idempotent", intent_ref="gen-9-intent",
                   generation_ref="gen-9")
        gateway.post_completion = Stub([pause_gen()])
        rc = gateway.run_gateway(self.cfg(), self.tmp)
        self.assertEqual(rc, 0)
        recs = self.records()
        self.assertEqual(len(self.of_type(recs, "outcome_unknown")), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
