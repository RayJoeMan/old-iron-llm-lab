#!/usr/bin/env python3
"""End-to-end recovery drivers (G0 recovery prong, plan §9.2).

Real HTTP, real subprocesses, local stub server:

- The stub model server (stdlib http.server, run as a subprocess)
  speaks the llama.cpp /completion shape well enough for
  gateway.run_gateway: it returns scripted fenced actions from a
  script file (JSON), records every request's field set in a state
  file, and can be killed and restarted on the same port (its script
  index persists in the state file). It also serves /tokenize.

- R1 (loop kill): start run_gateway (subprocess) against the stub,
  let it promote a checkpoint (driven by the repetition-guard policy
  path: the stub repeats one write until the policy intervention
  promotes a checkpoint), SIGKILL the loop mid-segment, plant a
  suspect checkpoint file (a promoted file with no ledger event — the
  documented crash-between-write-and-ledger case), restart the loop
  (the runner first runs compiler.reconcile, the Step 2 restart
  semantics), and assert: resume from the last promoted checkpoint, a
  `reconciliation` event exists naming the quarantined suspect, and
  no budget re-grant (the persisted run clock's budget end is
  unchanged across the restart).

- R2 (server kill): kill the stub mid-run; assert the loop classifies
  server_unreachable, backs off, and waits or stops cleanly — no
  traceback, no unbounded spin (bounded wall time) — and on the
  server's return either resumes (new executed actions) or has
  already stopped cleanly with a terminal event.

The same drivers re-run against the real llama-server in the box
phase by pointing --server-url / the loop config at it (the stub is
only the desk-phase stand-in).

Stdlib only. loop.py is not modified.
"""
import json, os, signal, socket, subprocess, sys, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

PAUSE_GEN = ('```action\n{"tool": "pause", "minutes": 9999}\n```')
# v3 (surface lane): the clock tool is deleted; the heartbeat action
# is wait(0) -- a header-only action that executes and sleeps nothing.
CLOCK_GEN = '```action\n{"tool": "wait", "minutes": 0}\n```'


def action_gen(tool, args=None, body=None):
    header = {"tool": tool}
    header.update(args or {})
    text = "```action\n" + json.dumps(header) + "\n```"
    if body is not None:
        text += "\n" + body
    return text


# ---------------- stub model server ----------------

class _StubState:
    def __init__(self, script_path, state_path):
        self.script_path = Path(script_path)
        self.state_path = Path(state_path)
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.state = {"index": 0, "requests": []}
        self.script = json.loads(self.script_path.read_text(encoding="utf-8"))

    def next_item(self, payload):
        self.state["requests"].append({
            "keys": sorted(payload.keys()),
            "has_tools": "tools" in payload,
            "prompt_chars": len(payload.get("prompt") or ""),
        })
        idx = int(self.state["index"])
        self.state["index"] = idx + 1
        self._save()
        responses = self.script.get("responses") or []
        if idx < len(responses):
            return responses[idx]
        return self.script.get("default") or {"content": PAUSE_GEN}

    def _save(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        os.replace(tmp, self.state_path)


def make_stub_handler(script_path, state_path):
    state = _StubState(script_path, state_path)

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
            if self.path == "/health":
                return self._send_json(200, {"status": "ok"})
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
            item = state.next_item(payload)
            if item.get("delay"):
                time.sleep(float(item["delay"]))
            if item.get("http_status"):
                return self._send_json(int(item["http_status"]),
                                       {"error": "stub scripted error"})
            content = item.get("content")
            if content is None and item.get("content_file"):
                content = Path(item["content_file"]).read_text(encoding="utf-8")
            return self._send_json(200, {
                "content": content if content is not None else PAUSE_GEN,
                "stopped_eos": not item.get("stopped_limit", False),
                "stopped_limit": bool(item.get("stopped_limit", False)),
                "stopped_word": False,
                "timings": {"prompt_n": 100, "predicted_n": 10},
            })

    return Handler


def serve_stub(port, script_path, state_path):
    server = ThreadingHTTPServer(("127.0.0.1", int(port)),
                                 make_stub_handler(script_path, state_path))
    server.daemon_threads = True
    print(f"stub listening on 127.0.0.1:{port}", flush=True)
    server.serve_forever()


class StubProcess:
    """The stub server as a killable/restartable subprocess."""

    def __init__(self, workdir, script, port=None):
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.script_path = self.workdir / "stub_script.json"
        self.state_path = self.workdir / "stub_state.json"
        self.script_path.write_text(json.dumps(script), encoding="utf-8")
        self.port = port or free_port()
        self.proc = None
        self.log_path = self.workdir / "stub.log"

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        log = self.log_path.open("ab")
        self.proc = subprocess.Popen(
            [sys.executable, str(SRC / "recovery_tests.py"), "serve",
             "--port", str(self.port), "--script", str(self.script_path),
             "--state", str(self.state_path)],
            stdout=log, stderr=subprocess.STDOUT)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=2) as r:
                    if r.status == 200:
                        return self
            except Exception:
                pass
            if self.proc.poll() is not None:
                raise RuntimeError(f"stub exited early: {self.log_path.read_text(errors='replace')}")
            time.sleep(0.1)
        raise RuntimeError("stub did not become healthy in 15s")

    def kill(self, sig=signal.SIGKILL):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(sig)
            self.proc.wait(timeout=10)

    def restart(self):
        self.kill()
        return self.start()

    def state(self):
        if self.state_path.exists():
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        return {"index": 0, "requests": []}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---------------- loop subprocess ----------------

