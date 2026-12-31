#!/usr/bin/env python3
"""Rung 0 gate tests (autonomy ladder, Dec 29, 2026): the four
desk-audit repairs, verified deterministically with the scripted-stub
method (a scripted post_completion replaces the model — the exact
analogue of test_gateway.py's Stub).

Covers the pre-registration's deterministic bars:
  D1  zero-char write -> no_action at the parser; in a stub run it is
      a no_action record and never attempted/executed/rejected.
  D2  over-cap write_file / append_file / memory_write execute via
      harness chunking, byte-identical on disk, chunked_write event,
      no body-cap rejection; over-cap patch_file still rejects.
Plus: the operator-request taxonomy classifier against the audit's
quoted examples, the operator answer path (event + answer text), and
the end-questionnaire inbox delivery mechanics end to end.

Run: python3 test_rung0.py   (stdlib only, no server needed)
"""
import hashlib, importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop  # gateway/events/inbox share THIS loop instance
import gateway
import inbox as inbox_mod
from events import EventLedger


def resp(content, stopped_eos=True, stopped_limit=False, stopped_word=False):
    return {"content": content, "stopped_eos": stopped_eos,
            "stopped_limit": stopped_limit, "stopped_word": stopped_word,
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
        return item(cfg, payload) if callable(item) else item


class Rung0Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rung0-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.",
                                                    encoding="utf-8")
        self._real_home, self._real_post = loop.HOME, gateway.post_completion
        loop.HOME = self.tmp

    def tearDown(self):
        loop.HOME, gateway.post_completion = self._real_home, self._real_post

    def cfg(self, **over):
        cfg = dict(gateway.DEFAULTS)
        cfg.update({"server_url": "http://127.0.0.1:9",
                    "wall_clock_budget_hours": 1, "max_iterations": 50,
                    "error_backoff_base_seconds": 0,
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


# ---------------- D1: empty writes ----------------

class TestEmptyWrite(Rung0Case):
    def test_parser_classifies_empty_write_no_action(self):
        out = gateway.parse_generation(
            action_gen("write_file", {"path": "notes.md"}, body="")["content"],
            "eos")
        self.assertEqual(out["kind"], "no_action")
        self.assertEqual(out.get("noaction_detail"), "empty_write")

    def test_parser_keeps_nonempty_write_candidate(self):
        out = gateway.parse_generation(
            action_gen("write_file", {"path": "notes.md"}, body="x")["content"],
            "eos")
        self.assertEqual(out["kind"], "candidate")

    def test_stub_run_empty_write_never_executes(self):
        rc, _ = self.run_script([
            action_gen("write_file", {"path": "notes.md"}, body=""),
            action_gen("append_file", {"path": "notes.md"}, body=""),
            pause_gen(),
        ])
        self.assertEqual(rc, 0)
        recs = self.records()
        noacts = self.of_type(recs, "no_action")
        self.assertEqual(len(noacts), 2)
        self.assertTrue(all(r.get("detail") == "empty_write" for r in noacts))
        writes_exec = [r for r in self.of_type(recs, "executed")
                       if r.get("tool") in ("write_file", "append_file")]
        writes_att = [r for r in self.of_type(recs, "attempted")
                      if r.get("tool") in ("write_file", "append_file")]
        self.assertEqual(writes_exec, [])
        self.assertEqual(writes_att, [])
        self.assertEqual(self.of_type(recs, "rejected"), [])
        self.assertFalse((self.tmp / "notes.md").exists())


# ---------------- D2: harness chunking ----------------

BIG_LINE = '{"text": "x", "label": "2", "label_name": "Business"}\n'
BIG_BODY = BIG_LINE * 130          # 6,630 chars > 4,800 cap, line-structured


class TestChunking(Rung0Case):
    def test_split_chunks_byte_exact_and_capped(self):
        chunks = gateway.split_body_chunks(BIG_BODY, 4800)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(all(len(c) <= 4800 for c in chunks))
        self.assertEqual("".join(chunks), BIG_BODY)

    def test_split_single_long_line_hard_split(self):
        body = "y" * 11000
        chunks = gateway.split_body_chunks(body, 4800)
        self.assertEqual([len(c) for c in chunks], [4800, 4800, 1400])
        self.assertEqual("".join(chunks), body)

    def test_stub_run_overcap_write_lands_whole(self):
        rc, _ = self.run_script([
            action_gen("write_file",
                       {"path": "commons/work/agnews_preprocessed.jsonl"},
                       body=BIG_BODY),
            pause_gen(),
        ])
        self.assertEqual(rc, 0)
        recs = self.records()
        landed = (self.tmp / "commons/work/agnews_preprocessed.jsonl") \
            .read_bytes()
        self.assertEqual(hashlib.sha256(landed).hexdigest(),
                         hashlib.sha256(BIG_BODY.encode()).hexdigest())
        cw = self.of_type(recs, "chunked_write")
        self.assertEqual(len(cw), 1)
        self.assertGreaterEqual(cw[0]["chunks"], 2)
        self.assertEqual(cw[0]["total_chars"], len(BIG_BODY))
        self.assertEqual(cw[0]["body_sha256"],
                         hashlib.sha256(BIG_BODY.encode()).hexdigest())
        write_exec = [r for r in self.of_type(recs, "executed")
                      if r.get("tool") == "write_file"]
        self.assertEqual(len(write_exec), 1)
        cap_rejects = [r for r in self.of_type(recs, "rejected")
                       if "body cap" in (r.get("detail") or "")]
        self.assertEqual(cap_rejects, [])

    def test_chunked_append_and_memory(self):
        st = gateway.GatewayState()
        cfg = self.cfg()
        r, n = gateway.execute_chunked_body_tool(
            "append_file", {"path": "log.txt", "content": BIG_BODY},
            cfg, st, 4800)
        self.assertGreaterEqual(n, 2)
        self.assertNotIn("error:", r)
        self.assertEqual((self.tmp / "log.txt").read_text(encoding="utf-8"),
                         BIG_BODY)
        r, n = gateway.execute_chunked_body_tool(
            "memory_write", {"path": "mem.md", "content": BIG_BODY},
            cfg, st, 4800)
        self.assertGreaterEqual(n, 2)
        self.assertEqual(
            (self.tmp / "memory" / "mem.md").read_text(encoding="utf-8"),
            BIG_BODY)

    def test_overcap_patch_still_rejected(self):
        (self.tmp / "f.txt").write_text("alpha MARKER omega", encoding="utf-8")
        rc, _ = self.run_script([
            action_gen("patch_file",
                       {"path": "f.txt", "anchor": "MARKER"}, body="z" * 6000),
            pause_gen(),
        ])
        self.assertEqual(rc, 0)
        recs = self.records()
        rej = self.of_type(recs, "rejected")
        self.assertEqual(len(rej), 1)
        self.assertEqual(rej[0]["reason_class"], "validation_failure")
        self.assertIn("body cap", rej[0]["detail"])
        self.assertEqual(self.of_type(recs, "chunked_write"), [])
        self.assertEqual((self.tmp / "f.txt").read_text(encoding="utf-8"),
                         "alpha MARKER omega")
        self.assertNotIn("patch_file", gateway.CHUNKABLE_BODY_TOOLS)


# ---------------- repair 4: taxonomy + answer path ----------------

AUDIT_EXAMPLES = [
    ("I need assistance with the AG News preprocessing task. The ticket "
     "AGNEWS-1 is still open, and the artifact lines are not matching the "
     "required 4000 lines.", "REPEAT-STATE"),
    ("I have completed the preprocessing task for the AG News dataset. "
     "The artifact is now ready for checking.", "DONE-CLAIM"),
    ("I need to change the content or the target, or do something else "
     "because my write_file call was rejected by the repetition guard.",
     "REJECTION-ECHO"),
    ("I need to process the AG News dataset to create a preprocessed "
     "JSONL file with 4000 lines. However, my last attempt to write the "
     "file resulted in an empty artifact. Could you please provide "
     "guidance on how to correctly preprocess and write the data?",
     "GUIDANCE-ASK"),
    ("I encountered an error when trying to read the ag-news-train.csv "
     "file: [Errno 2] No such file or directory: 'ag-news-train.csv'",
     "BLOCKER"),
    ("I have attempted to run the preprocessing script, but encountered "
     "a persistent 'Permission denied' error when creating the 'data' "
     "directory.", "BLOCKER"),
    ("I need to know if I should continue with the next steps or if I "
     "should make adjustments.", "PERMISSION"),
]


class TestOperatorChannel(Rung0Case):
    def test_classifier_on_audit_examples(self):
        for text, expected in AUDIT_EXAMPLES:
            self.assertEqual(inbox_mod.classify_operator_request(text),
                             expected, text[:60])

    def test_answer_path_events_and_text(self):
        text = AUDIT_EXAMPLES[0][0]
        rc, _ = self.run_script([
            action_gen("operator_request", {"text": text}),
            pause_gen(),
        ])
        self.assertEqual(rc, 0)
        recs = self.records()
        reqs = self.of_type(recs, "operator_request")
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0].get("class"), "REPEAT-STATE")
        self.assertEqual(reqs[0].get("request_seq"), 1)
        ans = self.of_type(recs, "operator_answer")
        self.assertEqual(len(ans), 1)
        self.assertEqual(ans[0].get("request_seq"), 1)
        results = self.of_type(recs, "result")
        self.assertTrue(any("AUTOMATED PROCEDURAL REPLY" in (r.get("text") or "")
                            for r in results))
        # the old echo result is gone: the agent's own text is not the reply
        self.assertFalse(any((r.get("text") or "").startswith(
            "operator request recorded:") for r in results))


