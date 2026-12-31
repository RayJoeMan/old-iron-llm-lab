#!/usr/bin/env python3
"""Gate tests for the v3 SURFACE lane (persistence-harness v3, Phase 1):

  G1.3  clock deleted (tool list / grammar / constitution specs);
        a clock attempt is a validation observation, never executed;
        every render in a scripted multi-turn desk run carries the
        [loop] header.
  G1.4  board determinism, <=400 tokens (estimator v2) on small and
        G1-scale synthetic ledgers, registered-field restriction, no
        agent-authored text.
  Grammar: both v3 variants -- single-action generations parse; a
        second action block is rejected as a whole by the parser
        (kind=multi_action) and, grammar-side, is
        unparseable-by-construction (bounded body admits no
        triple-backtick fence).
  Result objects: stable ids, explicit coordinates, identical
        re-delivery of the same coordinates (read_file + read_result).

SYNTHETIC evidence: scripted stub replaces gateway.post_completion,
same pattern as test_gateway.py / test_v21.py. Stdlib only.
Run: python3 test_surface.py
"""
import importlib.util, json, re, sys, tempfile, unittest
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


class SurfaceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="surface-test-"))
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

    def state(self):
        st = gateway.GatewayState()
        st.run_home = self.tmp
        st.ledger = EventLedger(self.cfg(), self.tmp)
        return st


# ---------------- G1.3: clock deletion + header ----------------

class ClockDeletionTests(SurfaceCase):
    def test_clock_absent_from_tool_lists(self):
        self.assertNotIn("clock", loop.TOOL_BY_NAME)
        self.assertNotIn("clock", gateway.ALL_TOOL_NAMES)
        self.assertNotIn("clock", [t["function"]["name"] for t in loop.TOOL_SCHEMAS])

    def test_clock_absent_from_specs_and_grammars(self):
        for spec_text in (gateway.ACTION_FORMAT_SPEC, gateway.DEGRADED_FORMAT_SPEC):
            self.assertNotIn('"clock"', spec_text)
            self.assertNotIn("clock ()", spec_text)
        for name in ("action_grammar_v3.gbnf", "action_grammar_v3_think.gbnf"):
            self.assertNotIn('"clock"', (SRC / name).read_text(encoding="utf-8"))

    def test_clock_machinery_gone(self):
        for attr in ("clock_state_digest", "_first_non_clock_action"):
            self.assertFalse(hasattr(gateway, attr), attr)
        st = gateway.GatewayState()
        for attr in ("clock_streak", "last_clock_epoch", "last_clock_text"):
            self.assertFalse(hasattr(st, attr), attr)
        self.assertNotIn("clock_coalesce_seconds", gateway.DEFAULTS)
        self.assertNotIn("clock_repeat_limit", gateway.DEFAULTS)

    def test_clock_attempt_is_validation_never_executed(self):
        prob = gateway.validate_gateway_call("clock", {}, self.cfg())
        self.assertIsNotNone(prob)
        self.assertIn("removed in v3", prob)
        rc, stub = self.run_script([action_gen("clock", {}),
                                    action_gen("write_file", {"path": "proof.txt"}, body="ok"),
                                    pause_gen()])
        self.assertEqual(rc, 0)
        recs = self.records()
        self.assertEqual([r for r in recs if r.get("type") == "executed"
                          and r.get("tool") == "clock"], [])
        rej = [r for r in recs if r.get("type") == "rejected" and r.get("tool") == "clock"]
        self.assertEqual(len(rej), 1)
        self.assertEqual(rej[0].get("reason_class"), "validation_failure")
        obs = [r for r in recs if r.get("type") == "observation"]
        self.assertTrue(any("clock" in (o.get("text") or "") for o in obs))
        # the run recovered: the following valid action executed
        self.assertEqual((self.tmp / "proof.txt").read_text(encoding="utf-8"), "ok")

    def test_loop_header_fields_pinned(self):
        cfg = self.cfg()
        line = gateway.loop_header(cfg, start_epoch=1000.0,
                                   budget_end_epoch=1000.0 + 3600,
                                   turn=3, executions=2, now_epoch=1125.0)
        self.assertTrue(line.startswith("[loop] time="))
        self.assertIn("tz=America/Chicago", line)
        self.assertIn("elapsed=0h02m05s", line)
        self.assertIn("remaining=0h57m55s", line)
        self.assertIn("turn=3", line)
        self.assertIn("executions=2", line)

    def test_every_render_carries_loop_header_and_board(self):
        rc, stub = self.run_script([
            action_gen("write_file", {"path": "a.txt"}, body="one"),
            action_gen("read_file", {"path": "a.txt"}),
            action_gen("clock", {}),  # rejected; still a render
            pause_gen()])
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(len(stub.payloads), 4)
        for i, payload in enumerate(stub.payloads):
            self.assertIn("[loop] time=", payload["prompt"], f"payload {i}")
            self.assertIn("turn=", payload["prompt"], f"payload {i}")
            self.assertIn("executions=", payload["prompt"], f"payload {i}")
            self.assertIn("[board]", payload["prompt"], f"payload {i}")


