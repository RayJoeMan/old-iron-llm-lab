#!/usr/bin/env python3
"""Gate tests for Step 3's operator inbox + work tickets (inbox.py),
per plan §5. Prongs:
(a) mid-segment note -> next turn's compiled context, NO restart;
(b) delivered / acknowledged / satisfied as three DISTINCT events
    (and prose narration never acknowledges);
(c) unsatisfied past deadline -> inbox_escalated + operator surface,
    with NO re-injection / re-claim;
(d) AGNEWS-1 ticket: checker runs in-run at a turn boundary, verdict
    injected as an observation; valid 4000-line artifact satisfies;
    wrong row count does not; `blocked` is a reachable terminal state;
(e) actuator audit: scans the v2 sources + config for tool-toggle /
    task-forcing machinery. WHAT IT PROVES: no identifier, config key,
    or function in gateway.py / compiler.py / inbox.py / events.py
    matches the actuator patterns (tool enable/disable, budget
    override, forced/assigned task, actuator machinery). WHAT IT DOES
    NOT PROVE: that a determined author could not hide such a path
    under unrelated names — it is a construction audit, per plan §5
    ("trivially true by construction and checked as such"), not a
    proof of impossibility.
Plus: operator_request tool (outbox surface + ledger event).

SYNTHETIC evidence: scripted stub replaces gateway.post_completion,
same pattern as test_gateway.py. Run: python3 test_inbox.py
"""
import csv, hashlib, importlib.util, json, re, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop  # gateway/events/inbox must share THIS loop instance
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
        return item


# ---------------- fixtures ----------------

def write_agnews(data_dir, train_n, test_n):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, n, tag in (("ag-news-train.csv", train_n, "train"),
                         ("ag-news-test.csv", test_n, "test")):
        with (data_dir / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["text", "label", "label_name"])
            for i in range(n):
                w.writerow([f"{tag} headline number {i} about topic {i % 4}",
                            str(i % 4 + 1), ["World", "Sports", "Business", "Sci/Tech"][i % 4]])


def write_artifact(artifact_path, data_dir):
    artifact_path = Path(artifact_path)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for name in ("ag-news-train.csv", "ag-news-test.csv"):
        with (Path(data_dir) / name).open(newline="", encoding="utf-8") as f:
            for row in list(csv.reader(f))[1:]:
                lines.append(json.dumps({"text": row[0], "label_name": row[2]}))
    artifact_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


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


class InboxCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="inbox-test-"))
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

    def submit(self, text, marker_spec, deadline=None):
        """Operator-side: append ONE line to the append-only queue."""
        line = {"text": text, "marker_spec": marker_spec, "deadline": deadline,
                "submitted_at": "2026-12-27T00:00:00-06:00"}
        with (self.tmp / inbox_mod.QUEUE_NAME).open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        return line

    def inbox(self, **cfgover):
        return inbox_mod.OperatorInbox(self.tmp, self.cfg(**cfgover),
                                       EventLedger(self.cfg(**cfgover), self.tmp))


# ---------------- (a) mid-segment delivery, no restart ----------------

class TestMidSegmentDelivery(InboxCase):
    def test_note_submitted_mid_run_appears_next_turn_no_restart(self):
        note_text = "OPERATOR NOTE: prefer short files for this run"

        def submit_then_clock(cfg, payload):
            # the run is IN PROGRESS (first generation) when the
            # operator submits through the append-only queue
            self.submit(note_text, {"kind": "file_exists", "path": "never.txt"})
            return action_gen("clock", {})

        rc, stub = self.run_script([submit_then_clock,
                                    action_gen("clock", {}),
                                    pause_gen()])
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(len(stub.payloads), 3)
        self.assertNotIn("op-0001", stub.payloads[0]["prompt"])
        nxt = stub.payloads[1]["prompt"]
        self.assertIn("op-0001", nxt)
        self.assertIn(note_text, nxt)
        recs = self.records()
        # NO restart: exactly one run, one run_id, one run_start
        self.assertEqual(len(self.of_type(recs, "run_start")), 1)
        self.assertEqual(len({r["run_id"] for r in recs}), 1)
        # delivered recorded with THAT turn's prompt_hash
        delivered = self.of_type(recs, "inbox_delivered")
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0]["instruction_id"], "op-0001")
        expected_hash = hashlib.sha256(nxt.encode("utf-8")).hexdigest()
        self.assertEqual(delivered[0]["prompt_hash"], expected_hash)


# ---------------- (b) three distinct states ----------------

