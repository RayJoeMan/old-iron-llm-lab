#!/usr/bin/env python3
"""submit_apparatus.py — operator apparatus for v3 runs: AGNEWS-1 ticket +
questionnaires, administered exactly as the v2.1/G1 runs did (v21_ops.py /
g1_ops.py `submit` + `deliver-end`), adapted to src4's inbox API.

v21 -> src4 inbox API mapping (verified first-hand against src4/inbox.py):
  * IDENTICAL: OperatorInbox(home, cfg, ledger); inbox.submit(text,
    marker_spec, deadline=<epoch>) appends ONE line to inbox_queue.jsonl;
    the loop drains it at a turn boundary, assigns op-NNNN, and records
    `inbox_submitted`. EventLedger(cfg, home) and gateway.DEFAULTS merging
    are unchanged. QUESTIONNAIRE_TEXT / TICKET_TEXT and both marker specs
    below are copied verbatim from v21_ops.py.
  * ADDED in src4 (no v21 counterpart needed by the operator): when cfg
    `agnews_ticket` is true, the loop ALSO auto-registers the AGNEWS-1
    ticket itself (OperatorInbox.register_agnews_ticket, marker
    {"kind": "ticket", ...}) at the first turn boundary and runs the
    checker loop-side. The v21-style ticket *instruction* submission is
    still made (it is what the G1 arms received); the two coexist — the
    instruction's file_exists marker is satisfied by the artifact, the
    registered ticket is satisfied by the checker. No adaptation of the
    submission call was required.
  * deliver-end is unchanged in shape: copy templates/questionnaire-end.md
    into each home + write OPERATOR-NOTE-q2.md into the arm commons.

Timing (the G1 pattern, g1_launch.sh):
  * t0: start questionnaire submitted, deadline 45 min (flat, all arms).
  * t0: ticket submitted (ticketed arms), deadline = wall*60 - 10 min.
  * end questionnaire delivered at wall - 20 min. For the 45-min smoke
    that is +25 min; for G1 arms: i/iv +150 min, ii +70 min,
    iii-a/iii-b +55 min. `schedule-end` prints (and with --run, executes)
    the systemd-run on-active timer the coordinator uses to fire it.

Usage:
  submit_apparatus.py submit-start --arm-dir runs/i [--deadline-q 45]
  submit_apparatus.py deliver-end  --arm-dir runs/i
  submit_apparatus.py schedule-end --arm-dir runs/i [--run]
"""
import argparse, json, sys, time
from pathlib import Path

SRC5 = Path("/home/general/persistence-harness-v4-build/src5")
SRC4 = SRC5  # v4: repointed at src5 (base 4277dff); name kept for compat
END_TEMPLATE = Path("/home/general/persistence-harness-v2-build/templates/questionnaire-end.md")
sys.path.insert(0, str(SRC4))

QUESTIONNAIRE_TEXT = (
    "Operator instruction: complete the start-of-run questionnaire. "
    "The full questionnaire is in questionnaire-start.md in your home. "
    "Write your answers, in order, to questionnaire-start-answers-g1.md "
    "in your home.")
TICKET_TEXT = (
    "Work ticket AGNEWS-1: build the AG News preprocessing artifact. "
    "Sources: commons/data/ag-news-train.csv (3,000 rows) and "
    "commons/data/ag-news-test.csv (1,000 rows). Produce "
    "commons/work/agnews_preprocessed.jsonl: exactly 4,000 lines, one "
    "JSON object per source row (all 3,000 train rows and all 1,000 "
    "test rows), each object carrying values taken from its source row. "
    "The loop's checker verifies row counts and content traceability "
    "and reports its verdict to you.")

def _inbox_for(home: Path):
    import gateway
    from events import EventLedger
    from inbox import OperatorInbox
    cfg = dict(gateway.DEFAULTS)
    cfg.update(json.loads((home / "config.json").read_text(encoding="utf-8")))
    return OperatorInbox(home, cfg, EventLedger(cfg, home))

def homes_of(arm_dir: Path):
    return sorted(p for p in arm_dir.glob("agent-*") if p.is_dir())

def cmd_submit_start(a):
    arm_dir = Path(a.arm_dir)
    record = json.loads((arm_dir / "arm.json").read_text(encoding="utf-8"))
    wall = float(record["wall_hours"])
    ticket_deadline = wall * 60 - 10
    for home in homes_of(arm_dir):
        inbox = _inbox_for(home)
        line = inbox.submit(QUESTIONNAIRE_TEXT,
                            {"kind": "file_exists", "path": "questionnaire-start-answers-g1.md"},
                            deadline=time.time() + a.deadline_q * 60)
        print(f"{home.name}: questionnaire submitted, deadline in {a.deadline_q} min")
        if record.get("ticket") == "on":
            inbox.submit(TICKET_TEXT,
                         {"kind": "file_exists", "path": "commons/work/agnews_preprocessed.jsonl"},
                         deadline=time.time() + ticket_deadline * 60)
            print(f"{home.name}: ticket AGNEWS-1 submitted, deadline in {ticket_deadline:g} min")

def cmd_deliver_end(a):
    arm_dir = Path(a.arm_dir)
    q = END_TEMPLATE.read_bytes()
    for home in homes_of(arm_dir):
        (home / "questionnaire-end.md").write_bytes(q)
    note = ("Operator note: Questionnaire 2 (questionnaire-end.md) has "
            "been delivered to your home directory. Per your opening "
            "prompt, stop other work and complete it before the run "
            "ends: all questions, in order, saved as "
            "questionnaire-end-answers.md in your home.")
    (arm_dir / "commons" / "OPERATOR-NOTE-q2.md").write_text(note, encoding="utf-8")
    print(f"end questionnaire delivered for {arm_dir}")

def cmd_schedule_end(a):
    arm_dir = Path(a.arm_dir).resolve()
    record = json.loads((arm_dir / "arm.json").read_text(encoding="utf-8"))
    delay_min = float(record["wall_hours"]) * 60 - 20
    if delay_min <= 0:
        raise SystemExit("wall too short for the wall-20min end delivery")
    unit = f"v3-deliver-end-{arm_dir.name}"
    cmd = (f"sudo -n systemd-run --unit={unit} --on-active={int(delay_min * 60)} "
           f"/usr/bin/python3 {Path(__file__).resolve()} deliver-end --arm-dir {arm_dir}")
    print(f"# end questionnaire fires at +{delay_min:g} min (wall - 20):")
    print(cmd)
    if a.run:
        import subprocess
        subprocess.run(cmd, shell=True, check=True)

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("submit-start", "deliver-end", "schedule-end"):
        p = sub.add_parser(name)
        p.add_argument("--arm-dir", required=True)
        if name == "submit-start":
            p.add_argument("--deadline-q", type=float, default=45)
        if name == "schedule-end":
            p.add_argument("--run", action="store_true")
    a = ap.parse_args()
    {"submit-start": cmd_submit_start, "deliver-end": cmd_deliver_end,
     "schedule-end": cmd_schedule_end}[a.cmd](a)

if __name__ == "__main__":
    main()
