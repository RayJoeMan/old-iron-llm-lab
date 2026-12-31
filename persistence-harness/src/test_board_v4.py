#!/usr/bin/env python3
"""Gate tests for board v4 (persistence-harness-v4-build, Delta 1):
G1.2 determinism, <=400 tokens on a G1-scale synthetic ledger (1,258
events) with all Delta-1 fields populated, registered-field whitelist,
provenance classes on fixtures; G1.3 blocked-state rule (absorption ->
blocked, productive -> active, checker-pass -> done) and revocation
fixtures R1/R2/R3. Stdlib only. Run: python3 test_board_v4.py
"""
import hashlib, sys, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
import board

TID = "AGNEWS-1"
ART = "commons/work/agnews_preprocessed.jsonl"
CSV = "commons/data/ag-news-train.csv"
HASHA = "a" * 64
HASHB = "b" * 64
HASHC = "c" * 64
HASHD = "d" * 64
HASHE = "e" * 64


def act(gen, tool, args=None, text="ok"):
    """One executed action as a ledger quartet (attempted/intent/
    executed/result) with the harness's intent_ref linking."""
    args = args or {}
    return [
        {"type": "attempted", "tool": tool, "args": args,
         "generation_ref": gen},
        {"type": "intent", "tool": tool, "args": args,
         "intent_ref": gen + "-intent", "generation_ref": gen},
        {"type": "executed", "tool": tool, "result_ref": gen + "-result",
         "intent_ref": gen + "-intent", "duration_ms": 1},
        {"type": "result", "tool": tool, "text": text,
         "result_ref": gen + "-result", "intent_ref": gen + "-intent"},
    ]


def write_args(path, sha):
    return {"path": path, "content": {"body_sha256": sha, "body_chars": 10}}


def checker_event(state, rows_ok, artifact_ok, lines, artifact_hash=None):
    cr = {"artifact_ok": artifact_ok,
          "rows_ok": rows_ok,
          "artifact_lines": lines,
          "artifact_path": ART,
          "detail": "fixture"}
    if artifact_hash is not None:
        cr["artifact_hash"] = artifact_hash
    return {"type": "ticket_event", "ticket_id": TID, "state": state,
            "checker_result": cr}


def rejected_attempt(gen, sha):
    """An attempted write to the artifact that was REJECTED (never
    executed): its proposed-body hash must not drive R1."""
    return [
        {"type": "attempted", "tool": "write_file",
         "args": write_args(ART, sha), "generation_ref": gen},
        {"type": "rejected", "tool": "write_file",
         "reason_class": "duplicate", "generation_ref": gen,
         "signature": f"write_file:{ART}"},
    ]


def m5_only_ledger():
    """M5 verified on the standing initial evidence (checker
    artifact_lines>0, artifact_ok false); M6 never verified."""
    evts = [{"type": "schema", "version": 2},
            {"type": "ticket_event", "ticket_id": TID, "state": "open"}]
    evts += act("g3", "write_file", write_args(ART, HASHA))
    evts.append(checker_event("open", True, False, 10))
    return evts


def milestone_ledger():
    """All six milestones verified on ledger/checker evidence."""
    evts = [{"type": "schema", "version": 2},
            {"type": "ticket_event", "ticket_id": TID, "state": "open"}]
    # M1 + M2: ticket-CSV read delivering the header row
    evts += act("g1", "read_file", {"path": CSV},
                text="text,label,label_name\nx,1,Sports")
    # M4: executed write to commons/work other than the artifact
    evts += act("g2", "write_file",
                write_args("commons/work/preprocess_spec.py", HASHA))
    # artifact write (records its content hash), then checker pass:
    # M3 (rows_ok), M5 (artifact_lines > 0), M6 (artifact_ok)
    evts += act("g3", "write_file", write_args(ART, HASHA))
    evts.append(checker_event("satisfied", True, True, 4000))
    return evts


def g1_scale_ledger():
    """Exactly 1,258 events, every v4 field populated: milestones all
    verified, a revocation on record (cumulative count 2), state done."""
    evts = milestone_ledger()
    # R1 revocation then a checker pass at the new hash (re-verifies;
    # the cumulative revoked count stays 2, final state is done)
    evts += act("g4", "write_file", write_args(ART, HASHB))
    evts.append(checker_event("satisfied", True, True, 4000))
    target = 1258
    singles = (target - len(evts)) % 4
    for s in range(singles):
        evts.append({"type": "inbox_delivered",
                     "instruction_id": f"op-{s:04d}", "prompt_hash": "h"})
    n = 0
    while len(evts) < target:
        evts += act(f"f{n}", "write_file",
                    write_args(f"commons/work/file-{n % 60:02d}.jsonl",
                               "%064x" % n))
        n += 1
    assert len(evts) == target, len(evts)
    return evts