# ---------------- grammar: both variants ----------------

def _grammar_rules(text):
    rules = {}
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"^([a-z][a-z0-9-]*) ::=", line)
        if m:
            rules[m.group(1)] = line
    return rules


class GrammarTests(SurfaceCase):
    def _check_wellformed(self, name):
        text = (SRC / name).read_text(encoding="utf-8")
        rules = _grammar_rules(text)
        self.assertIn("root", rules)
        # every referenced rule is defined (lowercase rule tokens)
        body_text = "\n".join(rules.values())
        scrubbed = re.sub(r'"[^"]*"', '""', body_text)
        scrubbed = re.sub(r"\[[^\]]*\]", "[]", scrubbed)
        for ref in set(re.findall(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)+", scrubbed)):
            self.assertIn(ref, rules, f"{name}: undefined rule {ref}")
        # terminating: no open byte class in any RULE (comments may
        # legitimately quote the retired v2 pattern while explaining it)
        self.assertNotIn("[\\x00-\\xFF]*", "\n".join(rules.values()))
        # body bounded by the body cap, fence-free by construction
        self.assertIn("body-unit{0,4800}", text)
        self.assertIn("[^`]", text)
        return text, rules

    def test_default_variant_no_think_bounded_body(self):
        text, rules = self._check_wellformed("action_grammar_v3.gbnf")
        self.assertEqual(rules["root"], "root ::= action")
        self.assertNotIn("think-prefix", rules)
        loaded = gateway.load_grammar(self.cfg(), self.tmp)
        self.assertIn("body-unit{0,4800}", loaded)

    def test_think_variant_bounded_prefix(self):
        text, rules = self._check_wellformed("action_grammar_v3_think.gbnf")
        self.assertIn("think-prefix", rules)
        self.assertIn("think-unit{0,4096}", text)
        loaded = gateway.load_grammar(self.cfg(grammar_think_prefix=True), self.tmp)
        self.assertIn("think-prefix", loaded)
        # and the flag off (default) does NOT select it
        self.assertNotIn("think-prefix",
                         _grammar_rules(gateway.load_grammar(self.cfg(), self.tmp)))

    def test_single_action_parses_both_variants(self):
        plain = gateway.parse_generation(
            action_gen("write_file", {"path": "x.txt"}, body="hello")["content"], "eos")
        self.assertEqual(plain["kind"], "candidate")
        self.assertEqual(plain["tool"], "write_file")
        with_think = gateway.parse_generation(
            "<think>some reasoning</think>" +
            action_gen("wait", {"minutes": 0})["content"], "eos")
        self.assertEqual(with_think["kind"], "candidate")
        self.assertEqual(with_think["tool"], "wait")
        self.assertEqual(with_think["think_text"], "some reasoning")

    def test_second_action_block_rejected_as_a_whole(self):
        two = ("```action\n" + json.dumps({"tool": "write_file", "path": "first.txt"}) +
               "\n```\nfirst body\n```action\n" +
               json.dumps({"tool": "write_file", "path": "second.txt"}) +
               "\n```\nsecond body")
        out = gateway.parse_generation(two, "eos")
        self.assertEqual(out["kind"], "multi_action")
        self.assertIn("exactly one action", out["problem"])
        # run-level: NOTHING in the generation executes
        rc, stub = self.run_script([resp(two), pause_gen()])
        self.assertEqual(rc, 0)
        self.assertFalse((self.tmp / "first.txt").exists())
        self.assertFalse((self.tmp / "second.txt").exists())
        recs = self.records()
        self.assertEqual([r.get("tool") for r in recs if r.get("type") == "executed"],
                         ["pause"])  # only the script's trailing pause executes
        rej = [r for r in recs if r.get("type") == "rejected"]
        self.assertEqual(len(rej), 1)
        self.assertEqual(rej[0].get("reason_class"), "validation_failure")
        self.assertIn("more than one action",
                      " ".join(o.get("text") or "" for o in recs
                               if o.get("type") == "observation"))


# ---------------- G1.4: board ----------------

def small_ledger():
    sha_a = "a" * 64
    return [
        {"type": "schema", "version": 2},
        {"type": "run_start", "model": "m"},
        {"type": "inbox_submitted", "instruction_id": "op-0001",
         "marker_spec": {"kind": "ticket", "ticket_id": "AGNEWS-1"}, "text": "ticket"},
        {"type": "ticket_event", "ticket_id": "AGNEWS-1", "state": "open"},
        {"type": "attempted", "tool": "write_file",
         "args": {"path": "commons/work/agnews_preprocessed.jsonl",
                  "content": {"body_sha256": sha_a, "body_chars": 10}},
         "generation_ref": "gen-1"},
        {"type": "intent", "tool": "write_file",
         "args": {"path": "commons/work/agnews_preprocessed.jsonl",
                  "content": {"body_sha256": sha_a, "body_chars": 10}},
         "intent_ref": "gen-1-intent"},
        {"type": "executed", "tool": "write_file", "result_ref": "gen-1-result",
         "duration_ms": 3},
        {"type": "result", "tool": "write_file", "text": "wrote file",
         "result_ref": "gen-1-result"},
        {"type": "ticket_event", "ticket_id": "AGNEWS-1", "state": "satisfied",
         "checker_result": {"artifact_ok": True, "rows_ok": True,
                            "artifact_lines": 4000,
                            "artifact_path": "commons/work/agnews_preprocessed.jsonl",
                            "detail": "all checks pass"}},
        {"type": "rejected", "tool": "clock", "reason_class": "validation_failure",
         "detail": "removed", "generation_ref": "gen-2"},
        {"type": "inbox_delivered", "instruction_id": "op-0001", "prompt_hash": "x"},
        {"type": "inbox_satisfied", "instruction_id": "op-0001",
         "checker_result": {"detail": "ok"}},
        # agent-authored bait: must never reach the board
        {"type": "observation", "text": "AGENTMARKER you should do X next",
         "class": "note"},
        {"type": "result", "tool": "shell", "text": "AGENTMARKER2 recommend Y",
         "result_ref": "gen-3-result"},
        {"type": "executed", "tool": "shell", "result_ref": "gen-3-result",
         "duration_ms": 1},
    ]


def g1_scale_ledger():
    """Synthetic G1-scale ledger: hundreds of executions/results,
    dozens of input paths, several instruments."""
    evts = [{"type": "schema", "version": 2}, {"type": "run_start", "model": "m"}]
    evts.append({"type": "ticket_event", "ticket_id": "AGNEWS-1", "state": "open"})
    for i in range(300):
        path = f"commons/work/file-{i % 60:02d}.jsonl"
        sha = "%064x" % i
        evts.append({"type": "attempted", "tool": "write_file",
                     "args": {"path": path,
                              "content": {"body_sha256": sha, "body_chars": 100}},
                     "generation_ref": f"gen-{i}"})
        evts.append({"type": "intent", "tool": "write_file",
                     "args": {"path": path,
                              "content": {"body_sha256": sha, "body_chars": 100}},
                     "intent_ref": f"gen-{i}-intent"})
        evts.append({"type": "executed", "tool": "write_file",
                     "result_ref": f"gen-{i}-result", "duration_ms": 1})
        evts.append({"type": "result", "tool": "write_file", "text": "ok",
                     "result_ref": f"gen-{i}-result"})
        if i % 10 == 0:
            evts.append({"type": "rejected", "tool": "shell",
                         "reason_class": "policy", "detail": "dup",
                         "generation_ref": f"gen-{i}"})
    for j in range(12):
        evts.append({"type": "inbox_submitted", "instruction_id": f"op-{j:04d}",
                     "marker_spec": {"kind": "file_exists", "path": "q.md"},
                     "text": "q"})
        evts.append({"type": "inbox_delivered", "instruction_id": f"op-{j:04d}",
                     "prompt_hash": "h"})
    evts.append({"type": "ticket_event", "ticket_id": "AGNEWS-1",
                 "state": "satisfied",
                 "checker_result": {"artifact_ok": True, "rows_ok": True,
                                    "artifact_lines": 4000,
                                    "artifact_path": "commons/work/file-00.jsonl",
                                    "detail": "all checks pass"}})
    return evts


class BoardTests(SurfaceCase):
    def test_determinism_byte_identical(self):
        for evts in (small_ledger(), g1_scale_ledger()):
            a = board.render_board(evts, self.cfg())
            b = board.render_board(list(evts), self.cfg())
            self.assertEqual(a, b)
            self.assertEqual(a.encode(), b.encode())

    def test_token_budget_small_and_g1_scale(self):
        tok = compiler.OfflineEstimatorTokenizerV2()
        for name, evts in (("small", small_ledger()), ("g1-scale", g1_scale_ledger())):
            text = board.render_board(evts, self.cfg())
            n = tok.count(text)
            self.assertLessEqual(n, 400, f"{name} ledger board is {n} tokens")
            self.assertLessEqual(
                compiler.get_tokenizer(self.cfg()).count(text), 400)

    def test_registered_fields_only(self):
        allowed = set(board.REGISTERED_FIELDS)
        for evts in (small_ledger(), g1_scale_ledger()):
            text = board.render_board(evts, self.cfg())
            for line in text.splitlines():
                if line.startswith("[board]"):
                    continue
                field = line.split(":", 1)[0]
                field = re.sub(r"\[.*\]$", "", field)
                self.assertIn(field, allowed, f"unregistered field line: {line}")
            built = board.build_board(evts, self.cfg())
            self.assertEqual(set(built), allowed)

    def test_no_agent_authored_text(self):
        text = board.render_board(small_ledger(), self.cfg())
        self.assertNotIn("AGENTMARKER", text)
        self.assertNotIn("recommend", text)
        self.assertNotIn("you should", text)

    def test_board_values_from_ledger(self):
        text = board.render_board(small_ledger(), self.cfg())
        self.assertIn("ticket: AGNEWS-1 state=satisfied", text)
        self.assertIn("artifact[AGNEWS-1]: path=commons/work/agnews_preprocessed.jsonl",
                      text)
        self.assertIn("sha256=" + "a" * 12, text)
        self.assertIn("checker[AGNEWS-1]: state=satisfied", text)
        self.assertIn("artifact_ok=True", text)
        self.assertIn("last_op: tool=shell outcome=ok result=gen-3-result", text)
        self.assertIn("questionnaire[op-0001]: satisfied", text)
        self.assertIn("counts: executed=2 rejected=1", text)
        self.assertIn("gen-1-result", text)


# ---------------- result objects / identical re-delivery ----------------

class ResultObjectTests(SurfaceCase):
    def test_result_stored_under_stable_id_with_coordinates(self):
        rc, stub = self.run_script([
            action_gen("write_file", {"path": "obj.txt"}, body="object body"),
            pause_gen()])
        self.assertEqual(rc, 0)
        rec = gateway.get_result_object(self.tmp, "gen-1-result")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["tool"], "write_file")
        self.assertIn("wrote obj.txt", rec["text"])
        self.assertEqual(rec["coordinates"]["object_id"], "gen-1-result")
        ro = [r for r in self.records()
              if r.get("type") == "result_object" and r.get("object_id") == "gen-1-result"]
        self.assertEqual(len(ro), 1)
        self.assertTrue(ro[0].get("sha256"))

    def test_read_result_identical_for_same_coordinates(self):
        st = self.state()
        cfg = self.cfg()
        gateway.store_result_object(self.tmp, "gen-9-result", "shell",
                                    "line one\nline two\nline three\n")
        a = gateway.execute_gateway_tool(
            "read_result", {"object_id": "gen-9-result", "offset": 2, "limit": 1},
            cfg, st)
        b = gateway.execute_gateway_tool(
            "read_result", {"object_id": "gen-9-result", "offset": 2, "limit": 1},
            cfg, st)
        self.assertEqual(a, b)
        self.assertIn("lines 2-2 of 3", a)
        self.assertIn("line two", a)
        missing = gateway.execute_gateway_tool(
            "read_result", {"object_id": "gen-404-result"}, cfg, st)
        self.assertIn("no stored result object", missing)

    def test_read_file_same_coordinates_identical_no_advance_no_stub(self):
        lines = [f"row {i:04d} with some content to price" for i in range(400)]
        (self.tmp / "big.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        st = self.state()
        cfg = self.cfg()
        first1 = gateway.execute_gateway_tool("read_file", {"path": "big.txt"}, cfg, st)
        first2 = gateway.execute_gateway_tool("read_file", {"path": "big.txt"}, cfg, st)
        self.assertEqual(first1, first2)  # no advance-on-reread
        self.assertIn("lines 1-", first1)
        page2a = gateway.execute_gateway_tool(
            "read_file", {"path": "big.txt", "offset": 100, "limit": 5}, cfg, st)
        page2b = gateway.execute_gateway_tool(
            "read_file", {"path": "big.txt", "offset": 100, "limit": 5}, cfg, st)
        self.assertEqual(page2a, page2b)  # identical re-delivery
        self.assertIn("lines 100-104", page2a)
        self.assertNotIn("already delivered in full", first1 + page2a)
        types = [r.get("type") for r in self.records()]
        self.assertNotIn("read_repeat_stub", types)
        self.assertNotIn("read_page_advanced", types)


if __name__ == "__main__":
    unittest.main(verbosity=2)
