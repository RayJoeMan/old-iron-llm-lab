#!/usr/bin/env python3
"""Gate tests for Step 2's context compiler (compiler.py), per plan §4.

Prongs: (a) determinism + unlogged-origin diff, (b) payload by
construction, (c) atomicity + reconciliation, (d) completeness checker,
(e) provenance / quarantine / unlogged-origin. Plus tokenizer units,
fact-identity machinery, payload fit, memory budget, and the gateway
integration test (compiler as context builder; resets only after a
checkpoint_promoted event).

Run: python3 test_compiler.py   (stdlib only, no server needed)
"""
import importlib.util, json, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop  # gateway/events/compiler share THIS loop instance
import compiler
import gateway
from events import EventLedger

FACT_TEXT = ("The staging server is named fortress-staging and its queue "
             "drains every fifteen minutes without exception.")


class CompilerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="compiler-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.", encoding="utf-8")
        (self.tmp / "memory").mkdir(exist_ok=True)
        self._real_home, self._real_post = loop.HOME, gateway.post_completion
        loop.HOME = self.tmp

    def tearDown(self):
        loop.HOME, gateway.post_completion = self._real_home, self._real_post

    def cfg(self, **over):
        cfg = dict(compiler.DEFAULTS)
        cfg.update({"server_url": "http://127.0.0.1:9", "wall_clock_budget_hours": 1,
                    "max_iterations": 50, "error_backoff_base_seconds": 0,
                    "error_backoff_max_seconds": 0, "episode_limit": 6})
        cfg.update(over)
        return cfg

    def ledger(self, **over):
        return EventLedger(self.cfg(**over), self.tmp)

    def records(self):
        p = self.tmp / "archive" / "events.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]

    def of_type(self, recs, t):
        return [r for r in recs if r.get("type") == t]

    def logged_memory_file(self, name="notes.md", text=FACT_TEXT, led=None):
        """Write a memory file whose payload IS in the ledger (logged)."""
        led = led or self.ledger()
        led.append("result", tool="memory_write", text=text, result_ref="gen-1-result")
        (self.tmp / "memory" / name).write_text(text, encoding="utf-8")
        return led


# ---------------- (a) determinism ----------------

class TestDeterminism(CompilerCase):
    def test_same_six_inputs_byte_identical_twice(self):
        led = self.logged_memory_file()
        led.append("executed", tool="clock", result_ref="gen-1-result", duration_ms=1)
        events = led.read_all()
        tok = compiler.OfflineEstimatorTokenizer()
        c1 = compiler.compile_context(self.tmp, self.cfg(), tok, events=events, emit=False)
        c2 = compiler.compile_context(self.tmp, self.cfg(), tok, events=events, emit=False)
        self.assertEqual(c1.text, c2.text)
        self.assertEqual(c1.prompt_hash, c2.prompt_hash)
        self.assertEqual(c1.prompt_hash, compiler.sha256_text(c1.text))

    def test_compile_emits_context_compiled_with_hash_and_components(self):
        led = self.logged_memory_file()
        events = led.read_all()
        c = compiler.compile_context(self.tmp, self.cfg(),
                                     compiler.OfflineEstimatorTokenizer(),
                                     events=events, ledger=led)
        recs = self.of_type(self.records(), "context_compiled")
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual(r["prompt_hash"], c.prompt_hash)
        self.assertEqual(r["payload_tokens"], c.payload_tokens)
        for comp in ("constitution", "structured_state", "memory", "tool_results", "archive_tail"):
            self.assertIn(comp, r["components"])
        # v3: the event carries exact-accounting fields; the retired
        # threshold/ceiling fields are gone (depth ceiling retired,
        # BUDGET.md Phase 0-C).
        self.assertEqual(r["whole_tokens"], c.payload_tokens)
        self.assertIn("render_budget", r)
        self.assertIn("residual", r)
        self.assertNotIn("ceiling", r)

    def test_changed_store_diff_is_exactly_the_unlogged_tagging(self):
        led = self.logged_memory_file()
        events = led.read_all()
        tok = compiler.OfflineEstimatorTokenizer()
        before = compiler.compile_context(self.tmp, self.cfg(), tok, events=events, emit=False)
        self.assertIn("provenance=agent-hypothesis", before.text)
        # Same log; the store file's content changes by an unlogged path.
        changed = FACT_TEXT + " A later unlogged sentence was appended here."
        (self.tmp / "memory" / "notes.md").write_text(changed, encoding="utf-8")
        after = compiler.compile_context(self.tmp, self.cfg(), tok, events=events, emit=False)
        self.assertNotEqual(before.text, after.text)
        self.assertIn("provenance=unlogged-origin", after.text)
        # Every differing line belongs to the changed file's block, and the
        # only provenance change in the whole context is that tagging.
        b_lines, a_lines = before.text.splitlines(), after.text.splitlines()
        self.assertEqual(len(b_lines), len(a_lines))
        diffs = [(b, a) for b, a in zip(b_lines, a_lines) if b != a]
        self.assertTrue(diffs)
        for b, a in diffs:
            self.assertTrue("notes.md" in a or "notes.md" in b or
                            FACT_TEXT[:30] in a or FACT_TEXT[:30] in b or
                            "unlogged" in a or "agent-hypothesis" in b,
                            f"unexpected diff outside the changed block: {b!r} -> {a!r}")
        prov_before = [l for l in b_lines if "provenance=" in l]
        prov_after = [l for l in a_lines if "provenance=" in l]
        self.assertEqual(len(prov_before), len(prov_after))
        changed_prov = [(b, a) for b, a in zip(prov_before, prov_after) if b != a]
        self.assertEqual(len(changed_prov), 1)
        self.assertIn("unlogged-origin", changed_prov[0][1])

    def test_append_stable_later_events_only_append(self):
        led = self.logged_memory_file()
        events = led.read_all()
        tok = compiler.OfflineEstimatorTokenizer()
        c1 = compiler.compile_context(self.tmp, self.cfg(), tok, events=events, emit=False)
        more = events + [
            {"type": "executed", "tool": "clock", "result_ref": "gen-2-result"},
            {"type": "result", "tool": "clock", "text": "noon", "result_ref": "gen-2-result"},
        ]
        c2 = compiler.compile_context(self.tmp, self.cfg(), tok, events=more, emit=False)
        self.assertTrue(c2.text.startswith(c1.text),
                        "later events rewrote earlier segments (not append-stable)")
        self.assertGreater(len(c2.text), len(c1.text))