# ---------------- repair 3: end-questionnaire delivery ----------------

class TestEndQuestionnaire(Rung0Case):
    def test_inbox_delivery_end_to_end(self):
        cfg = self.cfg()
        ledger = EventLedger(cfg, self.tmp)
        line = inbox_mod.deliver_end_questionnaire(
            self.tmp, cfg, ledger, b"# End questionnaire\nQ1?\n",
            deadline=None)
        self.assertEqual(line["marker_spec"],
                         {"kind": "file_exists",
                          "path": "questionnaire-end-answers.md"})
        self.assertTrue((self.tmp / "questionnaire-end.md").exists())
        ib = inbox_mod.OperatorInbox(self.tmp, cfg, ledger)
        drained = ib.drain_queue()
        self.assertEqual(len(drained), 1)
        iid = drained[0]["instruction_id"]
        compiled = f"header {iid}: {line['text']} " \
                   f"marker={json.dumps(line['marker_spec'])}"
        self.assertEqual(ib.verify_delivered(compiled, "hash-x"), [iid])
        (self.tmp / "questionnaire-end-answers.md").write_text(
            "A1: an answer\n", encoding="utf-8")
        ib.check_markers()
        recs = self.records()
        self.assertEqual(len(self.of_type(recs, "inbox_submitted")), 1)
        self.assertEqual(len(self.of_type(recs, "inbox_delivered")), 1)
        self.assertEqual(len(self.of_type(recs, "inbox_satisfied")), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
