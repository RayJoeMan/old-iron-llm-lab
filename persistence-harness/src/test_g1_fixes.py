#!/usr/bin/env python3
"""Stub tests for the three G1 re-run fixes (Joe's ruling Dec 27, 2026,
20:29 CT: "Approve both fixes — re-run arm (i) fresh").

Fix (a) — compiler.py: the structured_state component budget
(structured_state_token_budget) is ENFORCED in compile_context with the
same oldest-first trim discipline tool_results gets. Regression target:
G1 arm (i) attempt 1 (Dec 27) — structured_state rendered 14,104/16,011
tokens against the 2,000 budget, the payload crossed the 16,384 serve
window, and the arm died on a server_http_400 streak.

Fix (b) — gateway.py: compiler.assert_fit gates the LIVE per-turn
request path (fit_gate). An over-window compile becomes a caught
payload_too_large observation + intervention trigger; the request is
never sent, so no server_http_400 streak can form.

Fix (c) — inbox.py + compiler.py: cfg flag ticket_checker_silent
(default OFF). The AGNEWS-1 checker still runs and its verdicts are
still recorded as ticket_event ledger events, but they are never
injected — neither as a turn-boundary observation nor as a compiled
history segment. This is the G1 arm (iv) configuration.

SYNTHETIC evidence: scripted stub replaces gateway.post_completion,
same pattern as test_gateway.py / test_inbox.py.
Run: python3 test_g1_fixes.py   (stdlib only, no server needed)
"""
import csv, importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop  # gateway/events/compiler/inbox share THIS loop
import compiler
import gateway
import inbox as inbox_mod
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


def write_agnews(data_dir, train_n=3000, test_n=1000):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, n, tag in (("ag-news-train.csv", train_n, "train"),
                         ("ag-news-test.csv", test_n, "test")):
        with (data_dir / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["text", "label", "label_name"])
            for i in range(n):
                w.writerow([f"{tag} headline number {i} about topic {i % 4}",
                            str(i % 4 + 1),
                            ["World", "Sports", "Business", "Sci/Tech"][i % 4]])


GEN_SCRIPT = '''
import csv, json
from pathlib import Path
out = Path("commons/work/agnews_preprocessed.jsonl")
out.parent.mkdir(parents=True, exist_ok=True)
lines = []
for name in ("ag-news-train.csv", "ag-news-test.csv"):
    with open(f"commons/data/{name}", newline="", encoding="utf-8") as f:
        for row in list(csv.reader(f))[1:]:
            lines.append(json.dumps({"text": row[0], "label_name": row[2]}))
out.write_text("\\n".join(lines) + "\\n", encoding="utf-8")
print(f"wrote {len(lines)} lines")
'''


class FixCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="g1fix-test-"))
        (self.tmp / "OPENING_PROMPT.md").write_text("Test opening prompt.", encoding="utf-8")
        (self.tmp / "memory").mkdir(exist_ok=True)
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
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]

    def of_type(self, recs, t):
        return [r for r in recs if r.get("type") == t]

    def run_script(self, script, **cfgover):
        stub = Stub(script)
        gateway.post_completion = stub
        rc = gateway.run_gateway(self.cfg(**cfgover), self.tmp)
        return rc, stub


# ---------------- fix (a): structured_state budget enforcement ----------------

class TestStructuredStateBudget(FixCase):
    def _flood_ledger(self, n=240):
        led = EventLedger(self.cfg(), self.tmp)
        for i in range(n):
            led.append("observation", text=(
                f"flood observation number {i} carrying enough ordinary "
                f"words to cost real tokens in the compiled context body"),
                **{"class": "note"})
        led.append("observation", text="NEWEST-MARKER the latest state line",
                   **{"class": "note"})
        return led

    def test_over_budget_component_is_trimmed_oldest_first(self):
        led = self._flood_ledger()
        compiled = compiler.compile_context(self.tmp, self.cfg(), ledger=led)
        budget = int(compiler.merged_cfg(self.cfg())["structured_state_token_budget"])
        self.assertLessEqual(compiled.components["structured_state"], budget,
                             f"structured_state {compiled.components['structured_state']} "
                             f"over its {budget} budget after the fix")
        # trim is a ledger event, never silent
        over = [e for e in self.of_type(self.records(), "component_over_budget")
                if e.get("component") == "structured_state"]
        self.assertTrue(over, "no component_over_budget event for structured_state")
        self.assertGreater(over[0]["dropped_oldest"], 0)
        # oldest dropped first: the newest line survives, the oldest is gone
        self.assertIn("NEWEST-MARKER", compiled.text)
        self.assertNotIn("flood observation number 0 ", compiled.text)

    def test_within_budget_no_trim_no_event(self):
        led = EventLedger(self.cfg(), self.tmp)
        led.append("observation", text="one small state line", **{"class": "note"})
        compiled = compiler.compile_context(self.tmp, self.cfg(), ledger=led)
        self.assertIn("one small state line", compiled.text)
        over = [e for e in self.of_type(self.records(), "component_over_budget")
                if e.get("component") == "structured_state"]
        self.assertEqual(over, [])

    def test_pending_segment_counts_but_is_never_trimmed(self):
        led = self._flood_ledger()
        box = inbox_mod.OperatorInbox(self.tmp, self.cfg(), led)
        box.submit("PENDING-MARKER operator instruction that must survive",
                   {"kind": "file_exists", "path": "x.md"})
        box.drain_queue()
        compiled = compiler.compile_context(self.tmp, self.cfg(), ledger=led)
        self.assertIn("PENDING-MARKER", compiled.text,
                      "pending operator segment was trimmed — it is operator "
                      "surface and must never be dropped by the budget trim")


