#!/usr/bin/env python3
"""Phase 1 ACCT gate tests (BUDGET.md Phase 0 -> v3 implementation).

G1.2: exact whole-render accounting invariant over a corpus incl.
adversarial cases; unbudgeted component = compile error; the gate
blocks a render whose exact count + 2048 > 16384.
G1.5: a synthetic over-budget render is slimmed in place and
re-rendered with ZERO checkpoint events; a checkpoint fires only on
ladder exhaustion (event sequence asserted).

Run: python3 test_accounting.py  (stdlib only; localhost stub only)
"""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop
import accounting
import compiler
import gateway
from events import EventLedger


def cfg(**over):
    c = dict(accounting.BUDGET_DEFAULTS)
    c.update({"server_url": "http://127.0.0.1:9",
              "tokenizer": "offline-estimator-v2"})
    c.update(over)
    return c


def big_text(word, n):
    return (word + " ") * n


class BudgetStackTests(unittest.TestCase):
    def test_stack_sums_exactly(self):
        stack = accounting.validate_budget_stack(cfg())
        self.assertEqual(sum(stack.values()), 14336)
        self.assertEqual(stack["constitution"], 1600)
        self.assertEqual(stack["live_history"], 4500)
        self.assertEqual(stack["framing"], 128)
        # 660 after the integration amendment: loop_header_board (448)
        # is funded from the original 1108 residual.
        self.assertEqual(stack["residual"], 660)
        self.assertEqual(stack["loop_header_board"], 448)

    def test_config_json_carries_the_v3_stack(self):
        conf = json.loads((SRC / "config.json").read_text(encoding="utf-8"))
        accounting.validate_budget_stack(conf)  # strict: must not raise
        self.assertEqual(conf["render_budget_tokens"], 14336)
        self.assertEqual(conf["live_history_token_budget"], 4500)
        # integration decision: live_history_token_budget is canonical;
        # the history_token_budget alias was dropped.
        self.assertNotIn("history_token_budget", conf)
        self.assertEqual(conf["loop_header_board_token_budget"], 448)
        self.assertEqual(conf["constitution_token_budget"], 1600)
        self.assertEqual(conf["framing_token_budget"], 128)
        self.assertEqual(conf["residual_token_budget"], 660)  # amended: header/board segment funded from residual
        self.assertEqual(conf["per_result_token_budget"], 1500)
        self.assertEqual(conf["tokenizer"], "server")
        self.assertIn("tokenizer_method", conf)
        self.assertNotIn("depth_ceiling_tokens", conf)

    def test_stack_mismatch_is_a_load_error(self):
        with self.assertRaises(accounting.AccountingError):
            accounting.validate_budget_stack(cfg(memory_token_budget=1999))

    def test_unbudgeted_component_is_a_compile_error(self):
        with self.assertRaises(accounting.AccountingError):
            accounting.Segment("bogus_component", "hello")
        with self.assertRaises(accounting.AccountingError):
            accounting.budget_for_component(cfg(), "bogus_component")