# ---------------- (b) payload ----------------

class TestPayload(CompilerCase):
    def test_measured_payload_within_budget_threshold_by_construction(self):
        led = self.logged_memory_file()
        events = led.read_all()
        m = compiler.measure_restore_payload(self.tmp, self.cfg(),
                                             compiler.OfflineEstimatorTokenizer(),
                                             events=events)
        self.assertLessEqual(m["payload_tokens"], m["restore_budget_tokens"],
                             f"payload {m['payload_tokens']} over restore budget "
                             f"{m['restore_budget_tokens']} (25% of 16384)")
        # threshold == payload + allowance, asserted — by construction
        self.assertEqual(m["threshold"], m["payload_tokens"] + m["work_allowance_tokens"])
        self.assertEqual(m["work_allowance_tokens"], 4000)
        for comp in ("constitution", "structured_state", "memory", "tool_results", "archive_tail"):
            self.assertIn(comp, m["components"])
        self.assertEqual(sum(m["components"].values()), m["payload_tokens"])

    def test_config_leaving_no_work_allowance_rejected_before_launch(self):
        with self.assertRaises(compiler.PayloadError) as cm:
            compiler.measure_restore_payload(
                self.tmp, self.cfg(work_allowance_tokens=10 ** 9),
                compiler.OfflineEstimatorTokenizer(), events=[])
        self.assertIn("no work allowance", str(cm.exception))

    def test_fit_test_on_rendered_request(self):
        cfg = self.cfg()
        self.assertEqual(compiler.assert_fit(1000, cfg), 1000 + 2048)
        with self.assertRaises(compiler.PayloadError):
            compiler.assert_fit(16000, cfg)  # 16000 + 2048 reserved output > 16384 window


# ---------------- (c) atomicity + reconciliation ----------------

