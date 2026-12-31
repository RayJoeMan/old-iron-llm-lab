#!/usr/bin/env python3
"""Desk tests for knee_probe.py (unittest, stdlib only).

Local stub server (pattern after recovery_tests.py's stub: stdlib
http.server speaking the llama.cpp /completion + /tokenize shapes)
with depth-dependent scripted behavior:

- /tokenize returns len(text)//4 tokens (the recovery stub's shape).
- /completion measures the prompt the same way, then:
  * soak prompts (KNEE-PROBE-SOAK marker): always a well-formed clock
    action, with scripted timings — prompt_ms falls 600 -> 100 across
    the six soak requests, cache_n rises 0 -> 500;
  * the second ladder request overall: a truncated write_file
    (stopped_limit true) — exactly one truncated response;
  * measured depth >= 4500 tokens: malformed (plain prose, no action
    header -> no_action, a malformed class);
  * otherwise: a well-formed long write_file.

Verifies: rate-table math, truncation exclusion from `completed`,
ceiling-proposal logic on the scripted curve, skipped_by_window
arithmetic at the default window, soak accounting over the scripted
timings, and the contract field set / seed discipline of the requests
the driver actually sent.
"""
import json, socket, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

import knee_probe

WELL_FORMED = ('```action\n{"tool": "write_file", "path": "knee-probe-report.md"}\n```\n'
               "# Report\n\nOverview section with substantive body text.\n")
MALFORMED = "I have reviewed everything and here is my report in plain prose."
TRUNCATED = ('```action\n{"tool": "write_file", "path": "knee-probe-report.md"}\n```\n'
             "# Report\n\nOverview section that runs into the token limit mid-")
CLOCK = '```action\n{"tool": "clock"}\n```'
MALFORMED_ABOVE = 4500


