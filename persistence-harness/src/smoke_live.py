#!/usr/bin/env python3
"""Step 1 LIVE smoke (box phase): one short bounded run_gateway session
against a REAL llama-server in the shipped configuration (grammar ON per
P0b), in a scratch home. Verifies the full v2 path end-to-end on the real
server: request contract (no tools key — asserted by the gateway's own
transport capture in the ledger), parse + ledger accounting, checkpoint
machinery, and a clean terminal event. This is a harness function test,
not an agent run: tiny wall budget, small iteration cap, no ticket.

Usage: smoke_live.py --server-url URL --home DIR [--budget-min 4]
                     [--max-iter 10]
Writes smoke-result.json into the home's parent out dir and prints it.
Exit 0 iff the smoke verdict is PASS.
"""
import argparse
import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

import gateway  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Step 1 live smoke")
    ap.add_argument("--server-url", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--budget-min", type=float, default=4.0)
    ap.add_argument("--max-iter", type=int, default=10)
    a = ap.parse_args()

    home = Path(a.home)
    home.mkdir(parents=True, exist_ok=True)
    (home / "OPENING_PROMPT.md").write_text(
        (SRC / "OPENING_PROMPT.md").read_text(encoding="utf-8"),
        encoding="utf-8")

    cfg = dict(gateway.DEFAULTS)
    cfg_file = SRC / "config.json"
    if cfg_file.exists():
        cfg.update(json.loads(cfg_file.read_text(encoding="utf-8")))
    cfg.update({
        "server_url": a.server_url,
        "wall_clock_budget_hours": a.budget_min / 60.0,
        "max_iterations": a.max_iter,
        "agnews_ticket": False,
    })
    assert cfg.get("grammar_enabled") is True, \
        "shipped configuration must be grammar-on (P0b floor rule)"

    stats = gateway.run_gateway(cfg, home)

    ledger = home / "archive" / "events.jsonl"
    kinds = {}
    http5xx = 0
    executed = 0
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            ev = json.loads(line)
            t = ev.get("type", "?")
            kinds[t] = kinds.get(t, 0) + 1
            if t == "observation" and str(ev.get("class", "")).startswith(
                    "server_http_5"):
                http5xx += 1
            if t == "executed":
                executed += 1
    checks = {
        "run_start_present": kinds.get("run_start", 0) == 1,
        "generations_happened": kinds.get("generation", 0) >= 1,
        "at_least_one_executed_action": executed >= 1,
        "zero_server_http_5xx": http5xx == 0,
        "clean_terminal_run_end": kinds.get("run_end", 0) == 1,
    }
    verdict = "PASS" if all(checks.values()) else "FAIL"
    result = {"verdict": verdict, "checks": checks, "event_kinds": kinds,
              "executed_actions": executed, "server_http_5xx_events": http5xx,
              "run_stats": stats, "server_url": a.server_url,
              "grammar_enabled": True}
    out = home.parent / "smoke-result.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1,
                              default=str), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