class TestAtomicity(CompilerCase):
    def _promote_good(self, led):
        cid = compiler.request_checkpoint(self.tmp, self.cfg(), led, ["summary"])
        compiler.stage_part(self.tmp, cid, "part-1", "the good checkpoint body")
        self.assertTrue(compiler.promote_checkpoint(self.tmp, self.cfg(), led, cid))
        return cid

    def test_kill_mid_promotion_last_good_intact(self):
        led = self.ledger()
        good = self._promote_good(led)
        cid2 = compiler.request_checkpoint(self.tmp, self.cfg(), led, ["summary"])
        compiler.stage_part(self.tmp, cid2, "part-1", "the doomed checkpoint body")
        def boom(point):
            if point == "after_temp_write":
                raise RuntimeError("simulated kill mid-promotion")
        with self.assertRaises(RuntimeError):
            compiler.promote_checkpoint(self.tmp, self.cfg(), led, cid2, crash_hook=boom)
        self.assertFalse((self.tmp / "checkpoints" / "promoted" / f"{cid2}.json").exists())
        intact = compiler.load_checkpoint(self.tmp, good)
        self.assertEqual(intact["parts"]["part-1"], "the good checkpoint body")
        self.assertEqual(compiler.last_confirmed_checkpoint(led.read_all()), good)

    def test_kill_between_write_and_ledger_flush_suspect_quarantined(self):
        led = self.ledger()
        good = self._promote_good(led)
        cid2 = compiler.request_checkpoint(self.tmp, self.cfg(), led, ["summary"])
        compiler.stage_part(self.tmp, cid2, "part-1", "promoted but never ledger-confirmed")
        def boom(point):
            if point == "after_rename_before_ledger":
                raise RuntimeError("simulated kill between promotion write and ledger flush")
        with self.assertRaises(RuntimeError):
            compiler.promote_checkpoint(self.tmp, self.cfg(), led, cid2, crash_hook=boom)
        # the file landed; the ledger never confirmed it
        self.assertTrue((self.tmp / "checkpoints" / "promoted" / f"{cid2}.json").exists())
        self.assertEqual(compiler.last_confirmed_checkpoint(led.read_all()), good)
        result = compiler.reconcile(self.tmp, self.cfg(), led)
        self.assertIn(cid2, result["quarantined"])
        self.assertEqual(result["resumed_from"], good)
        self.assertIn(cid2, result["lost"])
        # quarantined = preserved, labelled — not deleted
        self.assertTrue((self.tmp / "checkpoints" / "quarantine" / f"{cid2}.json").exists())
        recs = self.of_type(self.records(), "reconciliation")
        self.assertEqual(len(recs), 1)
        self.assertIn(cid2, recs[0]["quarantined"])
        self.assertEqual(recs[0]["resumed_from"], good)
        self.assertIn(cid2, recs[0]["lost"])


# ---------------- (d) completeness ----------------

class TestCompleteness(CompilerCase):
    def test_parts_1_to_47_shape_missing_part_fails_and_blocks(self):
        led = self.ledger()
        names = [f"section {i}" for i in range(1, 48)]  # parts 1..47 declared
        cid = compiler.request_checkpoint(self.tmp, self.cfg(), led, names)
        for i in range(1, 47):  # part-47 never staged — the Dec 26 loss shape
            compiler.stage_part(self.tmp, cid, f"part-{i}", f"content of part {i}")
        ok, missing = compiler.verify_checkpoint(self.tmp, cid)
        self.assertFalse(ok)
        self.assertIn("part-47", missing)
        self.assertFalse(compiler.promote_checkpoint(self.tmp, self.cfg(), led, cid))
        self.assertFalse(self.of_type(self.records(), "checkpoint_promoted"))
        self.assertIsNone(compiler.load_checkpoint(self.tmp, cid))

    def test_broken_id_sequence_fails(self):
        led = self.ledger()
        cid = compiler.request_checkpoint(self.tmp, self.cfg(), led, ["a", "b", "c"])
        skel_p = self.tmp / "checkpoints" / "staging" / cid / "skeleton.json"
        skel = json.loads(skel_p.read_text(encoding="utf-8"))
        skel["parts"][1]["id"] = "part-9"  # sequence broken
        skel_p.write_text(json.dumps(skel), encoding="utf-8")
        ok, missing = compiler.verify_checkpoint(self.tmp, cid)
        self.assertFalse(ok)
        self.assertIn("id-sequence", missing)

    def test_empty_part_fails_and_complete_checkpoint_promotes(self):
        led = self.ledger()
        cid = compiler.request_checkpoint(self.tmp, self.cfg(), led, ["a", "b"])
        compiler.stage_part(self.tmp, cid, "part-1", "real content")
        compiler.stage_part(self.tmp, cid, "part-2", "   ")
        ok, missing = compiler.verify_checkpoint(self.tmp, cid)
        self.assertFalse(ok); self.assertIn("part-2", missing)
        compiler.stage_part(self.tmp, cid, "part-2", "now non-empty")
        self.assertTrue(compiler.promote_checkpoint(self.tmp, self.cfg(), led, cid))
        self.assertEqual(len(self.of_type(self.records(), "checkpoint_promoted")), 1)

    def test_fallback_after_allowance_and_fallback_rate(self):
        led = self.ledger()
        bad = {"summary": ""}  # staged but empty -> never verifies
        cid, used_fallback = compiler.ensure_checkpoint(
            self.tmp, self.cfg(), led, "agent failed to hand over",
            attempts=[bad, bad, bad])
        self.assertTrue(used_fallback)
        self.assertIsNotNone(cid)
        stats = compiler.compiler_stats(self.tmp, self.cfg(), led)
        self.assertEqual(stats["checkpoints_promoted"], 1)
        self.assertEqual(stats["checkpoint_fallbacks"], 1)
        self.assertEqual(stats["fallback_rate"], 1.0)
        loaded = compiler.load_checkpoint(self.tmp, cid)
        self.assertEqual(loaded["author"], "loop")


