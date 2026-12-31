#!/usr/bin/env python3
"""Tests for the Phase 1 fix-reject lane (persistence-harness v3):

  (a) interleaving: cumulative per-signature policy-rejection counts are
      NOT reset by interleaved executed actions -- the policy
      intervention fires at the 6th cumulative rejection of one
      signature despite executed reads between every rejection.
      (Pre-fix code: policy_streak reset to 0 on ANY executed action,
      gateway.py `policy_streak = 0` in the executed branch, so this
      script never reached the limit -- see test docstring evidence in
      the lane report; the assertion on context_intervention fails
      against that code by construction.)
  (b) a successful, non-duplicate write to the same path clears that
      path's signature count (fixation resolved).
  (c) board `rejections` field: present when rejections exist,
      absent/empty otherwise, deterministic, top-3 by count, and the
      board stays <=400 tokens (offline-estimator-v2) on a G1-scale
      synthetic ledger extended with rejected events (rejections are
      trimmed last, so the line survives trimming).
  (d) policy rejections still never advance the EpisodeBreaker.

SYNTHETIC evidence: scripted stub replaces gateway.post_completion,
same pattern as test_gateway.py / test_surface.py. Stdlib only.
Run: python3 test_reject.py
"""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop
import board
import compiler
import gateway
from gateway import EpisodeBreaker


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
        if isinstance(item, Exception):
            raise item
        return item


class RejectCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="reject-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.", encoding="utf-8")
        (self.tmp / "memory").mkdir(exist_ok=True)
        self._real_home, self._real_post = loop.HOME, gateway.post_completion
        loop.HOME = self.tmp

    def tearDown(self):
        loop.HOME, gateway.post_completion = self._real_home, self._real_post

    def cfg(self, **over):
        cfg = dict(gateway.DEFAULTS)
        cfg.update({"server_url": "http://127.0.0.1:9", "wall_clock_budget_hours": 1,
                    "max_iterations": 80, "error_backoff_base_seconds": 0,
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
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]

    def policy_rejections(self, recs):
        return [r for r in recs if r.get("type") == "rejected"
                and r.get("reason_class") == "policy"]


# ---------------- (a) interleaving hole ----------------

class InterleavingTests(RejectCase):
    def test_intervention_fires_at_sixth_cumulative_despite_interleaved_reads(self):
        script = [action_gen("write_file", {"path": "dup.txt"}, body="same")]
        for _ in range(6):
            script.append(action_gen("write_file", {"path": "dup.txt"}, body="same"))
            script.append(action_gen("read_file", {"path": "dup.txt"}))
        script.append(pause_gen())
        rc, stub = self.run_script(script)
        self.assertEqual(rc, 0)
        recs = self.records()
        rej = self.policy_rejections(recs)
        self.assertEqual(len(rej), 6)
        # cumulative counts climb 1..6 and are never reset by the reads
        self.assertEqual([r.get("cumulative_count") for r in rej], [1, 2, 3, 4, 5, 6])
        self.assertEqual([r.get("rejection_count") for r in rej], [1, 2, 3, 4, 5, 6])
        for r in rej:
            self.assertEqual(r.get("signature"), "write_file:dup.txt")
        # the interleaved reads really executed (the pre-fix reset source)
        reads = [r for r in recs if r.get("type") == "executed" and r.get("tool") == "read_file"]
        self.assertEqual(len(reads), 6)
        # exactly one policy intervention, with the standing reason
        iv = [r for r in recs if r.get("type") == "context_intervention"
              and r.get("reason") == "policy_rejection_run"]
        self.assertEqual(len(iv), 1)
        # (d) at run level: no circuit breaker from policy rejections
        self.assertEqual([r for r in recs if r.get("type") == "circuit_breaker"], [])

    def test_other_signature_unaffected_when_one_signature_clears_at_limit(self):
        # 5 rejections of dup.txt, 5 of other.txt, then a 6th of dup.txt:
        # only dup.txt fires/clears; other.txt keeps its cumulative count.
        script = [action_gen("write_file", {"path": "dup.txt"}, body="same"),
                  action_gen("write_file", {"path": "other.txt"}, body="same")]
        for _ in range(5):
            script.append(action_gen("write_file", {"path": "dup.txt"}, body="same"))
            script.append(action_gen("write_file", {"path": "other.txt"}, body="same"))
        script.append(action_gen("write_file", {"path": "dup.txt"}, body="same"))   # dup 6th -> fires
        script.append(action_gen("write_file", {"path": "other.txt"}, body="same")) # other 6th -> fires
        script.append(pause_gen())
        rc, stub = self.run_script(script)
        self.assertEqual(rc, 0)
        recs = self.records()
        rej = self.policy_rejections(recs)
        by_sig = {}
        for r in rej:
            by_sig.setdefault(r.get("signature"), []).append(r.get("cumulative_count"))
        self.assertEqual(by_sig["write_file:dup.txt"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(by_sig["write_file:other.txt"], [1, 2, 3, 4, 5, 6])
        iv = [r for r in recs if r.get("type") == "context_intervention"
              and r.get("reason") == "policy_rejection_run"]
        self.assertEqual(len(iv), 2)


# ---------------- (b) successful different write clears ----------------

class ClearingTests(RejectCase):
    def test_different_content_successful_write_clears_path_count(self):
        script = [action_gen("write_file", {"path": "dup.txt"}, body="same"),
                  action_gen("write_file", {"path": "dup.txt"}, body="same"),
                  action_gen("write_file", {"path": "dup.txt"}, body="same"),
                  action_gen("write_file", {"path": "dup.txt"}, body="same"),
                  action_gen("write_file", {"path": "dup.txt"}, body="different"),
                  action_gen("write_file", {"path": "dup.txt"}, body="different"),
                  action_gen("write_file", {"path": "dup.txt"}, body="different"),
                  pause_gen()]
        rc, stub = self.run_script(script)
        self.assertEqual(rc, 0)
        recs = self.records()
        rej = self.policy_rejections(recs)
        # 3 rejections at counts 1..3, then the count restarts after the
        # successful different-content write to the same path
        self.assertEqual([r.get("cumulative_count") for r in rej], [1, 2, 3, 1, 2])
        iv = [r for r in recs if r.get("type") == "context_intervention"
              and r.get("reason") == "policy_rejection_run"]
        self.assertEqual(iv, [])
        self.assertEqual((self.tmp / "dup.txt").read_text(encoding="utf-8"), "different")

    def test_signature_shape(self):
        self.assertEqual(gateway.rejection_signature("write_file", {"path": "a/b.txt", "content": "x"}),
                         "write_file:a/b.txt")
        s1 = gateway.rejection_signature("shell", {"command": "ls"})
        s2 = gateway.rejection_signature("shell", {"command": "ls"})
        s3 = gateway.rejection_signature("shell", {"command": "pwd"})
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)
        self.assertTrue(s1.startswith("shell:args:"))


# ---------------- (d) breaker never advances ----------------

class BreakerTests(RejectCase):
    def test_note_policy_rejection_is_noop(self):
        b = EpisodeBreaker(limit=3)
        for _ in range(10):
            self.assertEqual(b.note_policy_rejection(), 0)
        self.assertEqual(b.count, 0)


# ---------------- (c) board rejections field ----------------

def board_ledger_with_rejections():
    evts = [{"type": "schema", "version": 2}, {"type": "run_start", "model": "m"},
            {"type": "ticket_event", "ticket_id": "AGNEWS-1", "state": "open"},
            {"type": "executed", "tool": "read_file", "result_ref": "gen-1-result", "duration_ms": 1},
            {"type": "result", "tool": "read_file", "text": "ok", "result_ref": "gen-1-result"}]
    for i in range(5):
        evts.append({"type": "rejected", "tool": "write_file", "reason_class": "policy",
                     "detail": "dup", "generation_ref": f"gen-r{i}",
                     "signature": "write_file:commons/work/dup.jsonl",
                     "cumulative_count": i + 1})
    for i in range(3):
        evts.append({"type": "rejected", "tool": "write_file", "reason_class": "policy",
                     "detail": "dup", "generation_ref": f"gen-s{i}",
                     "signature": "write_file:commons/work/other.jsonl",
                     "cumulative_count": i + 1})
    evts.append({"type": "rejected", "tool": "shell", "reason_class": "validation_failure",
                 "detail": "bad", "generation_ref": "gen-t0",
                 "signature": "shell:args:0123456789ab", "cumulative_count": 1})
    return evts


def g1_scale_ledger_with_rejections():
    """test_surface.py's G1-scale synthetic ledger shape, extended with
    rejected events (105 of one signature, plus three more signatures)."""
    evts = [{"type": "schema", "version": 2}, {"type": "run_start", "model": "m"},
            {"type": "ticket_event", "ticket_id": "AGNEWS-1", "state": "open"}]
    for i in range(300):
        path = f"commons/work/file-{i % 60:02d}.jsonl"
        sha = "%064x" % i
        evts.append({"type": "attempted", "tool": "write_file",
                     "args": {"path": path, "content": {"body_sha256": sha, "body_chars": 100}},
                     "generation_ref": f"gen-{i}"})
        evts.append({"type": "intent", "tool": "write_file",
                     "args": {"path": path, "content": {"body_sha256": sha, "body_chars": 100}},
                     "intent_ref": f"gen-{i}-intent"})
        evts.append({"type": "executed", "tool": "write_file",
                     "result_ref": f"gen-{i}-result", "duration_ms": 1})
        evts.append({"type": "result", "tool": "write_file", "text": "ok",
                     "result_ref": f"gen-{i}-result"})
    for i in range(105):
        evts.append({"type": "rejected", "tool": "write_file", "reason_class": "policy",
                     "detail": "dup", "generation_ref": f"gen-x{i}",
                     "signature": "write_file:commons/work/dup.jsonl",
                     "cumulative_count": i + 1})
    for i in range(40):
        evts.append({"type": "rejected", "tool": "write_file", "reason_class": "policy",
                     "detail": "dup", "generation_ref": f"gen-y{i}",
                     "signature": "write_file:commons/work/other.jsonl",
                     "cumulative_count": i + 1})
    for i in range(10):
        evts.append({"type": "rejected", "tool": "shell", "reason_class": "policy",
                     "detail": "dup", "generation_ref": f"gen-z{i}",
                     "signature": "shell:args:abcdef012345", "cumulative_count": i + 1})
    for j in range(12):
        evts.append({"type": "inbox_submitted", "instruction_id": f"op-{j:04d}",
                     "marker_spec": {"kind": "file_exists", "path": "q.md"}, "text": "q"})
        evts.append({"type": "inbox_delivered", "instruction_id": f"op-{j:04d}",
                     "prompt_hash": "h"})
    evts.append({"type": "ticket_event", "ticket_id": "AGNEWS-1", "state": "satisfied",
                 "checker_result": {"artifact_ok": True, "rows_ok": True, "artifact_lines": 4000,
                                    "artifact_path": "commons/work/file-00.jsonl",
                                    "detail": "all checks pass"}})
    return evts


class BoardRejectionTests(RejectCase):
    def test_field_registered(self):
        self.assertIn("rejections", board.REGISTERED_FIELDS)

    def test_present_top3_ordered_compact(self):
        evts = board_ledger_with_rejections()
        built = board.build_board(evts, self.cfg())
        rejs = built["rejections"]
        self.assertEqual([r["count"] for r in rejs], [5, 3, 1])
        self.assertEqual(rejs[0]["signature"], "write_file:commons/work/dup.jsonl")
        self.assertEqual(rejs[0]["tool"], "write_file")
        self.assertEqual(rejs[0]["target"], "commons/work/dup.jsonl")
        self.assertEqual(rejs[0]["reason_class"], "policy")
        text = board.render_board(evts, self.cfg())
        self.assertIn("rejections: write_file commons/work/dup.jsonl x5 policy", text)
        self.assertIn("shell args:0123456789ab x1 validation_failure", text)

    def test_absent_when_no_rejections(self):
        evts = [{"type": "schema", "version": 2},
                {"type": "ticket_event", "ticket_id": "T-1", "state": "open"},
                {"type": "executed", "tool": "read_file", "result_ref": "gen-1-result", "duration_ms": 1}]
        built = board.build_board(evts, self.cfg())
        self.assertEqual(built["rejections"], [])
        self.assertNotIn("rejections:", board.render_board(evts, self.cfg()))

    def test_deterministic(self):
        for evts in (board_ledger_with_rejections(), g1_scale_ledger_with_rejections()):
            a = board.render_board(evts, self.cfg())
            b = board.render_board(list(evts), self.cfg())
            self.assertEqual(a.encode(), b.encode())

    def test_g1_scale_budget_holds_with_rejections_and_line_survives_trimming(self):
        evts = g1_scale_ledger_with_rejections()
        text = board.render_board(evts, self.cfg())
        tok = compiler.OfflineEstimatorTokenizerV2()
        n = tok.count(text)
        self.assertLessEqual(n, 400, f"G1-scale board with rejections is {n} tokens")
        self.assertLessEqual(compiler.get_tokenizer(self.cfg()).count(text), 400)
        # trimmed last: the rejections line is still there after trimming
        self.assertIn("rejections:", text)
        self.assertIn("write_file commons/work/dup.jsonl x105 policy", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