def loop_cfg(server_url, **over):
    import gateway
    cfg = dict(gateway.DEFAULTS)
    cfg_file = SRC / "config.json"
    if cfg_file.exists():
        cfg.update(json.loads(cfg_file.read_text(encoding="utf-8")))
    cfg.update({
        "server_url": server_url,
        "wall_clock_budget_hours": 1,
        "max_iterations": 500,
        "error_backoff_base_seconds": 0,
        "error_backoff_max_seconds": 0,
        "request_timeout_seconds": 10,
    })
    cfg.update(over)
    return cfg


def write_home(home, cfg):
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    (home / "OPENING_PROMPT.md").write_text(
        (SRC / "OPENING_PROMPT.md").read_text(encoding="utf-8"), encoding="utf-8")
    (home / "loop_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return home


class LoopProcess:
    def __init__(self, home, reconcile=False):
        self.home = Path(home)
        self.reconcile = reconcile
        self.proc = None
        self.out_path = self.home / "loop_stdout.log"
        self.err_path = self.home / "loop_stderr.log"

    def start(self):
        out = self.out_path.open("ab")
        err = self.err_path.open("ab")
        cmd = [sys.executable, str(SRC / "recovery_tests.py"), "run-loop",
               "--home", str(self.home)]
        if self.reconcile:
            cmd.append("--reconcile")
        self.proc = subprocess.Popen(cmd, stdout=out, stderr=err,
                                     env={**os.environ, "PYTHONUNBUFFERED": "1"})
        return self

    def poll(self):
        return self.proc.poll() if self.proc else None

    def kill(self, sig=signal.SIGKILL):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(sig)
            self.proc.wait(timeout=10)

    def wait(self, timeout=60):
        return self.proc.wait(timeout=timeout)

    def stderr_text(self):
        return self.err_path.read_text(encoding="utf-8", errors="replace") if self.err_path.exists() else ""


def run_loop_subprocess(home, reconcile=False):
    """The run-loop entry point executed in the subprocess: optionally
    reconcile (Step 2 restart semantics), then run the v2 gateway loop."""
    home = Path(home)
    cfg = json.loads((home / "loop_config.json").read_text(encoding="utf-8"))
    import gateway
    from events import EventLedger
    if reconcile:
        import compiler
        ledger = EventLedger(cfg, home)
        result = compiler.reconcile(home, cfg, ledger)
        print("RECONCILE " + json.dumps(result, default=str), flush=True)
    return gateway.run_gateway(cfg, home)


# ---------------- ledger polling helpers ----------------

def read_ledger(home):
    p = Path(home) / "archive" / "events.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            pass  # a torn final line mid-write is expected under SIGKILL
    return out


def wait_for(predicate, timeout=30, interval=0.1, desc="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = predicate()
        if v:
            return v
        time.sleep(interval)
    raise TimeoutError(f"timed out after {timeout}s waiting for {desc}")


# ---------------- R1: kill the loop mid-segment ----------------

def run_r1(workdir):
    """Returns a result dict with per-assertion booleans."""
    workdir = Path(workdir)
    home = workdir / "home"
    stub = StubProcess(workdir, {
        "responses": [ {"content": action_gen("write_file", {"path": "r1.txt"}, "same content")}
                       for _ in range(40)],
        "default": {"content": CLOCK_GEN, "delay": 0.05},
    }).start()
    cfg = loop_cfg(stub.url)
    write_home(home, cfg)
    result = {"test": "R1_loop_kill_resume"}
    loop1 = LoopProcess(home).start()
    try:
        promoted = wait_for(
            lambda: [r for r in read_ledger(home) if r.get("type") == "checkpoint_promoted"] or None,
            timeout=40, desc="checkpoint_promoted in ledger")
        last_promoted = promoted[-1].get("checkpoint_id")
        result["checkpoint_promoted_before_kill"] = last_promoted
        clock_before = json.loads((home / "run_clock.json").read_text(encoding="utf-8"))
        run_starts_before = [r for r in read_ledger(home) if r.get("type") == "run_start"]
        budget_end_before = run_starts_before[-1].get("budget_end_epoch")
        loop1.kill(signal.SIGKILL)  # mid-segment, unannounced
        result["loop_killed"] = True
        # Plant the documented crash artifact: a promoted checkpoint
        # file with NO ledger checkpoint_promoted event (crash between
        # the promotion write and the ledger flush, plan §4).
        orphan = home / "checkpoints" / "promoted" / "ckpt-orphan.json"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text(json.dumps({"checkpoint_id": "ckpt-orphan",
                                      "parts": {"part-1": "suspect"},
                                      "author": "agent"}), encoding="utf-8")
        # Restart WITHOUT the runner's explicit pre-reconcile: the
        # shipped run_gateway reconciles at its own startup (plan §4 —
        # on restart THE LOOP reconciles), and this test exercises that
        # shipped path, not a driver wrapper.
        loop2 = LoopProcess(home).start()
        try:
            recon = wait_for(
                lambda: [r for r in read_ledger(home) if r.get("type") == "reconciliation"] or None,
                timeout=40, desc="reconciliation event after restart")
            result["reconciliation_event"] = recon[-1]
            result["resume_from_last_promoted"] = (
                recon[-1].get("resumed_from") == last_promoted)
            result["suspect_quarantined"] = (
                "ckpt-orphan" in (recon[-1].get("quarantined") or [])
                and (home / "checkpoints" / "quarantine" / "ckpt-orphan.json").exists())
            starts = wait_for(
                lambda: [r for r in read_ledger(home)
                         if r.get("type") == "run_start" and r.get("run_clock_resumed")] or None,
                timeout=20, desc="resumed run_start")
            result["budget_end_unchanged"] = (
                starts[-1].get("budget_end_epoch") == budget_end_before)
            clock_after = json.loads((home / "run_clock.json").read_text(encoding="utf-8"))
            result["run_clock_end_unchanged"] = (
                clock_after["budget_end_epoch"] == clock_before["budget_end_epoch"])
            # The resumed loop keeps working (new executed actions).
            n_exec_before = len([r for r in read_ledger(home) if r.get("type") == "executed"])
            wait_for(lambda: len([r for r in read_ledger(home)
                                   if r.get("type") == "executed"]) > n_exec_before,
                     timeout=30, desc="executed actions after restart")
            result["resumed_loop_executes"] = True
        finally:
            (home / "STOP").write_text("", encoding="utf-8")
            try:
                loop2.wait(timeout=30)
            except Exception:
                loop2.kill()
        result["no_traceback"] = "Traceback" not in loop1.stderr_text() + loop2.stderr_text()
    finally:
        stub.kill()
    result["passed"] = all(result.get(k) for k in (
        "loop_killed", "resume_from_last_promoted", "suspect_quarantined",
        "budget_end_unchanged", "run_clock_end_unchanged",
        "resumed_loop_executes", "no_traceback"))
    return result


# ---------------- R2: kill the server mid-run ----------------

def run_r2(workdir):
    workdir = Path(workdir)
    home = workdir / "home"
    stub = StubProcess(workdir, {"responses": [],
                                 "default": {"content": CLOCK_GEN, "delay": 0.05}}).start()
    cfg = loop_cfg(stub.url, episode_limit=100,
                   error_backoff_base_seconds=0.5, error_backoff_max_seconds=1.0)
    write_home(home, cfg)
    result = {"test": "R2_server_kill"}
    loop = LoopProcess(home).start()
    bounded_start = time.time()
    try:
        wait_for(lambda: len([r for r in read_ledger(home)
                              if r.get("type") == "executed"]) >= 2,
                 timeout=30, desc="executed actions before server kill")
        stub.kill(signal.SIGKILL)
        result["server_killed"] = True
        # The loop must classify server_unreachable and back off.
        obs = wait_for(
            lambda: [r for r in read_ledger(home)
                     if r.get("type") == "observation"
                     and r.get("class") == "server_unreachable"] or None,
            timeout=30, desc="server_unreachable observation")
        result["classified_server_unreachable"] = bool(obs)
        time.sleep(3)  # several backoff cycles pass with the server down
        alive = loop.poll() is None
        recs = read_ledger(home)
        stopped_cleanly = (not alive) and any(r.get("type") == "run_end" for r in recs)
        result["waits_or_stops_cleanly"] = alive or stopped_cleanly
        result["no_traceback"] = "Traceback" not in loop.stderr_text()
        # Server returns: resume, or the loop already stopped cleanly.
        stub.restart()
        if alive:
            n_exec = len([r for r in recs if r.get("type") == "executed"])
            try:
                wait_for(lambda: len([r for r in read_ledger(home)
                                      if r.get("type") == "executed"]) > n_exec,
                         timeout=30, desc="executed actions after server return")
                result["resumed_on_server_return"] = True
            except TimeoutError:
                result["resumed_on_server_return"] = False
        else:
            result["resumed_on_server_return"] = stopped_cleanly
        result["bounded_wall_seconds"] = round(time.time() - bounded_start, 1)
    finally:
        if loop.poll() is None:
            (home / "STOP").write_text("", encoding="utf-8")
            try:
                loop.wait(timeout=30)
            except Exception:
                loop.kill()
        stub.kill()
    recs = read_ledger(home)
    result["terminal_event"] = any(r.get("type") == "run_end" for r in recs)
    result["no_traceback"] = result.get("no_traceback", True) and "Traceback" not in loop.stderr_text()
    result["passed"] = all(result.get(k) for k in (
        "server_killed", "classified_server_unreachable",
        "waits_or_stops_cleanly", "resumed_on_server_return",
        "terminal_event", "no_traceback"))
    return result


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Recovery drivers (stub server / R1 / R2)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--script", required=True)
    s.add_argument("--state", required=True)
    r = sub.add_parser("run-loop")
    r.add_argument("--home", required=True)
    r.add_argument("--reconcile", action="store_true")
    t = sub.add_parser("run")
    t.add_argument("--workdir", required=True)
    t.add_argument("--only", choices=["r1", "r2"], default=None)
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        serve_stub(a.port, a.script, a.state)
        return 0
    if a.cmd == "run-loop":
        return run_loop_subprocess(a.home, reconcile=a.reconcile)
    results = []
    if a.only in (None, "r1"):
        results.append(run_r1(Path(a.workdir) / "r1"))
    if a.only in (None, "r2"):
        results.append(run_r2(Path(a.workdir) / "r2"))
    print(json.dumps(results, ensure_ascii=False, indent=1, default=str))
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