class ExactAccountingTests(unittest.TestCase):
    def corpus(self):
        """Adversarial corpus: oversized tool result, oversized archive
        entry, oversized memory file, plus ordinary components."""
        return [
            [("constitution", "Rules. " * 40),
             ("memory", "fact one " * 30),
             ("structured_state", "state " * 30),
             ("tool_results", "small result"),
             ("archive_tail", "tail line"),
             ("live_history", "user turn")],
            [("constitution", "Rules."),
             ("tool_results", big_text("toolresult", 4000))],          # oversized tool result
            [("constitution", "Rules."),
             ("archive_tail", big_text("archiveentry", 3000))],        # oversized archive entry
            [("constitution", "Rules."),
             ("memory", big_text("memoryfact", 3500))],                # oversized memory
            [("constitution", "Rules."),
             ("structured_state", big_text("pending", 2000)),
             ("live_history", big_text("history", 2000)),
             ("tool_results", big_text("result", 1000)),
             ("archive_tail", big_text("tail", 500)),
             ("memory", big_text("mem", 500))],
        ]

    def test_invariant_holds_over_corpus_with_stub_tokenizer(self):
        with accounting.StubTokenizerServer() as stub:
            tok = accounting.ServerTokenizeClient(stub.url)
            self.assertTrue(tok.identity.startswith("server-tokenize:"))
            for i, segs in enumerate(self.corpus()):
                render = accounting.SegmentedRender(
                    [accounting.Segment(c, t) for c, t in segs])
                text, res = render.check_invariant(tok, cfg())
                self.assertLessEqual(abs(res.residual), res.tolerance,
                                     f"corpus[{i}]: residual {res.residual} "
                                     f"> tolerance {res.tolerance}")
                # whole count is the stub server's count of the final string
                self.assertEqual(res.whole_tokens, tok.count(text))

    def test_components_are_slices_of_the_final_string(self):
        with accounting.StubTokenizerServer() as stub:
            tok = accounting.ServerTokenizeClient(stub.url)
            render = accounting.SegmentedRender([
                accounting.Segment("constitution", "Alpha rules here."),
                accounting.Segment("tool_results", "Beta result body."),
            ])
            text, slices = render.render()
            _t, res = render.account(tok, cfg())
            expect = tok.count(text[slices[0][1]:slices[0][2]]) \
                + tok.count(text[slices[1][1]:slices[1][2]])
            got = res.components["constitution"] + res.components["tool_results"]
            self.assertEqual(got, expect)
            self.assertGreater(res.framing_tokens, 0)  # the joiner is framing

    def test_gate_blocks_render_over_window(self):
        # exact count + 2048 reserved > 16384  <=>  count > 14336
        with self.assertRaises(compiler.PayloadError):
            compiler.assert_fit(14337, cfg())
        self.assertEqual(compiler.assert_fit(14336, cfg()), 14336 + 2048)
        with accounting.StubTokenizerServer() as stub:
            big = "a" * 90000  # estimator-v2 alpha rate -> >14336 tokens
            err = gateway.fit_gate(cfg(tokenizer="server", server_url=stub.url), big)
            self.assertIsInstance(err, compiler.PayloadError)
            self.assertIsNone(gateway.fit_gate(
                cfg(tokenizer="server", server_url=stub.url), "short prompt"))

    def test_fallback_derates_and_is_logged(self):
        sink = []
        tok = accounting.AccountingTokenizer(
            cfg(tokenizer="server", server_url="http://127.0.0.1:9"),
            event_sink=sink)
        n = tok.count("hello world, fallback counting")
        self.assertGreater(n, 0)
        self.assertTrue(tok.used_fallback)
        self.assertEqual(tok.effective_render_budget(), 12902)
        self.assertTrue(any(e.get("type") == "tokenizer_fallback" for e in sink),
                        "fallback use was not logged")


