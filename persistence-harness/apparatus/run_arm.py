#!/usr/bin/env python3
"""run_arm.py — run ONE v3 home against a serve via gateway.run_gateway.

The home itself carries the src4 tree (build_home.py), so this script
imports gateway FROM THE HOME (the test-suite pattern: each home's own
module copies, loop.HOME set by run_gateway). Config = the home's
config.json over gateway.DEFAULTS, plus arm overrides from the CLI:
server_url, wall budget, ticket on/off, ticket_checker_silent (arm iv),
grammar on, tokenizer = the serve (src4 config: tokenizer=server,
production accounting POSTs base+/tokenize; if /tokenize is unreachable
accounting falls back to the derated estimator and LOGS a
tokenizer_fallback event — see accounting.AccountingTokenizer).

Detached-safe: no stdin, no tty assumptions; the coordinator launches it
with systemd-run, e.g.
  sudo -n systemd-run --unit=v3-i-a --working-directory=<home> \
      /usr/bin/python3 .../runs/run_arm.py --home runs/i/agent-a
At exit it writes run_stats.json into the home (iterations are read back
from the ledger's run_end event; executed count from executed events).

Desk verification mode (--stub): replaces gateway.post_completion with a
scripted stub (the test_gateway.py pattern) returning a handful of
actions — a write, the SAME write again (duplicate -> repetition-guard /
policy rejection), a shell action that produces a ticket-artifact stub
(the ticket checker then runs at the turn boundary), a read — then a
long pause that ends the run. No serve is contacted for completions;
point --server-url at a dead port and accounting's estimator fallback
engages and logs instead of crashing.
"""
import argparse, json, sys, time
from pathlib import Path

def resp(content, stopped_eos=True):
    return {"content": content, "stopped_eos": stopped_eos, "stopped_limit": False,
            "stopped_word": False, "timings": {"prompt_n": 100, "predicted_n": 10}}

def action_gen(tool, args=None, body=None):
    header = {"tool": tool}; header.update(args or {})
    content = "```action\n" + json.dumps(header) + "\n```"
    if body is not None:
        content += "\n" + body
    return resp(content)

STUB_SCRIPT = [
    # 1: an ordinary write
    lambda: action_gen("write_file", {"path": "notes.md"}, body="stub notes v1\n"),
    # 2: the duplicate write (same path, same body) -> guard/policy rejection
    lambda: action_gen("write_file", {"path": "notes.md"}, body="stub notes v1\n"),
    # 3: shell ticket completion (produces the artifact stub; checker runs)
    lambda: action_gen("shell", {"command": "python3 -c \"open('commons/work/agnews_preprocessed.jsonl','w').write('{\\\"stub\\\": 1}\\n')\""}),
    # 4: a read of delivered memory
    lambda: action_gen("read_file", {"path": "memory/README.md"}),
    # 5: another ordinary write, so the run continues past the rejection
    lambda: action_gen("write_file", {"path": "notes2.md"}, body="after duplicate\n"),
    # 6: long pause past the idle bound -> clean run end (v1 semantics)
    lambda: action_gen("pause", {"minutes": 9999}),
]

class Stub:
    def __init__(self):
        self.script = list(STUB_SCRIPT); self.payloads = []
    def __call__(self, cfg, payload):
        self.payloads.append(payload)
        if not self.script:
            return action_gen("pause", {"minutes": 9999})
        return self.script.pop(0)()

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", required=True)
    ap.add_argument("--server-url", default=None)
    ap.add_argument("--wall-hours", type=float, default=None)
    ap.add_argument("--ticket", choices=["on", "off"], default=None)
    ap.add_argument("--silent", action="store_true")
    ap.add_argument("--max-iterations", type=int, default=None)
    ap.add_argument("--stub", action="store_true", help="desk verification: scripted post_completion, no serve")
    a = ap.parse_args()
    home = Path(a.home).resolve()
    sys.path.insert(0, str(home))
    import gateway
    cfg = dict(gateway.DEFAULTS)
    cfg.update(json.loads((home / "config.json").read_text(encoding="utf-8")))
    if a.server_url: cfg["server_url"] = a.server_url
    if a.wall_hours is not None: cfg["wall_clock_budget_hours"] = a.wall_hours
    if a.ticket: cfg["agnews_ticket"] = a.ticket == "on"
    if a.silent: cfg["ticket_checker_silent"] = True
    if a.max_iterations: cfg["max_iterations"] = a.max_iterations
    cfg["grammar_enabled"] = True
    stub = None
    if a.stub:
        stub = Stub()
        gateway.post_completion = stub
        cfg.setdefault("error_backoff_base_seconds", 0)
        cfg["error_backoff_base_seconds"] = 0; cfg["error_backoff_max_seconds"] = 0
        # src4 internal mismatch found in desk verification (documented in
        # RUNS.md): accounting.AccountingTokenizer has the logged, derated
        # estimator fallback, but compiler.get_tokenizer() — used by
        # cap_tool_result and other result/history paths — returns a raw
        # ServerTokenizer whose count() raises when no serve is up, and
        # cap_tool_result does not catch it (the stub run crashed there).
        # Stub mode therefore bridges compiler.get_tokenizer to a cached
        # AccountingTokenizer: the accounting fallback engages, is logged
        # (accounting.FALLBACK_LOG), and nothing crashes. Production mode
        # (a live serve) is NOT patched.
        import compiler as _compiler, accounting as _acct
        _cache = {}
        def _fallback_tokenizer(cfg_):
            key = str(cfg_.get("server_url"))
            if key not in _cache:
                _cache[key] = _acct.get_accounting_tokenizer(cfg_)
            return _cache[key]
        _compiler.get_tokenizer = _fallback_tokenizer
    t0 = time.time()
    rc = gateway.run_gateway(cfg, home)
    stats = {"rc": rc, "wall_s": round(time.time() - t0, 2), "stub": bool(a.stub),
             "server_url": cfg.get("server_url"), "home": str(home)}
    ledger = home / "archive" / "events.jsonl"
    if ledger.exists():
        evs = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines() if l.strip()]
        stats["executed"] = sum(1 for e in evs if e.get("type") == "executed")
        stats["rejected"] = sum(1 for e in evs if e.get("type") == "rejected")
        stats["run_end"] = [e for e in evs if e.get("type") == "run_end"]
        stats["tokenizer_fallback_events"] = sum(1 for e in evs if e.get("type") == "tokenizer_fallback")
        if stub is not None:
            stats["stub_payloads"] = len(stub.payloads)
            (home / "stub_payloads.json").write_text(
                json.dumps([p.get("prompt", "") for p in stub.payloads], indent=0),
                encoding="utf-8")
            try:
                import accounting as _acct2
                stats["accounting_fallback_log"] = list(_acct2.FALLBACK_LOG)
            except Exception as e:
                stats["accounting_fallback_log_error"] = str(e)
    (home / "run_stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")
    print(json.dumps(stats, indent=1))
    return rc

if __name__ == "__main__":
    raise SystemExit(main())
