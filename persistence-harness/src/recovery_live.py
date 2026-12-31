#!/usr/bin/env python3
"""G0 LIVE recovery tests (box phase): the desk R1/R2 scenarios re-run
against REAL llama-servers instead of the killable stub.

R1-live (loop kill): a v2 loop runs against the real serve; it is
SIGKILLed mid-segment; on relaunch the shipped startup path must
reconcile, resume the SAME persisted run clock (budget end unmoved —
D6), and execute further actions; a STOP file then ends it cleanly.

R2-live (server kill): a v2 loop runs against a sacrificial real serve;
the serve is stopped mid-segment; the loop must classify the failure
(server_unreachable), back off without corrupting its ledger, and then
either resume executing when the serve returns or stop cleanly — both
are §9.2 passes; a crash, a torn ledger, or a silent hang is not.

Usage: recovery_live.py --workdir DIR --serve-url URL
       --sac-serve-url URL --sac-unit UNIT
Writes recovery-live-result.json into the workdir. Exit 0 iff both pass.
"""
import argparse
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

import recovery_tests as rt  # noqa: E402


def ledger_events(home):
    p = Path(home) / "archive" / "events.jsonl"
    out = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
    return out


def count(events, type_, **match):
    n = 0
    for e in events:
        if e.get("type") != type_:
            continue
        if all(e.get(k) == v for k, v in match.items()):
            n += 1
    return n


def wait_for(pred, timeout_s, poll_s=5):
    end = time.time() + timeout_s
    while time.time() < end:
        if pred():
            return True
        time.sleep(poll_s)
    return pred()


def run_r1_live(workdir, serve_url):
    home = rt.write_home(Path(workdir) / "r1-live",
                         rt.loop_cfg(serve_url, request_timeout_seconds=120,
                                     error_backoff_base_seconds=2,
                                     error_backoff_max_seconds=10))
    lp = rt.LoopProcess(home).start()
    ok = {}
    ok["executed_before_kill"] = wait_for(
        lambda: count(ledger_events(home), "executed") >= 3, 900)
    pre = ledger_events(home)
    clock = json.loads((Path(home) / "run_clock.json").read_text())
    lp.kill(sig=signal.SIGKILL)
    time.sleep(3)
    lp2 = rt.LoopProcess(home).start()
    ok["resumed_and_executing"] = wait_for(
        lambda: count(ledger_events(home), "executed")
        > count(pre, "executed"), 900)
    post = ledger_events(home)
    clock2 = json.loads((Path(home) / "run_clock.json").read_text())
    ok["budget_end_unmoved"] = (
        clock["budget_end_epoch"] == clock2["budget_end_epoch"])
    starts = [e for e in post if e.get("type") == "run_start"]
    ok["second_start_resumed_clock"] = bool(
        len(starts) >= 2 and starts[-1].get("run_clock_resumed"))
    (Path(home) / "STOP").write_text("stop\n", encoding="utf-8")
    ok["clean_exit_after_stop"] = wait_for(
        lambda: lp2.poll() is not None, 300)
    final = ledger_events(home)
    ok["run_end_present"] = count(final, "run_end") >= 1
    err = (Path(home) / "loop_stderr.log").read_text(
        encoding="utf-8", errors="replace")
    ok["no_traceback"] = "Traceback" not in err
    return {"test": "R1-live (loop SIGKILL -> reconcile/resume)",
            "checks": ok, "passed": all(ok.values())}


def run_r2_live(workdir, sac_url, sac_unit, sac_restart_cmd=None):
    home = rt.write_home(Path(workdir) / "r2-live",
                         rt.loop_cfg(sac_url, request_timeout_seconds=60,
                                     error_backoff_base_seconds=2,
                                     error_backoff_max_seconds=15))
    lp = rt.LoopProcess(home).start()
    ok = {}
    ok["executed_before_kill"] = wait_for(
        lambda: count(ledger_events(home), "executed") >= 2, 900)
    subprocess.run(["sudo", "systemctl", "stop", sac_unit], check=False)
    ok["classified_unreachable"] = wait_for(
        lambda: any(e.get("type") == "observation"
                    and e.get("class") == "server_unreachable"
                    for e in ledger_events(home)), 600)
    alive_waiting = lp.poll() is None
    if sac_restart_cmd:
        # Transient units cannot be `systemctl start`ed after a stop (the
        # unit is garbage-collected); the caller supplies the exact
        # relaunch command (reset-failed + systemd-run) instead.
        subprocess.run(sac_restart_cmd, shell=True, check=False)
    else:
        subprocess.run(["sudo", "systemctl", "start", sac_unit], check=False)
    resumed = False
    if alive_waiting:
        pre = count(ledger_events(home), "executed")
        resumed = wait_for(
            lambda: count(ledger_events(home), "executed") > pre, 900)
    ok["resumed_after_serve_return"] = resumed
    ok["or_stopped_cleanly"] = (not alive_waiting) or resumed
    if lp.poll() is None:
        (Path(home) / "STOP").write_text("stop\n", encoding="utf-8")
        wait_for(lambda: lp.poll() is not None, 300)
        if lp.poll() is None:
            lp.kill(sig=signal.SIGKILL)
    final = ledger_events(home)  # parses fully or this raises -> FAIL
    ok["ledger_parses"] = True
    err = (Path(home) / "loop_stderr.log").read_text(
        encoding="utf-8", errors="replace")
    ok["no_traceback"] = "Traceback" not in err
    return {"test": "R2-live (server kill -> classify/backoff/resume)",
            "checks": ok, "passed": all(ok.values())}


def main():
    ap = argparse.ArgumentParser(description="G0 live recovery tests")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--serve-url", required=True)
    ap.add_argument("--sac-serve-url", required=True)
    ap.add_argument("--sac-unit", required=True)
    a = ap.parse_args()
    wd = Path(a.workdir)
    wd.mkdir(parents=True, exist_ok=True)
    results = [run_r1_live(wd, a.serve_url),
               run_r2_live(wd, a.sac_serve_url, a.sac_unit)]
    out = {"results": results,
           "verdict": "PASS" if all(r["passed"] for r in results) else "FAIL"}
    (wd / "recovery-live-result.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