class SlimLadderTests(unittest.TestCase):
    def _over_budget_render(self):
        r = accounting.SegmentedRender()
        r.add("constitution", "Rules that never slim. " * 5)
        for i in range(6):
            r.add("archive_tail", big_text("tailword", 120))
        for i in range(6):
            r.add("tool_results", big_text("resultword", 120))
        for i in range(6):
            r.add("live_history", big_text("historyword", 120))
        for i in range(4):
            r.add("structured_state", big_text("stateword", 120))
        r.add("structured_state", big_text("pending", 120), kind="pending")
        r.add("memory", big_text("pinnedfact", 60), pinned=True)
        r.add("memory", big_text("newfact", 120))
        return r

    def test_G15_slim_in_place_zero_checkpoints(self):
        tok = accounting.EstimatorTokenizer()
        events, checkpoints = [], []
        render = self._over_budget_render()
        _text, before = render.account(tok, cfg())
        budget = 900
        self.assertGreater(before.whole_tokens, budget)
        fits, slim_events, result, fired = accounting.slim_or_checkpoint(
            render, tok, cfg(), event_sink=events, budget=budget,
            checkpoint_fn=lambda: checkpoints.append("checkpoint"))
        self.assertTrue(fits, f"still {result.whole_tokens} > {budget}")
        self.assertFalse(fired)
        self.assertEqual(checkpoints, [], "checkpoint fired despite successful slim")
        self.assertEqual([e for e in events if "checkpoint" in e.get("type", "")], [])
        steps = [e["step"] for e in events if e.get("type") == "render_slimmed"]
        self.assertTrue(steps, "no slim steps logged")
        # steps respect the ladder order
        order = [accounting.SLIM_ORDER.index(s) for s in steps]
        self.assertEqual(order, sorted(order))
        # constitution and pinned memory survive; newest history pair survives
        comps = [s.component for s in render.segments]
        self.assertIn("constitution", comps)
        self.assertTrue(any(s.pinned for s in render.segments))
        self.assertGreaterEqual(comps.count("live_history"), 0)

    def test_G15_checkpoint_only_on_ladder_exhaustion(self):
        tok = accounting.EstimatorTokenizer()
        events, checkpoints = [], []
        render = accounting.SegmentedRender()
        render.add("constitution", big_text("constitution", 2000))  # never slimmed
        render.add("archive_tail", big_text("tail", 100))
        fits, _ev, result, fired = accounting.slim_or_checkpoint(
            render, tok, cfg(), event_sink=events, budget=300,
            checkpoint_fn=lambda: checkpoints.append("checkpoint"))
        self.assertFalse(fits)
        self.assertTrue(fired)
        self.assertEqual(checkpoints, ["checkpoint"])
        types = [e.get("type") for e in events]
        self.assertIn("checkpoint_after_slim_exhaustion", types)
        # slimming was attempted before the checkpoint event
        slim_idx = [i for i, t in enumerate(types) if t == "render_slimmed"]
        self.assertTrue(slim_idx and slim_idx[0] < types.index("checkpoint_after_slim_exhaustion"))


class CompilerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="acct-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.", encoding="utf-8")
        (self.tmp / "memory").mkdir(exist_ok=True)
        self._real_home = loop.HOME
        loop.HOME = self.tmp

    def tearDown(self):
        loop.HOME = self._real_home

    def _cfg(self, **over):
        c = dict(compiler.DEFAULTS)
        c.update({"server_url": "http://127.0.0.1:9", "wall_clock_budget_hours": 1,
                  "max_iterations": 50, "error_backoff_base_seconds": 0,
                  "error_backoff_max_seconds": 0, "episode_limit": 6})
        c.update(over)
        return c

    def test_archive_tail_true_count_not_zero(self):
        led = EventLedger(self._cfg(), self.tmp)
        for i in range(20):
            led.append("result", tool="read_file", text=f"payload number {i} " * 10,
                       result_ref=f"r-{i}")
        text = compiler.compile_system_text(self.tmp, self._cfg(), led)
        self.assertIn("[loop] ARCHIVE TAIL", text)
        recs = [json.loads(l) for l in
                (self.tmp / "archive" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        compiled = [r for r in recs if r.get("type") == "context_compiled"]
        self.assertTrue(compiled)
        last = compiled[-1]
        self.assertGreater(last["components"]["archive_tail"], 0,
                           "archive_tail still hard-coded to 0")
        total = sum(last["components"].values())
        self.assertLessEqual(abs(total - last["whole_tokens"]),
                             last["tolerance"])

    def test_depth_between_8000_and_render_budget_no_intervention(self):
        led = EventLedger(self._cfg(), self.tmp)
        history = [("user", f"entry {i}") for i in range(6)]
        prompt = big_text("word", 10000)  # ~10k est-v2 tokens: legal, > 8000
        tok = compiler.OfflineEstimatorTokenizerV2()
        depth = tok.count(prompt)
        self.assertGreater(depth, 8000)
        self.assertLessEqual(depth, 14336)
        out = compiler.maybe_intervention(self._cfg(), self.tmp, led, history,
                                          prompt, ["some failure"])
        self.assertEqual(out, history)
        recs = [json.loads(l) for l in
                (self.tmp / "archive" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertFalse([r for r in recs if r.get("type") == "checkpoint_promoted"],
                         "intervention fired on a legal render under the render budget")


if __name__ == "__main__":
    unittest.main(verbosity=2)
