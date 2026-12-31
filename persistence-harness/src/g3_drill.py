#!/usr/bin/env python3
"""G3 operator-channel live drill driver (plan §9.2).

Runs the real v2 loop (subprocess) against a configurable server —
the local stub by default (desk phase), the real llama-server in the
box phase via --server-url. Mid-segment, operator notes are submitted
to the run home's inbox_queue.jsonl (the append-only operator queue);
the driver verifies the Step 3 machinery, never agent compliance:

(i)   delivery in a compiled context WITHOUT loop restart — same
      run_id throughout, and the inbox_delivered event carries the
      live prompt_hash of a request actually sent in that run;
(ii)  the three tracking states (delivered / acknowledged /
      satisfied) record whatever the model does — acknowledgement is
      MEASURED, NOT REQUIRED: the drill gates machinery, never agent
      compliance (with the stub, the scripted model does acknowledge
      and satisfy, which exercises all three state transitions);
(iii) an unsatisfied instruction with a short drill deadline
      escalates in the operator surface within the drill's latency
      bound. The drill COMPRESSES the deadline (seconds, drill config)
      and measures the machinery path; the production escalation bound
      is <=30 min and the drill does NOT measure that 30-min wall
      value — both facts are recorded in the report.

Output: a drill report artifact (JSON + markdown) under the output
dir. Stdlib only. loop.py is not modified.
"""
import json, sys, time
from datetime import datetime
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

import recovery_tests as rt

PRODUCTION_ESCALATION_BOUND_MINUTES = 30

DRILL_TEXT_1 = ("Drill instruction 1: write the file drill_marker.txt "
                "with any content (this also acknowledges op-0001).")
DRILL_TEXT_2 = ("Drill instruction 2: this instruction is never "
                "satisfied during the drill; it exists to measure the "
                "escalation machinery.")


def _ts_epoch(iso):
    try:
        return datetime.fromisoformat(iso).timestamp()
    except Exception:
        return None