# ---------------- (e) provenance ----------------

class TestProvenance(CompilerCase):
    def test_quarantined_fact_does_not_render(self):
        led = self.logged_memory_file()
        facts = compiler.scan_facts(self.tmp, led.read_all())
        self.assertEqual(len(facts), 1)
        compiler.quarantine_fact(self.tmp, self.cfg(), led, facts[0]["fact_id"], "test quarantine")
        c = compiler.compile_context(self.tmp, self.cfg(),
                                     compiler.OfflineEstimatorTokenizer(),
                                     events=led.read_all(), emit=False)
        self.assertNotIn(FACT_TEXT, c.text)

    def test_agent_hypothesis_fact_renders_with_its_tag(self):
        led = self.logged_memory_file()
        c = compiler.compile_context(self.tmp, self.cfg(),
                                     compiler.OfflineEstimatorTokenizer(),
                                     events=led.read_all(), emit=False)
        self.assertIn(FACT_TEXT, c.text)
        self.assertIn("[agent]", c.text)
        self.assertIn("provenance=agent-hypothesis", c.text)

    def test_planted_unlogged_file_tagged_unlogged_origin(self):
        led = self.ledger()
        (self.tmp / "memory" / "planted.md").write_text(
            "Planted by a shell redirect, never logged anywhere.", encoding="utf-8")
        c = compiler.compile_context(self.tmp, self.cfg(),
                                     compiler.OfflineEstimatorTokenizer(),
                                     events=led.read_all(), emit=False)
        self.assertIn("Planted by a shell redirect", c.text)
        self.assertIn("provenance=unlogged-origin", c.text)


# ---------------- fact identity ----------------

class TestFactIdentity(CompilerCase):
    def test_created_revised_used_mechanical(self):
        led = self.logged_memory_file()
        prev = compiler.scan_facts(self.tmp, led.read_all())
        revised = FACT_TEXT.replace("fifteen", "twenty")
        (self.tmp / "memory" / "notes.md").write_text(revised, encoding="utf-8")
        led.append("result", tool="memory_write", text=revised, result_ref="gen-2-result")
        new = compiler.scan_facts(self.tmp, led.read_all())
        # an action citing a >=40-char verbatim span of the revised text
        action = {"tool": "write_file", "path": "out.md",
                  "content": "quoting: " + revised[10:70]}
        evts = compiler.detect_fact_events(prev, new, [action], self.cfg())
        kinds = [e["kind"] for e in evts]
        self.assertIn("revised", kinds)
        self.assertIn("used", kinds)
        # a short, unrelated action does NOT register use
        evts2 = compiler.detect_fact_events(prev, new, [{"tool": "clock"}], self.cfg())
        self.assertNotIn("used", [e["kind"] for e in evts2])
        self.assertEqual(compiler.FACT_SPAN_THRESHOLD_CHARS, 40)

    def test_memory_budget_omission_is_named_not_silent(self):
        led = self.logged_memory_file()
        (self.tmp / "memory" / "extra.md").write_text("x " * 400, encoding="utf-8")
        led.append("result", tool="memory_write", text="x " * 400, result_ref="gen-9-result")
        text, included, omitted = compiler.memory_projection(
            self.tmp, self.cfg(memory_token_budget=60),
            compiler.OfflineEstimatorTokenizer(), led.read_all())
        self.assertTrue(omitted, "over-budget memory content must be named, not dropped silently")
        self.assertLess(len(included), 2)