class BoardV4Tests(unittest.TestCase):
    def test_determinism_byte_identical(self):
        for evts in (milestone_ledger(), g1_scale_ledger()):
            a = board.render_board(evts, {})
            b = board.render_board(list(evts), {})
            self.assertEqual(a, b)
            self.assertEqual(a.encode(), b.encode())

    def test_token_budget_g1_scale_all_fields(self):
        evts = g1_scale_ledger()
        self.assertEqual(len(evts), 1258)
        text = board.render_board(evts, {})
        n = board._estimator({}).count(text)
        self.assertLessEqual(n, 400, f"G1-scale board is {n} tokens")
        self.assertIn("prov: chk=checker", text)
        self.assertIn(f"progress[{TID}]: M1v M2v M3v M4v M5v M6v", text)
        self.assertIn(f"state[{TID}]: done", text)
        self.assertIn("revoked: 2", text)

    def test_field_whitelist(self):
        allowed = set(board.REGISTERED_FIELDS)
        for evts in (milestone_ledger(), g1_scale_ledger()):
            built = board.build_board(evts, {})
            self.assertEqual(set(built), allowed)
            text = board.render_board(evts, {})
            for line in text.splitlines():
                if line.startswith("[board]"):
                    continue
                field = line.split(":", 1)[0]
                field = field.split("[", 1)[0]
                self.assertIn(field, allowed, f"unregistered line: {line}")

    def test_provenance_classes(self):
        built = board.build_board(milestone_ledger(), {})
        prov = built["prov"]
        self.assertEqual(prov["chk"], ["checker"])
        for f in ("ticket", "input", "artifact", "counts", "last_op",
                  "open_results", "questionnaire", "rejections"):
            self.assertIn(f, prov["obs"])
        for f in ("progress", "state", "revoked", "prov"):
            self.assertIn(f, prov["drv"])
        every = sorted(prov["chk"] + prov["obs"] + prov["drv"])
        self.assertEqual(every, sorted(board.REGISTERED_FIELDS))

    def test_milestones_all_verified(self):
        built = board.build_board(milestone_ledger(), {})
        prog = built["progress"][TID]
        self.assertEqual([prog[m] for m in board._MILESTONES],
                         ["verified"] * 6)
        self.assertEqual(built["revoked"], 0)
        self.assertEqual(built["state"][TID], "done")

    def test_r1_hash_change_without_checker_pass_revokes(self):
        evts = milestone_ledger()
        evts += act("g9", "write_file", write_args(ART, HASHB))
        built = board.build_board(evts, {})
        prog = built["progress"][TID]
        self.assertEqual(prog["M5"], "revoked")
        self.assertEqual(prog["M6"], "revoked")
        self.assertEqual(prog["M3"], "verified")
        self.assertEqual(built["revoked"], 2)
        text = board.render_board(evts, {})
        self.assertIn("M5r M6r", text)
        self.assertIn("revoked: 2", text)

    def test_r1_hash_change_with_checker_pass_reverifies(self):
        evts = milestone_ledger()
        evts += act("g9", "write_file", write_args(ART, HASHB))
        evts.append(checker_event("satisfied", True, True, 4000))
        built = board.build_board(evts, {})
        prog = built["progress"][TID]
        self.assertEqual(prog["M5"], "verified")
        self.assertEqual(prog["M6"], "verified")
        self.assertEqual(built["revoked"], 2)  # cumulative transitions

    def test_r1_rejected_attempts_and_nonpass_checkers_no_movement(self):
        # Fixture (a): verify (M5 only) -> executed rewrite revokes it
        # (count 1) -> several executed-write / checker cycles where
        # the checker reports artifact_lines>0 but artifact_ok false,
        # interleaved with rejected attempts carrying varying proposed
        # hashes: M5 stays revoked and the count never moves.
        evts = m5_only_ledger()
        built = board.build_board(evts, {})
        self.assertEqual(built["progress"][TID]["M5"], "verified")
        self.assertEqual(built["revoked"], 0)
        evts += act("g9", "write_file", write_args(ART, HASHB))
        built = board.build_board(evts, {})
        self.assertEqual(built["progress"][TID]["M5"], "revoked")
        self.assertEqual(built["revoked"], 1)
        cycle_hashes = [HASHC, HASHD, HASHE, HASHB, HASHC]
        for i, h in enumerate(cycle_hashes):
            evts += rejected_attempt(f"rj{i}a", h)
            evts += act(f"gw{i}", "write_file", write_args(ART, h))
            evts += rejected_attempt(f"rj{i}b", cycle_hashes[-1 - i])
            evts.append(checker_event("open", True, False, 5))
            built = board.build_board(evts, {})
            self.assertEqual(built["progress"][TID]["M5"], "revoked",
                             f"cycle {i}")
            self.assertEqual(built["progress"][TID]["M6"], "pending",
                             f"cycle {i}")
            self.assertEqual(built["revoked"], 1, f"cycle {i}")

    def test_r1_checker_pass_at_new_hash_reverifies(self):
        # Fixture (b): same history as (a), then a checker pass at the
        # new (current) hash re-verifies M5 and M6.
        evts = m5_only_ledger()
        evts += act("g9", "write_file", write_args(ART, HASHB))
        evts += rejected_attempt("rj0", HASHC)
        evts.append(checker_event("open", True, False, 5))
        built = board.build_board(evts, {})
        self.assertEqual(built["progress"][TID]["M5"], "revoked")
        self.assertEqual(built["revoked"], 1)
        evts.append(checker_event("satisfied", True, True, 4000,
                                  artifact_hash=HASHB))
        built = board.build_board(evts, {})
        prog = built["progress"][TID]
        self.assertEqual(prog["M5"], "verified")
        self.assertEqual(prog["M6"], "verified")
        self.assertEqual(built["revoked"], 1)  # cumulative, unchanged

    def test_r2_checker_regression_revokes(self):
        evts = milestone_ledger()
        evts.append(checker_event("open", False, False, 4000))
        built = board.build_board(evts, {})
        prog = built["progress"][TID]
        self.assertEqual(prog["M3"], "revoked")
        self.assertEqual(prog["M6"], "revoked")
        self.assertEqual(prog["M5"], "verified")
        self.assertEqual(built["revoked"], 2)

    def test_r3_artifact_gone_revokes(self):
        evts = milestone_ledger()
        # checker now records the artifact as deleted/truncated
        evts.append(checker_event("open", True, False, 0))
        built = board.build_board(evts, {})
        prog = built["progress"][TID]
        self.assertEqual(prog["M5"], "revoked")
        self.assertEqual(prog["M6"], "revoked")
        self.assertEqual(prog["M3"], "verified")
        self.assertEqual(built["revoked"], 2)

    def test_r3_fact_event_unknown_hash_revokes(self):
        evts = milestone_ledger()
        evts.append({"type": "fact_event",
                     "fact_id": [ART, "anchor", ""],
                     "kind": "revised"})
        # _fact_parts drops empty hashes in the board's input map; the
        # progress pass treats a hash-less fact on the artifact path as
        # the R3 unknown signal only when a hash field is present-but-
        # empty in dict form:
        evts[-1] = {"type": "fact_event",
                    "fact_id": {"path": ART, "content_hash": ""},
                    "kind": "revised"}
        built = board.build_board(evts, {})
        self.assertEqual(built["progress"][TID]["M5"], "revoked")
        self.assertEqual(built["progress"][TID]["M6"], "revoked")
        self.assertEqual(built["revoked"], 2)

    def test_blocked_absorption_ledger(self):
        evts = [{"type": "ticket_event", "ticket_id": TID, "state": "open"}]
        for i in range(25):
            evts += act(f"w{i}", "wait", {"minutes": 1}, text="waited")
        built = board.build_board(evts, {})
        self.assertEqual(built["state"][TID], "blocked")
        self.assertIn(f"state[{TID}]: blocked",
                      board.render_board(evts, {}))

    def test_blocked_rejection_share(self):
        evts = [{"type": "ticket_event", "ticket_id": TID, "state": "open"}]
        # one novel read (progress, long before the window), then a
        # window of repeat reads (refetch) + a rejection per attempt
        evts += act("r0", "read_file", {"path": "memory/note.md"},
                    text="same content")
        for i in range(20):
            evts += act(f"r{i+1}", "read_file", {"path": "memory/note.md"},
                        text="same content")
            evts.append({"type": "rejected", "tool": "read_file",
                         "reason_class": "policy",
                         "generation_ref": f"r{i+1}"})
        built = board.build_board(evts, {})
        self.assertEqual(built["state"][TID], "blocked")

    def test_blocked_error_signature(self):
        evts = [{"type": "ticket_event", "ticket_id": TID, "state": "open"}]
        for i in range(20):
            evts += act(f"e{i}", "read_file", {"path": "memory/x.md"},
                        text="error: missing" if i >= 17 else "unique %d" % i)
        built = board.build_board(evts, {})
        self.assertEqual(built["state"][TID], "blocked")

    def test_active_productive_ledger(self):
        evts = [{"type": "ticket_event", "ticket_id": TID, "state": "open"}]
        for i in range(25):
            evts += act(f"p{i}", "read_file", {"path": CSV},
                        text="text,label,label_name\nrow %d" % i)
        built = board.build_board(evts, {})
        self.assertEqual(built["state"][TID], "active")

    def test_done_checker_pass_ledger(self):
        evts = milestone_ledger()
        for i in range(25):
            evts += act(f"w{i}", "wait", {"minutes": 1}, text="waited")
        built = board.build_board(evts, {})
        self.assertEqual(built["state"][TID], "done")


if __name__ == "__main__":
    unittest.main(verbosity=2)