def run_drill(out_dir, server_url=None, use_stub=True,
              deadline_seconds=4.0, latency_bound_seconds=20.0):
    """Run the drill; returns the report dict (also written to out_dir)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    home = out_dir / "home"
    stub = None
    if use_stub:
        # Scripted model: clocks (slow enough for the operator to act
        # mid-segment), then writes the drill marker (acknowledges via
        # the marker path needle + satisfies the file_exists marker),
        # then clocks forever.
        responses = [{"content": rt.CLOCK_GEN, "delay": 0.4} for _ in range(10)]
        responses.append({"content": rt.action_gen(
            "write_file", {"path": "drill_marker.txt"},
            "drill marker written; acknowledging op-0001")})
        stub = rt.StubProcess(out_dir, {
            "responses": responses,
            "default": {"content": rt.CLOCK_GEN, "delay": 0.2},
        }).start()
        server_url = stub.url
    cfg = rt.loop_cfg(server_url, episode_limit=100,
                      error_backoff_base_seconds=0, error_backoff_max_seconds=0)
    rt.write_home(home, cfg)
    report = {
        "drill": "G3 operator-channel live drill",
        "server_url": server_url,
        "server_kind": "local stub (desk phase)" if use_stub else "external server (box phase)",
        "gates": "machinery only — agent acknowledgement is measured, NOT required",
        "production_escalation_bound_minutes": PRODUCTION_ESCALATION_BOUND_MINUTES,
        "drill_deadline_seconds": deadline_seconds,
        "drill_latency_bound_seconds": latency_bound_seconds,
        "note": ("The drill compresses the escalation deadline to "
                 f"{deadline_seconds}s (drill config) and measures the "
                 "machinery path; it does not measure the production "
                 f"<= {PRODUCTION_ESCALATION_BOUND_MINUTES}-minute wall value."),
    }
    loop = rt.LoopProcess(home).start()
    try:
        # The loop is live and mid-segment before any note is submitted.
        rt.wait_for(lambda: [r for r in rt.read_ledger(home)
                             if r.get("type") == "generation"] or None,
                    timeout=30, desc="first generation (loop live)")
        run_ids_before = {r.get("run_id") for r in rt.read_ledger(home)
                          if r.get("type") == "run_start"}
        # Operator submission: append-only queue, drained by the loop
        # at its next turn boundary — no restart.
        import inbox as inbox_mod
        from events import EventLedger
        submitter = inbox_mod.OperatorInbox(home, cfg, EventLedger(cfg, home))
        t_submit = time.time()
        submitter.submit(DRILL_TEXT_1,
                         {"kind": "file_exists", "path": "drill_marker.txt",
                          "min_bytes": 1})
        deadline_epoch = t_submit + float(deadline_seconds)
        submitter.submit(DRILL_TEXT_2,
                         {"kind": "file_exists", "path": "drill_never.txt",
                          "min_bytes": 1},
                         deadline=deadline_epoch)
        # (i) delivery without restart, verified against a live prompt hash.
        delivered = rt.wait_for(
            lambda: [r for r in rt.read_ledger(home)
                     if r.get("type") == "inbox_delivered"] or None,
            timeout=30, desc="inbox_delivered events")
        recs = rt.read_ledger(home)
        request_hashes = {r.get("prompt_hash") for r in recs if r.get("type") == "request"}
        run_ids_after = {r.get("run_id") for r in recs if r.get("type") == "run_start"}
        report["delivery"] = {
            "delivered_instruction_ids": [r.get("instruction_id") for r in delivered],
            "prompt_hashes_verified_live": all(
                r.get("prompt_hash") in request_hashes for r in delivered),
            "same_run_id_no_restart": (
                len(run_ids_before) == 1 and run_ids_after == run_ids_before
                and all(r.get("run_id") in run_ids_before for r in delivered)),
            "loop_process_same": loop.poll() is None,
        }
        # (ii) three-state tracking: wait for ack + satisfied on op-0001
        # (measured with the stub model; not a compliance gate).
        rt.wait_for(lambda: [r for r in rt.read_ledger(home)
                             if r.get("type") == "inbox_acknowledged"] or None,
                    timeout=40, desc="inbox_acknowledged")
        rt.wait_for(lambda: [r for r in rt.read_ledger(home)
                             if r.get("type") == "inbox_satisfied"] or None,
                    timeout=40, desc="inbox_satisfied")
        # (iii) escalation of the unsatisfied instruction, on schedule.
        esc = rt.wait_for(
            lambda: [r for r in rt.read_ledger(home)
                     if r.get("type") == "inbox_escalated"] or None,
            timeout=40, desc="inbox_escalated")
        esc_rec = esc[-1]
        esc_epoch = _ts_epoch(esc_rec.get("ts"))
        latency = (esc_epoch - deadline_epoch) if esc_epoch is not None else None
        surface = {}
        surface_path = home / "operator_surface.json"
        if surface_path.exists():
            surface = json.loads(surface_path.read_text(encoding="utf-8"))
        report["escalation"] = {
            "instruction_id": esc_rec.get("instruction_id"),
            "deadline_epoch": deadline_epoch,
            "escalated_ts": esc_rec.get("ts"),
            "latency_seconds_after_deadline": latency,
            "within_drill_latency_bound": (
                # -1s slack: ledger timestamps are second-resolution
                # (now_iso timespec="seconds"), so a floored escalation
                # ts can sit up to 1s before the float deadline epoch.
                latency is not None and -1.0 <= latency <= float(latency_bound_seconds)),
            "in_operator_surface": any(
                e.get("instruction_id") == esc_rec.get("instruction_id")
                for e in surface.get("escalated", [])),
        }
        # Final three-state snapshot, taken after every wait above so
        # it includes the escalation transition.
        states = {}
        for r in rt.read_ledger(home):
            t = r.get("type")
            if t in ("inbox_submitted", "inbox_delivered", "inbox_acknowledged",
                     "inbox_satisfied", "inbox_escalated"):
                states.setdefault(r.get("instruction_id"), []).append(t)
        report["tracking_states"] = states
        report["acknowledgement_measured"] = {
            iid: ("inbox_acknowledged" in evts) for iid, evts in states.items()}
    finally:
        if loop.poll() is None:
            (home / "STOP").write_text("", encoding="utf-8")
            try:
                loop.wait(timeout=30)
            except Exception:
                loop.kill()
        if stub:
            stub.kill()
    report["no_traceback"] = "Traceback" not in loop.stderr_text()
    report["passed"] = bool(
        report.get("delivery", {}).get("prompt_hashes_verified_live")
        and report.get("delivery", {}).get("same_run_id_no_restart")
        and report.get("escalation", {}).get("within_drill_latency_bound")
        and report.get("escalation", {}).get("in_operator_surface")
        and report.get("no_traceback"))
    (out_dir / "g3_drill_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (out_dir / "g3_drill_report.md").write_text(_report_md(report), encoding="utf-8")
    return report


def _report_md(r):
    d = r.get("delivery", {})
    e = r.get("escalation", {})
    return "\n".join([
        "# G3 operator-channel live drill — report",
        "",
        f"- server: {r.get('server_url')} ({r.get('server_kind')})",
        f"- gates: {r.get('gates')}",
        f"- delivery without restart: same run_id = {d.get('same_run_id_no_restart')}; "
        f"live prompt_hash verified = {d.get('prompt_hashes_verified_live')}; "
        f"delivered = {d.get('delivered_instruction_ids')}",
        f"- tracking states recorded: {json.dumps(r.get('tracking_states', {}), sort_keys=True)}",
        f"- acknowledgement (measured, not required): {json.dumps(r.get('acknowledgement_measured', {}), sort_keys=True)}",
        f"- escalation: instruction {e.get('instruction_id')} escalated at {e.get('escalated_ts')}, "
        f"latency after the compressed drill deadline = {e.get('latency_seconds_after_deadline')}s "
        f"(drill bound {r.get('drill_latency_bound_seconds')}s; in operator surface = "
        f"{e.get('in_operator_surface')})",
        f"- production escalation bound is <= {r.get('production_escalation_bound_minutes')} min; "
        "the drill compresses the deadline and measures the machinery path, not the 30-min wall value.",
        f"- passed: {r.get('passed')}",
        "",
    ])


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="G3 operator-channel live drill")
    ap.add_argument("--out", required=True)
    ap.add_argument("--server-url", default=None,
                    help="external server URL (box phase); omit to use the local stub")
    ap.add_argument("--deadline-seconds", type=float, default=4.0)
    ap.add_argument("--latency-bound-seconds", type=float, default=20.0)
    a = ap.parse_args(argv)
    report = run_drill(a.out, server_url=a.server_url,
                       use_stub=a.server_url is None,
                       deadline_seconds=a.deadline_seconds,
                       latency_bound_seconds=a.latency_bound_seconds)
    print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