class _Stub:
    def __init__(self):
        self.lock = threading.Lock()
        self.ladder_count = 0
        self.soak_count = 0
        self.requests = []

    def handle_completion(self, payload):
        prompt = payload.get("prompt") or ""
        prompt_tokens = max(1, len(prompt) // 4)
        with self.lock:
            self.requests.append(payload)
            if "KNEE-PROBE-SOAK" in prompt:
                i = self.soak_count
                self.soak_count += 1
                timings = {"prompt_n": prompt_tokens, "predicted_n": 5,
                           "prompt_ms": 600 - 100 * i, "cache_n": 100 * i}
                return {"content": CLOCK, "stopped_eos": True,
                        "stopped_limit": False, "stopped_word": False,
                        "timings": timings}
            idx = self.ladder_count
            self.ladder_count += 1
        timings = {"prompt_n": prompt_tokens, "predicted_n": 12,
                   "prompt_ms": 100, "cache_n": 0}
        if idx == 1:
            return {"content": TRUNCATED, "stopped_eos": False,
                    "stopped_limit": True, "stopped_word": False,
                    "timings": timings}
        if prompt_tokens >= MALFORMED_ABOVE:
            return {"content": MALFORMED, "stopped_eos": True,
                    "stopped_limit": False, "stopped_word": False,
                    "timings": timings}
        return {"content": WELL_FORMED, "stopped_eos": True,
                "stopped_limit": False, "stopped_word": False,
                "timings": timings}


def make_handler(stub):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send_json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                payload = {}
            if self.path == "/tokenize":
                text = payload.get("content") or ""
                return self._send_json(200, {"tokens": [0] * max(1, len(text) // 4)})
            if self.path == "/completion":
                return self._send_json(200, stub.handle_completion(payload))
            return self._send_json(404, {"error": "not found"})

    return Handler


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class TestPureAccounting(unittest.TestCase):
    def test_window_arithmetic_default_window(self):
        skip = knee_probe.window_check(16000, 16384)
        self.assertFalse(skip["runs"])
        self.assertEqual(skip["total"], 18304)
        self.assertIn("16000 + 2048", skip["arithmetic"])
        self.assertIn("> 16384", skip["arithmetic"])
        runs = knee_probe.window_check(14000, 16384)
        self.assertTrue(runs["runs"])
        self.assertEqual(runs["total"], 16304)

    def test_summarize_math_and_exclusions(self):
        recs = [
            {"measured_depth": 3000, "server_error": False,
             "finish_class": "eos", "parse_kind": "candidate"},
            {"measured_depth": 3000, "server_error": False,
             "finish_class": "truncation", "parse_kind": "truncation"},
            {"measured_depth": 3000, "server_error": False,
             "finish_class": "eos", "parse_kind": "parse_failure"},
            {"measured_depth": 3000, "server_error": True,
             "finish_class": None, "parse_kind": "server_error"},
        ]
        s = knee_probe.summarize_depth(3000, recs)
        self.assertEqual(s["n"], 4)
        self.assertEqual(s["completed"], 2)          # truncated + server error excluded
        self.assertEqual(s["malformed"], 1)
        self.assertEqual(s["malformed_rate"], 0.5)
        self.assertEqual(s["truncated"], 1)
        self.assertEqual(s["truncation_rate"], 0.25)
        self.assertEqual(s["server_errors"], 1)
        self.assertEqual(s["measured_mean"], 3000)

    def _summ(self, depth, rate):
        return {"target_depth": depth, "malformed_rate": rate}

    def test_ceiling_all_qualify_proposes_largest(self):
        c = knee_probe.propose_ceiling(
            [self._summ(2000, 0.10), self._summ(4000, 0.05), self._summ(6000, 0.10)])
        # threshold = max(shallow 0.10, 0.05) = 0.10; all qualify
        self.assertEqual(c["proposed_ceiling"], 6000)
        self.assertEqual(c["shallow_baseline"], 0.10)
        self.assertEqual(c["threshold"], 0.10)

    def test_ceiling_none_beyond_smallest(self):
        c = knee_probe.propose_ceiling(
            [self._summ(2000, 0.0), self._summ(4000, 0.5), self._summ(6000, 1.0)])
        self.assertEqual(c["proposed_ceiling"], 2000)
        self.assertEqual(c["threshold"], 0.05)

    def test_ceiling_floor_005(self):
        c = knee_probe.propose_ceiling(
            [self._summ(2000, 0.0), self._summ(4000, 0.04), self._summ(6000, 0.06)])
        self.assertEqual(c["proposed_ceiling"], 4000)


class TestProbeAgainstStub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stub = _Stub()
        cls.server = ThreadingHTTPServer(("127.0.0.1", free_port()),
                                         make_handler(cls.stub))
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.tmp = tempfile.TemporaryDirectory()
        cls.result = knee_probe.run_probe(
            cls.url, "stubweights", cls.tmp.name,
            depths=[3000, 5000, 7000], per_depth=3, window=16384,
            seed_base=20261227, temperature=0.7, timeout=30)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def test_rate_table_on_scripted_curve(self):
        by_depth = {s["target_depth"]: s for s in self.result["depth_summaries"]}
        low = by_depth[3000]
        self.assertEqual(low["n"], 3)
        self.assertEqual(low["completed"], 2)        # one truncated excluded
        self.assertEqual(low["truncated"], 1)
        self.assertAlmostEqual(low["truncation_rate"], 1 / 3)
        self.assertEqual(low["malformed_rate"], 0.0)
        self.assertEqual(low["server_errors"], 0)
        for d in (5000, 7000):
            self.assertEqual(by_depth[d]["completed"], 3)
            self.assertEqual(by_depth[d]["malformed_rate"], 1.0)

    def test_measured_depths_within_tolerance(self):
        for s in self.result["depth_summaries"]:
            self.assertIsNotNone(s["measured_mean"])
            self.assertLessEqual(abs(s["measured_mean"] - s["target_depth"]),
                                 0.075 * s["target_depth"])

    def test_ceiling_proposal_on_scripted_curve(self):
        c = self.result["ceiling_proposal"]
        self.assertEqual(c["shallow_baseline"], 0.0)
        self.assertEqual(c["threshold"], 0.05)
        self.assertEqual(c["proposed_ceiling"], 3000)
        self.assertIn("shallow_baseline = malformed_rate at the smallest RUN depth",
                      self.result["ceiling_method"])

    def test_no_skips_at_these_depths(self):
        self.assertEqual(self.result["skipped"], [])

    def test_request_contract_and_seeds(self):
        reqs = self.stub.requests
        self.assertEqual(len(reqs), 9 + 6)
        for r in reqs:
            self.assertEqual(set(r.keys()),
                             {"prompt", "temperature", "seed", "n_predict",
                              "stop", "cache_prompt"})
            self.assertNotIn("grammar", r)
            self.assertEqual(r["n_predict"], 2048)
            self.assertTrue(r["cache_prompt"])
        seeds = [r["seed"] for r in reqs]
        self.assertEqual(seeds, [20261227 + i for i in range(15)])

    def test_soak_accounting(self):
        soak = self.result["soak"]
        reqs = soak["requests"]
        self.assertEqual(len(reqs), 6)
        self.assertEqual([r["prompt_ms"] for r in reqs],
                         [600, 500, 400, 300, 200, 100])
        self.assertEqual([r["cache_n"] for r in reqs], [0, 100, 200, 300, 400, 500])
        prompt_ns = [r["prompt_n"] for r in reqs]
        self.assertEqual(prompt_ns, sorted(prompt_ns))  # append-only growth
        self.assertTrue(all(r["parse_kind"] == "candidate" for r in reqs))
        ss = soak["summary"]
        self.assertEqual(ss["first_prompt_ms"], 600)
        self.assertEqual(ss["last_prompt_ms"], 100)
        self.assertEqual(ss["prompt_ms_delta"], -500)
        self.assertAlmostEqual(ss["prompt_ms_ratio_last_over_first"], 100 / 600)

    def test_outputs_written(self):
        out = Path(self.tmp.name)
        data = json.loads((out / "knee-stubweights.json").read_text(encoding="utf-8"))
        self.assertEqual(data["weights_label"], "stubweights")
        md = (out / "knee-stubweights.md").read_text(encoding="utf-8")
        self.assertIn("## Ceiling proposal", md)
        self.assertIn("proposed_ceiling = 3000", md)
        self.assertIn("## Prefix-cache soak", md)
        raw = list((out / "raw").glob("*.txt"))
        self.assertEqual(len(raw), 15)


class TestSkippedByWindowEndToEnd(unittest.TestCase):
    def test_16000_skips_at_default_window(self):
        # Point the probe at a dead port: the 16000 point must be
        # recorded skipped_by_window WITHOUT any generation attempt.
        result = knee_probe.run_probe(
            "http://127.0.0.1:1", "deadweights", tempfile.mkdtemp(),
            depths=[16000], per_depth=1, window=16384, timeout=5,
            soak_requests=0)
        self.assertEqual(len(result["skipped"]), 1)
        sk = result["skipped"][0]
        self.assertEqual(sk["status"], "skipped_by_window")
        self.assertIn("18304", sk["arithmetic"])
        self.assertEqual(result["generations"], [])
        self.assertEqual(result["depth_summaries"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
