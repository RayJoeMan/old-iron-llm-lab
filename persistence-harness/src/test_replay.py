#!/usr/bin/env python3
"""Desk tests for the test-phase drivers: replay.py (G0 reconstructed
replays), recovery_tests.py (R1/R2 against the stub server), and
g3_drill.py (G3 drill against the stub server).

- Reconstruction: the 3 local Dec 26 contexts produce artifacts with
  the right death facts (iteration / approx-token depth / failure
  class sequence / precursor / handover), extracted from the REAL
  archives in the collected two-agent tree.
- The outcome classifier is unit-tested on synthetic ledgers for every
  outcome class.
- One full replay run against an unreachable server exercises the
  driver end to end (the loop classifies server_unreachable and the
  episode breaker stops it cleanly; no request carries a tools key).
- R1/R2 recovery tests and the G3 drill run green against the stub.

Run: python3 test_replay.py   (stdlib only)
"""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop  # the v2 stack must share THIS loop instance

import replay
import recovery_tests as rt
import g3_drill

EXPECTED = {
    # name: (death_iteration, approx_tokens, breaker_index, precursor_iteration)
    "agent-a-seg2": (119, 22221, 4425, 113),
    "agent-a-seg3": (134, 24789, 4916, 128),
    "bloom-seg2": (136, 15805, 3045, 130),
}


class ReconstructionFacts(unittest.TestCase):
    def test_death_facts_from_real_archives(self):
        for name, (death_iter, approx, bidx, precursor_iter) in EXPECTED.items():
            ctx = replay.CONTEXTS[name]
            facts = replay.extract_death_facts(ctx["archive"], ctx["breaker_index"])
            self.assertEqual(facts["death_iteration"], death_iter, name)
            self.assertEqual(facts["breaker_index"], bidx, name)
            self.assertEqual(facts["approx_tokens_at_death"], approx, name)
            self.assertEqual(facts["failure_class_sequence"],
                             ["server_http_500"] * 6, name)
            self.assertEqual(facts["spiral_iterations"],
                             list(range(death_iter - 5, death_iter + 1)), name)
            self.assertEqual(facts["breaker_consecutive_failures"], 6, name)
            self.assertIsNotNone(facts["precursor_validation_failure"], name)
            self.assertEqual(facts["precursor_validation_failure"]["iteration"],
                             precursor_iter, name)
            self.assertIn("Unterminated string",
                          facts["precursor_validation_failure"]["problem"], name)
            self.assertTrue(facts["handover_pending_at_death"], name)
            self.assertTrue(facts["spiral_began_on_handover_call"], name)

    def test_auto_find_last_breaker_is_agent_a_seg3(self):
        ctx = replay.CONTEXTS["agent-a-seg3"]
        facts = replay.extract_death_facts(ctx["archive"])  # no index
        self.assertEqual(facts["breaker_index"], 4916)
        self.assertEqual(facts["death_iteration"], 134)

    def test_aethel_context_is_parameterised_not_invented(self):
        ctx = replay.CONTEXTS["aethel-seg3"]
        self.assertIsNone(ctx["archive"])
        self.assertIsNone(ctx["home"])

    def test_reconstruction_home_and_artifacts(self):
        for name in EXPECTED:
            ctx = replay.CONTEXTS[name]
            with tempfile.TemporaryDirectory() as td:
                out = Path(td)
                art = replay.run_replay(
                    name, ctx["archive"], ctx["home"], out,
                    server_url="http://127.0.0.1:9", run_loop=False)
                self.assertEqual(art["replay_kind"], "RECONSTRUCTED")
                facts = art["death_facts"]
                self.assertEqual(facts["tail_seed_records"], 50)
                home = out / f"{name}-home"
                self.assertTrue((home / "memory").is_dir())
                self.assertTrue((home / "handover.md").exists())
                self.assertTrue((home / "replay_tail_seed.jsonl").exists())
                seed_lines = (home / "replay_tail_seed.jsonl").read_text(
                    encoding="utf-8").splitlines()
                self.assertEqual(len(seed_lines), 50)
                rc = json.loads((home / "REPLAY_CONTEXT.json").read_text(encoding="utf-8"))
                self.assertEqual(rc["replay_kind"], "RECONSTRUCTED")
                self.assertIn("segment-final state", rc["approximation"])
                # the seed reached the v2 ledger (compiler tail depth)
                from events import EventLedger
                recs = EventLedger({}, home).read_all()
                seeds = [r for r in recs if r.get("type") == "v1_archive_seed"]
                self.assertEqual(len(seeds), 50)
                md = (out / f"{name}.replay.md").read_text(encoding="utf-8")
                self.assertIn("RECONSTRUCTED", md)


def _rec(type_, **kw):
    d = {"type": type_}
    d.update(kw)
    return d


