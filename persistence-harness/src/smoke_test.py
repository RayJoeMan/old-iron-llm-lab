#!/usr/bin/env python3
"""Smoke test WITHOUT a real model.

Starts a mock OpenAI-compatible server on an ephemeral port:
  call 1 -> one scripted tool call: shell `echo hello-persistence`
  call 2 -> plain text "Smoke complete."
Then runs loop.py as a subprocess with max_iterations=2 and a temp config,
and verifies the archive contains the tool call, its result, and the text.
Exits 0 on PASS, 1 on FAIL. Cleans its records out of the real archive? No:
it points the loop at the real archive (HOME is loop.py's dir) — records are
tagged by the mock content, which is exactly what we verify. Run count is 2
iterations, so pollution is two turns, clearly labelled 'Smoke complete.'
"""
import json, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path(__file__).resolve().parent
calls = {"n": 0}

class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0)); self.rfile.read(length)
        calls["n"] += 1
        if calls["n"] == 1:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_smoke_1", "type": "function",
                 "function": {"name": "shell", "arguments": json.dumps({"command": "echo hello-persistence"})}}]}
            finish = "tool_calls"
        else:
            msg = {"role": "assistant", "content": "Smoke complete."}
            finish = "stop"
        body = json.dumps({"id": "mock-1", "object": "chat.completion",
                           "choices": [{"index": 0, "message": msg, "finish_reason": finish}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cfg = json.loads((HOME / "config.json").read_text())
    cfg.update({"server_url": f"http://127.0.0.1:{port}/v1", "model": "mock-model",
                "max_iterations": 2, "wall_clock_budget_hours": 0.1})
    tmp_cfg = HOME / "config.smoke.json"
    tmp_cfg.write_text(json.dumps(cfg, indent=2))
    archive = HOME / "archive" / "archive.jsonl"
    before = archive.read_text().count("\n") if archive.exists() else 0
    try:
        r = subprocess.run([sys.executable, str(HOME / "loop.py"), "--config", str(tmp_cfg)],
                           capture_output=True, text=True, timeout=120, cwd=HOME)
    finally:
        server.shutdown(); tmp_cfg.unlink(missing_ok=True)
    print(r.stdout); print(r.stderr, file=sys.stderr)
    new = archive.read_text().splitlines()[before:] if archive.exists() else []
    blob = "\n".join(new)
    checks = {
        "loop exited 0": r.returncode == 0,
        "mock got 2 calls": calls["n"] == 2,
        "tool_call archived (shell)": '"tool_call"' in blob and '"shell"' in blob,
        "tool result contains hello-persistence": "hello-persistence" in blob,
        "assistant text archived": "Smoke complete." in blob,
        "wall-clock prefix archived": "[Wall clock:" in blob,
        "run_end archived": '"run_end"' in blob,
    }
    for k, v in checks.items(): print(f"{'PASS' if v else 'FAIL'}  {k}")
    ok = all(checks.values())
    print("SMOKE TEST:", "PASS" if ok else "FAIL")
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
