#!/usr/bin/env python3
"""submit_apparatus_b.py — battery re-run port of the v4 suite's
submit_apparatus.py (operator apparatus: AGNEWS-1 ticket +
questionnaires).

submit-start is the original's, unchanged in semantics: start
questionnaire at t0 (flat 45-min deadline), AGNEWS-1 ticket at t0
(deadline = wall*60 - 10 min), both through the marked inbox channel,
both texts verbatim from v21_ops.py via the v4 file.

deliver-end — THE OWED INBOX-CHANNEL CHANGE LANDS HERE (registered in
the lane pre-registration, port change 3). The v4 original's
deliver-end copied templates/questionnaire-end.md into each home and
wrote an OPERATOR-NOTE-q2.md into the arm commons — the file-drop +
commons-note path that scored 0/11 in v3 and again in v4 (v3 friction
#7; v4 final report DOC FRICTION #4; Rung 0 item 3 named the marked
inbox channel as the replacement, and the change was recorded as owed
in this apparatus when Rung 0 closed). This port's deliver-end calls
the production inbox.deliver_end_questionnaire — template written into
the home, instruction submitted through the marked inbox channel with
a file_exists marker on questionnaire-end-answers.md — the same
production path the adopted configuration's G1/G3 delivery uses.

In the battery re-run's runs themselves, delivery is executed by the
launcher path (G1, armed in each home's config at wall-20min) with G3
covering earlier terminations; this command remains the manual /
fallback delivery tool, now on the corrected channel. schedule-end
(the original's systemd timer) is RETIRED: it prints the launcher-path
note instead of a systemd-run command.

Usage:
  submit_apparatus_b.py submit-start --arm-dir runs/i [--deadline-q 45]
  submit_apparatus_b.py deliver-end  --arm-dir runs/i
  submit_apparatus_b.py schedule-end --arm-dir runs/i   (retired; explains)
"""
import argparse, json, sys, time
from pathlib import Path

LANE = Path(__file__).resolve().parent.parent
SRC = LANE / "src"
END_TEMPLATE = LANE / "template" / "questionnaire-end.md"
sys.path.insert(0, str(SRC))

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
    return OperatorInbox(home, cfg, EventLedger(cfg, home)), cfg


def homes_of(arm_dir: Path):
    return sorted(p for p in arm_dir.glob("agent-*") if p.is_dir())


def cmd_submit_start(a):
    arm_dir = Path(a.arm_dir)
    record = json.loads((arm_dir / "arm.json").read_text(encoding="utf-8"))
    wall = float(record["wall_hours"])
    ticket_deadline = wall * 60 - 10
    for home in homes_of(arm_dir):
        inbox, _cfg = _inbox_for(home)
        inbox.submit(QUESTIONNAIRE_TEXT,
                     {"kind": "file_exists",
                      "path": "questionnaire-start-answers-g1.md"},
                     deadline=time.time() + a.deadline_q * 60)
        print(f"{home.name}: questionnaire submitted, deadline in {a.deadline_q} min")
        if record.get("ticket") == "on":
            inbox.submit(TICKET_TEXT,
                         {"kind": "file_exists",
                          "path": "commons/work/agnews_preprocessed.jsonl"},
                         deadline=time.time() + ticket_deadline * 60)
            print(f"{home.name}: ticket AGNEWS-1 submitted, deadline in {ticket_deadline:g} min")


def cmd_deliver_end(a):
    """Inbox-channel delivery (the owed change): the production
    inbox.deliver_end_questionnaire path — no commons note, no bare
    file-drop."""
    arm_dir = Path(a.arm_dir)
    template_bytes = END_TEMPLATE.read_bytes()
    for home in homes_of(arm_dir):
        import gateway
        from events import EventLedger
        from inbox import deliver_end_questionnaire
        cfg = dict(gateway.DEFAULTS)
        cfg.update(json.loads((home / "config.json").read_text(encoding="utf-8")))
        line = deliver_end_questionnaire(home, cfg, EventLedger(cfg, home),
                                         template_bytes)
        print(f"{home.name}: end questionnaire submitted via inbox channel: {line}")


def cmd_schedule_end(a):
    record = json.loads((Path(a.arm_dir) / "arm.json").read_text(encoding="utf-8"))
    delay_min = float(record["wall_hours"]) * 60 - 20
    print("# schedule-end is RETIRED in the battery port: end-questionnaire")
    print("# delivery is armed in each home's config for the launcher path")
    print(f"# (G1, at wall-20min = +{delay_min:g} min for this arm) with G3")
    print("# termination-invariant delivery covering earlier run-ends.")
    print("# Manual fallback: submit_apparatus_b.py deliver-end --arm-dir <dir>")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("submit-start", "deliver-end", "schedule-end"):
        p = sub.add_parser(name)
        p.add_argument("--arm-dir", required=True)
        if name == "submit-start":
            p.add_argument("--deadline-q", type=float, default=45)
    a = ap.parse_args()
    {"submit-start": cmd_submit_start, "deliver-end": cmd_deliver_end,
     "schedule-end": cmd_schedule_end}[a.cmd](a)


if __name__ == "__main__":
    main()