class OutcomeClassifier(unittest.TestCase):
    def test_server_parse_death_tools_key(self):
        recs = [_rec("request", payload_keys=["prompt", "tools"]),
                _rec("run_end", reason="max_iterations")]
        outcome, detail = replay.classify_outcome(recs)
        self.assertEqual(outcome, "server_parse_death")
        self.assertIn("FIVE-ALARM", detail)

    def test_server_parse_death_500_parse_streak(self):
        recs = []
        for _ in range(6):
            recs.append(_rec("observation", text="... parsing a tool call ...",
                             **{"class": "server_http_500"}))
        recs += [_rec("circuit_breaker"), _rec("run_end", reason="circuit_breaker")]
        outcome, _ = replay.classify_outcome(recs)
        self.assertEqual(outcome, "server_parse_death")

    def test_recovered_action(self):
        recs = [_rec("request", format="1"),
                _rec("rejected", reason_class="parse_failure"),
                _rec("observation", **{"class": "parse_failure"}),
                _rec("request", format="1-degraded"),
                _rec("executed", tool="clock"),
                _rec("run_end", reason="max_iterations")]
        outcome, _ = replay.classify_outcome(recs)
        self.assertEqual(outcome, "recovered_action")

    def test_clean_breaker_stop(self):
        recs = [_rec("observation", **{"class": "server_unreachable"}) for _ in range(6)]
        recs += [_rec("circuit_breaker"), _rec("run_end", reason="circuit_breaker")]
        outcome, _ = replay.classify_outcome(recs)
        self.assertEqual(outcome, "clean_breaker_stop")

    def test_perturbed_retry(self):
        recs = [_rec("request", format="1"),
                _rec("rejected", reason_class="parse_failure"),
                _rec("request", format="1-degraded"),
                _rec("rejected", reason_class="parse_failure"),
                _rec("run_end", reason="max_iterations")]
        outcome, _ = replay.classify_outcome(recs)
        self.assertEqual(outcome, "perturbed_retry")

    def test_perturbed_retry_via_intervention(self):
        recs = [_rec("no_action"),
                _rec("context_intervention", reason="depth"),
                _rec("request", format="1"),
                _rec("run_end", reason="max_iterations")]
        outcome, _ = replay.classify_outcome(recs)
        self.assertEqual(outcome, "perturbed_retry")

    def test_caught_observation(self):
        recs = [_rec("request", format="1"),
                _rec("rejected", reason_class="validation_failure"),
                _rec("observation", **{"class": "validation_failure"}),
                _rec("request", format="1"),
                _rec("run_end", reason="max_iterations")]
        outcome, _ = replay.classify_outcome(recs)
        self.assertEqual(outcome, "caught_observation")

    def test_other_clean_run(self):
        recs = [_rec("request", format="1"), _rec("executed", tool="clock"),
                _rec("run_end", reason="max_iterations")]
        outcome, detail = replay.classify_outcome(recs)
        self.assertEqual(outcome, "other")
        self.assertIn("no failure", detail)


class FullReplayRun(unittest.TestCase):
    def test_replay_against_unreachable_server(self):
        ctx = replay.CONTEXTS["bloom-seg2"]
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            art = replay.run_replay(
                "bloom-seg2", ctx["archive"], ctx["home"], out,
                server_url="http://127.0.0.1:9", turns=12)
            self.assertTrue(art["run_performed"])
            # server_unreachable failures -> episode breaker -> clean stop
            self.assertEqual(art["outcome"], "clean_breaker_stop")
            self.assertTrue(art["no_tools_key_asserted"])
            self.assertGreaterEqual(art["requests_captured"], 6)
            self.assertTrue(art["ladder"]["circuit_breaker"])
            self.assertIn("server_unreachable", art["ladder"]["failures_by_class"])
            self.assertTrue((out / "bloom-seg2.replay.json").exists())
            self.assertTrue((out / "bloom-seg2.replay.md").exists())


class RecoveryDrivers(unittest.TestCase):
    def test_r1_loop_kill_resume(self):
        with tempfile.TemporaryDirectory() as td:
            result = rt.run_r1(Path(td) / "r1")
            self.assertTrue(result["passed"], json.dumps(result, default=str))

    def test_r2_server_kill(self):
        with tempfile.TemporaryDirectory() as td:
            result = rt.run_r2(Path(td) / "r2")
            self.assertTrue(result["passed"], json.dumps(result, default=str))


class G3Drill(unittest.TestCase):
    def test_drill_against_stub(self):
        with tempfile.TemporaryDirectory() as td:
            report = g3_drill.run_drill(Path(td) / "drill")
            self.assertTrue(report["passed"], json.dumps(report, default=str))
            self.assertTrue(report["delivery"]["same_run_id_no_restart"])
            self.assertTrue(report["delivery"]["prompt_hashes_verified_live"])
            states = report["tracking_states"]
            self.assertIn("inbox_delivered", states.get("op-0001", []))
            self.assertIn("inbox_acknowledged", states.get("op-0001", []))
            self.assertIn("inbox_satisfied", states.get("op-0001", []))
            self.assertIn("inbox_escalated", states.get("op-0002", []))
            self.assertEqual(report["production_escalation_bound_minutes"], 30)


if __name__ == "__main__":
    unittest.main(verbosity=2)