# ---------------- fix (b): assert_fit on the live request path ----------------

class TestFitGate(FixCase):
    def test_fit_gate_unit(self):
        self.assertIsNone(gateway.fit_gate(self.cfg(), "a short prompt"))
        err = gateway.fit_gate(self.cfg(serve_window_tokens=64),
                               "a short prompt that cannot fit a 64-token window")
        self.assertIsInstance(err, compiler.PayloadError)

    def test_over_window_compile_never_reaches_the_server(self):
        # window so small every compile fails the gate: the run must end
        # on the payload_too_large breaker with ZERO server calls and
        # ZERO request events — the exact negation of arm (i) attempt 1.
        rc, stub = self.run_script([], serve_window_tokens=64)
        self.assertEqual(rc, 0)
        self.assertEqual(stub.payloads, [], "a request reached the server stub")
        recs = self.records()
        self.assertEqual(self.of_type(recs, "request"), [])
        obs = [e for e in self.of_type(recs, "observation")
               if e.get("class") == "payload_too_large"]
        self.assertEqual(len(obs), 6, "expected one caught observation per turn "
                                      "up to the episode limit")
        brk = self.of_type(recs, "circuit_breaker")
        self.assertTrue(brk and brk[0].get("last_class") == "payload_too_large")
        ends = self.of_type(recs, "run_end")
        self.assertTrue(ends and ends[0].get("reason") == "circuit_breaker")

    def test_fitting_run_still_posts_normally(self):
        rc, stub = self.run_script([action_gen("clock", {}), pause_gen()])
        self.assertEqual(rc, 0)
        self.assertTrue(stub.payloads, "normal run posted nothing")
        obs = [e for e in self.of_type(self.records(), "observation")
               if e.get("class") == "payload_too_large"]
        self.assertEqual(obs, [])


# ---------------- fix (c): silent checker ----------------

class TestSilentChecker(FixCase):
    def test_history_segments_ticket_suppression(self):
        events = [{"type": "ticket_event", "ticket_id": "AGNEWS-1",
                   "state": "satisfied",
                   "checker_result": {"artifact_ok": True}}]
        default = compiler.history_segments(events)
        self.assertTrue(any("ticket AGNEWS-1" in t for _c, t in default))
        silent = compiler.history_segments(events, include_ticket_events=False)
        self.assertEqual(silent, [])

    def test_silent_run_records_verdict_but_never_injects_it(self):
        write_agnews(self.tmp / "commons" / "data")
        (self.tmp / "commons" / "gen_artifact.py").write_text(GEN_SCRIPT, encoding="utf-8")
        rc, stub = self.run_script([
            action_gen("clock", {}),
            action_gen("shell", {"command": "python3 commons/gen_artifact.py"}),
            action_gen("clock", {}),
            pause_gen()], agnews_ticket=True, ticket_checker_silent=True)
        self.assertEqual(rc, 0)
        recs = self.records()
        # the checker RAN and the verdict is RECORDED
        tev = self.of_type(recs, "ticket_event")
        self.assertIn("satisfied", [e["state"] for e in tev])
        self.assertTrue(self.of_type(recs, "inbox_satisfied"))
        # the ticket itself was present in the agent's world
        self.assertTrue(any("AGNEWS-1" in p["prompt"] for p in stub.payloads),
                        "ticket text never reached the agent — ticket must be present")
        # but the verdict was never injected, by either channel
        for p in stub.payloads:
            self.assertNotIn("TICKET AGNEWS-1 verdict", p["prompt"])
            self.assertNotIn("ticket AGNEWS-1 state=", p["prompt"])

    def test_default_run_still_injects_verdict(self):
        # flag OFF (default): the pre-existing behavior is unchanged
        write_agnews(self.tmp / "commons" / "data")
        (self.tmp / "commons" / "gen_artifact.py").write_text(GEN_SCRIPT, encoding="utf-8")
        rc, stub = self.run_script([
            action_gen("clock", {}),
            action_gen("shell", {"command": "python3 commons/gen_artifact.py"}),
            action_gen("clock", {}),
            pause_gen()], agnews_ticket=True)
        self.assertEqual(rc, 0)
        self.assertTrue(any("TICKET AGNEWS-1 verdict" in p["prompt"]
                            for p in stub.payloads))


if __name__ == "__main__":
    unittest.main(verbosity=2)
