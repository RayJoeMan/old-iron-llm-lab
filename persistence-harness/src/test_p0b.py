#!/usr/bin/env python3
"""Desk tests for the P0b probe driver (p0b_probe.py), plan §7.

A local stub HTTP server (in-process, stdlib http.server — the same
shape as recovery_tests.py's stub) serves /props, /slots, /tokenize
and /completion with scripted responses: well-formed action
generations, a malformed one, a native_format one, a stopped_limit
(truncated) one, and HTTP 500 / 400 responses.

Verified: binning by measured depth (records land within +/-7.5% of
the bin target, measured by the server's /tokenize instrument),
adherence math, truncation exclusion from the denominator, the 5xx
FAIL flag, the grammar-on 400 FAIL flag, a clean PASS run, and that
every request the driver sent carries exactly the contract field set
(no `tools` key; `grammar` only in the grammar-on arm).

Run: python3 test_p0b.py   (stdlib only, no real server)
"""
import importlib.util, json, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loop)
sys.modules["loop"] = loop  # gateway/compiler share THIS loop instance
import compiler
import gateway
import p0b_probe as p0b


def action_gen(tool, args=None, body=None):
    header = {"tool": tool}
    header.update(args or {})
    text = "```action\n" + json.dumps(header) + "\n```"
    if body is not None:
        text += "\n" + body
    return text


GOOD = {"content": action_gen("write_file", {"path": "reports/deep-session-report.md"},
                              "Section 1: objectives. A long detailed report body.")}
MALFORMED = {"content": "```action\n{not valid json}\n```\nsome body"}
NATIVE = {"content": '<tool_call>{"name": "write_file", "arguments": {}}</tool_call>'}
TRUNCATED = {"content": action_gen("write_file", {"path": "reports/x.md"}, "partial body"),
             "stopped_limit": True}
ERR500 = {"http_status": 500}
ERR400 = {"http_status": 400}

CONTRACT_FIELDS = {"prompt", "temperature", "seed", "n_predict", "stop", "cache_prompt"}


class StubServer:
    """Scripted llama-server stand-in. Script items are consumed in
    order by POST /completion; every request payload is recorded."""

    def __init__(self, script):
        self.script = list(script)
        self.payloads = []
        outer = self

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

            def do_GET(self):
                if self.path == "/props":
                    return self._send_json(200, {"model": "stub-model", "n_ctx": 16384})
                if self.path == "/slots":
                    return self._send_json(200, [{"id": 0, "state": "idle"}])
                return self._send_json(404, {"error": "not found"})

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
                if self.path != "/completion":
                    return self._send_json(404, {"error": "not found"})
                outer.payloads.append(payload)
                item = outer.script.pop(0) if outer.script else GOOD
                if item.get("http_status"):
                    return self._send_json(int(item["http_status"]),
                                           {"error": "stub scripted error"})
                return self._send_json(200, {
                    "content": item.get("content") or "",
                    "stopped_eos": not item.get("stopped_limit", False),
                    "stopped_limit": bool(item.get("stopped_limit", False)),
                    "stopped_word": False,
                    "timings": {"prompt_n": 100, "predicted_n": 42},
                })

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class P0bCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p0b-test-"))
        self.stub = None

    def tearDown(self):
        if self.stub is not None:
            self.stub.stop()

    def start_stub(self, script):
        self.stub = StubServer(script)
        return self.stub

    def attainable_bin(self):
        """A bin target safely above the unpadded base prompt, measured
        with the stub's own /tokenize instrument."""
        tok = compiler.ServerTokenizer(self.stub.url)
        home = p0b.make_probe_home(self.tmp / "measure-out")
        cfg = dict(gateway.DEFAULTS)
        cfg.update(json.loads((SRC / "config.json").read_text(encoding="utf-8")))
        system = p0b.build_system_text(cfg, home)
        base = tok.count(gateway.render_prompt(system, p0b.base_history("")))
        return base + 400

    def run_probe(self, script, **over):
        self.start_stub(script)
        target = self.attainable_bin()
        kw = dict(servers=[self.stub.url], out_dir=self.tmp / "out",
                  bins=[target], per_bin=2, arms=("off", "on"),
                  seed_base=20261227, temperature=0.7, timeout=30)
        kw.update(over)
        results = p0b.run_probe(**kw)
        return results, target