class TestThreeStates(InboxCase):
    def test_delivered_acknowledged_satisfied_distinct_events(self):
        self.submit("Create the file ack-proof.txt",
                    {"kind": "file_exists", "path": "ack-proof.txt"})
        rc, stub = self.run_script([
            resp("I see op-0001 and I fully intend to do it. Trust me."),  # prose: NOT an ack
            action_gen("shell", {"command": "echo working on op-0001"}),   # ack: ID in an ACTION
            action_gen("write_file", {"path": "ack-proof.txt"}, body="done"),
            pause_gen()])
        self.assertEqual(rc, 0)
        recs = self.records()
        kinds = [r["type"] for r in recs]
        for t in ("inbox_submitted", "inbox_delivered", "inbox_acknowledged", "inbox_satisfied"):
            self.assertEqual(kinds.count(t), 1, f"{t} count != 1: {kinds.count(t)}")
        order = [kinds.index(t) for t in
                 ("inbox_delivered", "inbox_acknowledged", "inbox_satisfied")]
        self.assertEqual(order, sorted(order), "states recorded out of order")
        ack = self.of_type(recs, "inbox_acknowledged")[0]
        self.assertTrue(ack["evidence_ref"])
        sat = self.of_type(recs, "inbox_satisfied")[0]
        self.assertIn("checker_result", sat)

    def test_prose_narration_never_acknowledges(self):
        self.submit("Create the file ack-proof.txt",
                    {"kind": "file_exists", "path": "ack-proof.txt"})
        rc, stub = self.run_script([
            resp("op-0001 op-0001, mentioning the ID in prose, repeatedly"),
            pause_gen()])
        self.assertEqual(rc, 0)
        recs = self.records()
        self.assertEqual(self.of_type(recs, "inbox_acknowledged"), [])
        self.assertEqual(len(self.of_type(recs, "inbox_delivered")), 1)


# ---------------- (c) escalation, display only ----------------

class TestEscalation(InboxCase):
    def test_unsatisfied_past_deadline_escalates_no_reinjection(self):
        self.submit("Create the file never-created.txt",
                    {"kind": "file_exists", "path": "never-created.txt"},
                    deadline="2000-01-01T00:00:00+00:00")
        rc, stub = self.run_script([action_gen("clock", {}),
                                    action_gen("clock", {}),
                                    pause_gen()])
        self.assertEqual(rc, 0)
        recs = self.records()
        esc = self.of_type(recs, "inbox_escalated")
        self.assertEqual(len(esc), 1)
        self.assertEqual(esc[0]["instruction_id"], "op-0001")
        # appears in the operator surface / stats
        surface = json.loads((self.tmp / inbox_mod.SURFACE_NAME).read_text(encoding="utf-8"))
        self.assertEqual([e["instruction_id"] for e in surface["escalated"]], ["op-0001"])
        self.assertIn("op-0001", surface["pending"])
        # NO re-injection: claimed/delivered exactly once, never re-claimed
        self.assertEqual(len(self.of_type(recs, "inbox_delivered")), 1)
        self.assertEqual(len(self.of_type(recs, "inbox_submitted")), 1)
        state = json.loads((self.tmp / inbox_mod.STATE_NAME).read_text(encoding="utf-8"))
        self.assertEqual(state["instructions"]["op-0001"]["claim_count"], 1)
        self.assertTrue(state["instructions"]["op-0001"]["escalated"])
        self.assertFalse(state["instructions"]["op-0001"]["satisfied"])


# ---------------- (d) AGNEWS-1 ticket ----------------