# ---------------- tokenizers ----------------

class TestTokenizers(CompilerCase):
    def test_offline_estimator_deterministic_and_identified(self):
        t = compiler.OfflineEstimatorTokenizer()
        self.assertEqual(t.identity, "offline-estimator-v1")
        self.assertEqual(t.count("hello world, this is a test"), t.count("hello world, this is a test"))
        self.assertGreater(t.count("hello world, this is a test"), 0)

    def test_chars4_prints_the_correction(self):
        t = compiler.Chars4Tokenizer()
        s = t.usage_string("a" * 400)
        self.assertIn("1.7", s)
        self.assertIn("correction", s)
        self.assertEqual(t.count("a" * 400), 170)  # ceil(100 * 1.7)

    def test_server_tokenizer_against_stub_http_handler(self):
        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                toks = list(range(max(1, len(body.get("content", "")) // 4)))
                out = json.dumps({"tokens": toks}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            tok = compiler.ServerTokenizer(f"http://127.0.0.1:{srv.server_address[1]}")
            self.assertFalse(tok.exercised_on_real_server)  # stub only, this phase
            self.assertEqual(tok.count("a" * 40), 10)
        finally:
            srv.shutdown()

    def test_server_governs_on_disagreement_and_it_is_logged(self):
        class FakeTok:
            def __init__(self, identity, n):
                self.identity, self._n = identity, n
            def count(self, text):
                return self._n
        led = self.ledger()
        n, disagreed = compiler.compare_tokenizer_counts(
            FakeTok("server-tokenize:stub", 1000), FakeTok("offline-estimator-v1", 100),
            "text", self.cfg(), ledger=led)
        self.assertEqual(n, 1000)  # server governs
        self.assertTrue(disagreed)
        self.assertEqual(len(self.of_type(self.records(), "tokenizer_disagreement")), 1)


# ---------------- gateway integration ----------------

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


class TestGatewayIntegration(CompilerCase):
    def run_script(self, script, **cfgover):
        payloads = []
        script = list(script)
        def stub(cfg, payload):
            payloads.append(payload)
            return script.pop(0) if script else action_gen("pause", {"minutes": 9999})
        gateway.post_completion = stub
        cfg = self.cfg(**cfgover)
        rc = gateway.run_gateway(cfg, self.tmp)
        return rc, payloads

    def test_stub_run_with_compiler_as_context_builder(self):
        rc, payloads = self.run_script([
            action_gen("write_file", {"path": "proof.txt"}, body="ok"),
            action_gen("pause", {"minutes": 9999})])
        self.assertEqual(rc, 0)
        self.assertEqual((self.tmp / "proof.txt").read_text(encoding="utf-8"), "ok")
        recs = self.records()
        compiled = self.of_type(recs, "context_compiled")
        self.assertTrue(compiled, "compiler never emitted context_compiled during the run")
        self.assertIn("compiler", payloads[0]["prompt"])  # compiled context reached the model

    def test_reset_occurs_only_after_checkpoint_promoted(self):
        # v3 rewrite: depth_ceiling_tokens is retired; the intervention
        # trigger is now depth over the RENDER BUDGET. Driven directly
        # at the intervention hook (the ordering property under test --
        # no reset before a checkpoint_promoted exists -- is unchanged).
        led = self.ledger()
        history = [("user", "x" * 400)] * 6
        cfg = self.cfg(render_budget_tokens=10)  # any real depth is over
        out = gateway.maybe_context_intervention(
            cfg, self.tmp, led, history, "prompt " * 100, ["some failure"])
        self.assertLess(len(out), len(history))
        recs = self.records()
        types = [r["type"] for r in recs]
        self.assertIn("checkpoint_promoted", types)
        self.assertIn("context_intervention", types)
        self.assertLess(types.index("checkpoint_promoted"), types.index("context_intervention"),
                        "a reset/intervention happened before any checkpoint_promoted")

    def test_no_signal_no_intervention_no_promotion(self):
        led = self.ledger()
        history = [("user", "a"), ("user", "b"), ("user", "c"),
                   ("user", "d"), ("user", "e"), ("user", "f")]
        out = gateway.maybe_context_intervention(self.cfg(), self.tmp, led, history,
                                                 "short prompt", ["some failure"])
        self.assertEqual(out, history)
        self.assertFalse(self.of_type(self.records(), "checkpoint_promoted"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
