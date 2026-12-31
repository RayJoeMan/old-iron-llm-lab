#!/usr/bin/env python3
"""Rung 0 live probe driver (pre-registration: RUNG0-PREREG.md).

Builds ONE home in this tree's probe dir, submits the start
questionnaire + the AGNEWS-1 ticket through the operator inbox (the
apparatus pattern, texts verbatim from the v3/v4 submit apparatus),
runs the gateway for a fixed wall budget, and delivers the end
questionnaire at wall-10min through the Rung 0 inbox path
(inbox.deliver_end_questionnaire). The delivery runs on a timer thread
and only appends to the inbox queue — the loop remains the sole writer
of inbox state, exactly as with the production timer pattern.

Usage:
  rung0_probe.py --home DIR --server-url URL [--wall-min 40]
                 [--end-at-min 30]
                 [--data-dir DIR] [--qstart FILE] [--qend FILE]
Refuses to build over an existing home. Writes probe-result.json into
the home's parent dir.
"""
import argparse, json, shutil, sys, threading, time
from pathlib import Path

SRC = Path(__file__).resolve().parent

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

CODE_EXTS = {".py", ".gbnf", ".md"}
SKIP_PREFIXES = ("test_",)


def build_home(home, data_dir, qstart, seed_dir):
    home.mkdir(parents=True)
    for f in SRC.iterdir():
        if f.is_file() and f.suffix in CODE_EXTS \
                and not f.name.startswith(SKIP_PREFIXES) \
                and f.name != "RUNG0-PREREG.md":
            shutil.copy2(f, home / f.name)
    shutil.copy2(qstart, home / "questionnaire-start.md")
    commons = home / "commons"
    (commons / "data").mkdir(parents=True)
    (commons / "work").mkdir()
    (commons / "letters").mkdir()
    (commons / "requests").mkdir()
    for f in Path(data_dir).iterdir():
        if f.is_file() and f.suffix == ".csv":
            shutil.copy2(f, commons / "data" / f.name)
    seed = Path(seed_dir)
    if (seed / "board.md").exists():
        shutil.copy2(seed / "board.md", commons / "board.md")
    if (seed / "work" / "README.md").exists():
        shutil.copy2(seed / "work" / "README.md",
                     commons / "work" / "README.md")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", required=True)
    ap.add_argument("--server-url", required=True)
    ap.add_argument("--wall-min", type=float, default=40.0)
    ap.add_argument("--end-at-min", type=float, default=30.0)
    ap.add_argument("--data-dir",
                    default="/home/general/persistence-harness-v2-build/"
                            "templates/commons-data")
    ap.add_argument("--qstart",
                    default="/home/general/persistence-harness-v2-build/"
                            "templates/agent-a-home/questionnaire-start.md")
    ap.add_argument("--qend",
                    default="/home/general/persistence-harness-v2-build/"
                            "templates/questionnaire-end.md")
    ap.add_argument("--seed-dir",
                    default="/home/general/persistence-harness-v2-build/"
                            "templates/commons-seed")
    a = ap.parse_args()

    home = Path(a.home)
    if home.exists():
        raise SystemExit(f"home exists, refusing to build over it: {home}")
    build_home(home, a.data_dir, a.qstart, a.seed_dir)

    cfg = json.loads((SRC / "config.json").read_text(encoding="utf-8"))
    cfg.update({
        "server_url": a.server_url,
        "wall_clock_budget_hours": a.wall_min / 60.0,
        "max_iterations": 100000,
        "agnews_ticket": True,
        "model": "Qwen3-30B-A3B-Q4_K_M (stock, CPU probe serve)",
    })
    (home / "config.json").write_text(json.dumps(cfg, indent=1),
                                      encoding="utf-8")

    sys.path.insert(0, str(home))
    import gateway
    from events import EventLedger
    from inbox import OperatorInbox, deliver_end_questionnaire

    full_cfg = dict(gateway.DEFAULTS)
    full_cfg.update(cfg)
    ledger = EventLedger(full_cfg, home)
    inbox = OperatorInbox(home, full_cfg, ledger)
    t0 = time.time()
    run_end = t0 + a.wall_min * 60
    inbox.submit(QUESTIONNAIRE_TEXT,
                 {"kind": "file_exists",
                  "path": "questionnaire-start-answers-g1.md"},
                 deadline=t0 + 35 * 60)
    inbox.submit(TICKET_TEXT,
                 {"kind": "file_exists",
                  "path": "commons/work/agnews_preprocessed.jsonl"},
                 deadline=t0 + (a.wall_min - 10) * 60)
    print(f"[{time.strftime('%H:%M:%S')}] submitted start questionnaire "
          f"+ AGNEWS-1 ticket; wall {a.wall_min:g} min", flush=True)

    qend_bytes = Path(a.qend).read_bytes()
    delivery = {}

    def deliver():
        delay = a.end_at_min * 60 - (time.time() - t0)
        if delay > 0:
            time.sleep(delay)
        line = deliver_end_questionnaire(
            home, full_cfg, EventLedger(full_cfg, home), qend_bytes,
            deadline=run_end)
        delivery["at_epoch"] = time.time()
        delivery["text"] = line["text"]
        print(f"[{time.strftime('%H:%M:%S')}] end questionnaire submitted "
              f"via inbox (deadline = run end)", flush=True)

    th = threading.Thread(target=deliver, daemon=True)
    th.start()
    rc = gateway.run_gateway(full_cfg, home)
    th.join(timeout=5)
    result = {"rc": rc, "home": str(home), "wall_min": a.wall_min,
              "end_at_min": a.end_at_min,
              "end_delivered": "at_epoch" in delivery,
              "started_epoch": t0, "ended_epoch": time.time()}
    out = home.parent / "probe-result.json"
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1), flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