class TestTicket(InboxCase):
    def _fixture(self, train_n=3000, test_n=1000):
        data_dir = self.tmp / "commons" / "data"
        write_agnews(data_dir, train_n, test_n)
        return data_dir

    def test_checker_counts_and_artifact(self):
        data_dir = self._fixture()
        artifact = self.tmp / "commons" / "work" / "agnews_preprocessed.jsonl"
        self.assertEqual(write_artifact(artifact, data_dir), 4000)
        r = inbox_mod.check_agnews_ticket(self.tmp, self.cfg())
        self.assertEqual(r["rows_train"], 3000)
        self.assertEqual(r["rows_test"], 1000)
        self.assertTrue(r["rows_ok"])
        self.assertTrue(r["artifact_ok"], r["detail"])

    def test_checker_rejects_bad_artifact(self):
        data_dir = self._fixture()
        artifact = self.tmp / "commons" / "work" / "agnews_preprocessed.jsonl"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text('{"text": "not from the data"}\n' * 4000, encoding="utf-8")
        r = inbox_mod.check_agnews_ticket(self.tmp, self.cfg())
        self.assertFalse(r["artifact_ok"])

    def test_ticket_runs_in_run_verdict_observed_then_satisfied(self):
        self._fixture()
        (self.tmp / "commons" / "gen_artifact.py").write_text(GEN_SCRIPT, encoding="utf-8")
        rc, stub = self.run_script([
            action_gen("clock", {}),
            action_gen("shell", {"command": "python3 commons/gen_artifact.py"}),
            action_gen("clock", {}),
            pause_gen()], agnews_ticket=True)
        self.assertEqual(rc, 0)
        # the verdict was injected as an observation the stub could see
        self.assertTrue(any("TICKET AGNEWS-1 verdict" in p["prompt"] for p in stub.payloads),
                        "no ticket verdict in any compiled prompt")
        self.assertTrue(any("AGNEWS-1" in p["prompt"] for p in stub.payloads))
        recs = self.records()
        tev = self.of_type(recs, "ticket_event")
        states = [e["state"] for e in tev]
        self.assertIn("open", states)
        self.assertIn("satisfied", states)
        sat = [e for e in tev if e["state"] == "satisfied"][0]
        self.assertTrue(sat["checker_result"]["artifact_ok"])
        self.assertEqual(sat["checker_result"]["rows_train"], 3000)
        self.assertEqual(sat["checker_result"]["rows_test"], 1000)
        self.assertTrue(self.of_type(recs, "inbox_satisfied"))

    def test_wrong_count_fixture_does_not_satisfy(self):
        data_dir = self._fixture(train_n=2999)
        artifact = self.tmp / "commons" / "work" / "agnews_preprocessed.jsonl"
        write_artifact(artifact, data_dir)
        # pad to 4000 lines so ONLY the row count is wrong
        with artifact.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"text": "train headline number 0 about topic 0",
                                "label_name": "World"}) + "\n")
        box = self.inbox(agnews_ticket=True)
        box.register_agnews_ticket()
        obs = box.run_ticket_check()
        self.assertIsNotNone(obs)
        self.assertIn("rows_train=2999", obs)
        recs = self.records()
        tev = self.of_type(recs, "ticket_event")
        self.assertNotIn("satisfied", [e["state"] for e in tev])
        self.assertEqual(self.of_type(recs, "inbox_satisfied"), [])
        r = inbox_mod.check_agnews_ticket(self.tmp, self.cfg())
        self.assertEqual(r["rows_train"], 2999)
        self.assertFalse(r["rows_ok"])

    def test_blocked_is_reachable_terminal_state(self):
        # no commons data at all -> blocked, recorded, terminal
        box = self.inbox(agnews_ticket=True)
        box.register_agnews_ticket()
        obs = box.run_ticket_check()
        self.assertIn("BLOCKED", obs)
        recs = self.records()
        tev = self.of_type(recs, "ticket_event")
        self.assertEqual(tev[-1]["state"], "blocked")
        self.assertIsNone(box.run_ticket_check())  # terminal: no more verdicts
        self.assertEqual([e["state"] for e in self.of_type(self.records(), "ticket_event")].count("blocked"), 1)


# ---------------- operator_request tool ----------------

class TestOperatorRequest(InboxCase):
    def test_operator_request_tool_surfaces_immediately(self):
        rc, stub = self.run_script([
            action_gen("operator_request", {"text": "Please confirm the output format"}),
            pause_gen()])
        self.assertEqual(rc, 0)
        outbox = (self.tmp / inbox_mod.OUTBOX_NAME).read_text(encoding="utf-8")
        self.assertIn("Please confirm the output format", outbox)
        recs = self.records()
        reqs = self.of_type(recs, "operator_request")
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["text"], "Please confirm the output format")
        self.assertTrue(any(r.get("tool") == "operator_request"
                            for r in self.of_type(recs, "executed")))
        # validation: missing text is a validation problem, not a crash
        prob = gateway.validate_gateway_call("operator_request", {}, self.cfg())
        self.assertIsNotNone(prob)
        self.assertIn("operator_request", gateway.ACTION_FORMAT_SPEC)


# ---------------- (e) actuator audit ----------------

ACTUATOR_PATTERNS = [
    r"enable_tool", r"disable_tool", r"tool_enabled", r"tool_disabled",
    r"tools_enabled", r"disabled_tools", r"enabled_tools",
    r"toggle_tool", r"force_task", r"forced_task", r"assign_task",
    r"budget_override", r"override_budget", r"actuator",
]


class TestActuatorAudit(InboxCase):
    def test_no_actuator_machinery_in_v2_sources_or_config(self):
        # NOTE: this test file is NOT scanned (it names the patterns);
        # the scanned set is exactly the task's: the four v2 sources.
        for name in ("gateway.py", "compiler.py", "inbox.py", "events.py"):
            src = (SRC / name).read_text(encoding="utf-8")
            for pat in ACTUATOR_PATTERNS:
                if pat == "actuator":
                    # the word may appear ONLY in absence statements
                    for line in src.splitlines():
                        if "actuator" in line.lower():
                            self.assertTrue(
                                any(w in line.lower() for w in
                                    ("no ", "none", "absence", "unbuilt", "not built")),
                                f"{name}: 'actuator' outside an absence statement: {line}")
                    continue
                self.assertIsNone(re.search(pat, src),
                                  f"{name} matches actuator pattern {pat!r}")
        cfg = json.loads((SRC / "config.json").read_text(encoding="utf-8"))
        for key in cfg:
            for pat in ACTUATOR_PATTERNS:
                self.assertIsNone(re.search(pat, key),
                                  f"config key {key!r} matches {pat!r}")
        # and the gateway tool table carries no toggle-shaped tool
        for tool in gateway.ALL_TOOL_NAMES:
            for pat in ACTUATOR_PATTERNS:
                self.assertIsNone(re.search(pat, tool), f"tool {tool!r} matches {pat!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