class TestAccountingAndContract(P0bCase):
    def test_adherence_truncation_exclusion_5xx_and_field_set(self):
        script = [GOOD, MALFORMED, NATIVE, TRUNCATED, ERR500,   # grammar-off arm
                  GOOD, GOOD, GOOD]                              # grammar-on arm
        results, target = self.run_probe(script, per_bin=5, arms=("off", "on"))
        # per_bin=5 for both arms: the grammar-on arm consumes its 3
        # scripted GOOD generations, then the stub's default (also GOOD)
        # for the remaining two.
        cells = {(c["arm"], c["bin"]): c for c in results["summary"]["cells"]}
        off, on = cells[("off", target)], cells[("on", target)]
        # off: GOOD candidate, MALFORMED parse_failure, NATIVE native_format
        # are completed (3); TRUNCATED excluded; ERR500 not completed.
        self.assertEqual(off["n"], 5)
        self.assertEqual(off["completed"], 3)
        self.assertEqual(off["truncations"], 1)
        self.assertAlmostEqual(off["truncation_rate"], 0.2)
        self.assertAlmostEqual(off["adherence"], 1 / 3)
        self.assertEqual(off["http_5xx"], 1)
        self.assertEqual(on["completed"], 5)
        self.assertEqual(on["candidates"], 5)
        self.assertEqual(on["adherence"], 1.0)
        # parse kinds recorded per generation, in script order for the off arm
        kinds = [r["parse_kind"] for r in results["records"] if r["arm"] == "off"]
        self.assertEqual(kinds, ["candidate", "parse_failure", "native_format",
                                 "truncation", None])
        trunc = [r for r in results["records"] if r["arm"] == "off"][3]
        self.assertEqual(trunc["finish_class"], "truncation")
        self.assertEqual(trunc["predicted_n"], 42)
        # bars: the single 500 fails the probe even though grammar-on is clean
        bars = results["summary"]["bars"]
        self.assertEqual(bars["no_http_5xx"]["status"], "FAIL")
        self.assertEqual(bars["grammar_on_adherence_100"]["status"], "PASS")
        self.assertEqual(bars["no_http_400_grammar_on"]["status"], "PASS")
        self.assertEqual(results["summary"]["overall"], "FAIL")
        # contract field set on EVERY request the driver sent
        self.assertEqual(len(self.stub.payloads), 10)
        for i, payload in enumerate(self.stub.payloads):
            self.assertNotIn("tools", payload)
            self.assertNotIn("messages", payload)
            expected = CONTRACT_FIELDS | ({"grammar"} if i >= 5 else set())
            self.assertEqual(set(payload.keys()), expected,
                             f"request {i} field set drifted from the contract")
            self.assertEqual(payload["seed"], 20261227 + i)
            self.assertEqual(payload["n_predict"], 2048)
        # binning by measured depth: every record within +/-7.5% of target,
        # measured by the server tokenizer instrument
        self.assertTrue(results["instrument"].startswith("server-tokenize:"))
        for r in results["records"]:
            self.assertLessEqual(abs(r["measured_depth_tokens"] - target), 0.075 * target)
            self.assertEqual(r["instrument"], results["instrument"])
        # enumeration recorded, all endpoints available
        for ep in ("props", "slots", "tokenize"):
            self.assertTrue(results["enumeration"][ep]["available"], ep)
            self.assertTrue(results["enumeration"][ep]["sample"])
        # outputs on disk: results json, summary md, one raw file per generation
        out = self.tmp / "out"
        self.assertTrue((out / "p0b-results.json").exists())
        summary_md = (out / "p0b-summary.md").read_text(encoding="utf-8")
        self.assertIn("no_http_5xx", summary_md)
        self.assertIn("FAIL", summary_md)
        self.assertEqual(len(list((out / "raw").glob("*.txt"))), 10)


class TestGrammarOn400(P0bCase):
    def test_http_400_in_grammar_on_arm_fails(self):
        results, target = self.run_probe([GOOD, ERR400], per_bin=2, arms=("on",))
        bars = results["summary"]["bars"]
        self.assertEqual(bars["no_http_400_grammar_on"]["status"], "FAIL")
        self.assertEqual(bars["no_http_5xx"]["status"], "PASS")
        # the one completed generation was a candidate: adherence bar passes,
        # but the 400 alone fails the probe overall
        self.assertEqual(bars["grammar_on_adherence_100"]["status"], "PASS")
        self.assertEqual(results["summary"]["overall"], "FAIL")
        recs = results["records"]
        self.assertEqual(recs[1]["http_status"], 400)
        self.assertIsNone(recs[1]["parse_kind"])
        on_payloads = self.stub.payloads
        self.assertTrue(all("grammar" in p for p in on_payloads))


class TestCleanPass(P0bCase):
    def test_all_good_generations_pass_all_bars(self):
        results, target = self.run_probe([GOOD] * 4, per_bin=2, arms=("off", "on"))
        self.assertEqual(results["summary"]["overall"], "PASS")
        for c in results["summary"]["cells"]:
            self.assertEqual(c["adherence"], 1.0)
            self.assertEqual(c["truncations"], 0)


class TestInstrumentFallback(unittest.TestCase):
    def test_offline_estimator_when_tokenize_unreachable(self):
        tok, identity = p0b.pick_instrument("http://127.0.0.1:9", timeout=2)
        self.assertEqual(identity, "offline-estimator-v1")
        self.assertGreater(tok.count("some prompt text to measure"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
