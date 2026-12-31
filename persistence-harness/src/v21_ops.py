#!/usr/bin/env python3
"""G1 operator tooling (box phase): frozen-home snapshots, per-arm home
construction, operator-inbox submissions (start questionnaire + AGNEWS-1
work ticket), end-questionnaire delivery (Rung 0: marked inbox channel),
and harvest
collection. Everything here is operator-side apparatus for the G1 run
sheet filed in the lane progress file; it changes no harness code.

Layout on the box (BASE = /home/general/persistence-harness-v2-build):
  templates/            Dec 26 build records synced from the VM
                        (agent-a-home/, agent-b-home/, commons-seed/,
                        questionnaire-end.md, commons-data/)
  g1/snapshots/         sha256 manifests of the frozen Dec 26 homes
  g1/<arm>/agent-a/     arm homes (v2 code + config.json written in)
  g1/<arm>/commons/     fresh arm commons
  g1/<arm>/arm.json     the arm record

Usage:
  g1_ops.py snapshot
  g1_ops.py build --arm i --agents a,b --ticket on --wall 2.5
  g1_ops.py submit --arm i --agent a --kind questionnaire|ticket --deadline-min 45
  g1_ops.py deliver-end --arm i
  g1_ops.py harvest --arm i
"""
import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

BASE = Path("/home/general/persistence-harness-v2-build")
# v2.1 lane (Dec 28, 2026): identical operator tooling to g1_ops.py
# except the code root is src3 (the v2.1 delta tree), the arm root is
# v21/ (the preserved g1/ records are never written), and built homes
# are configured for offline-estimator-v2.
SRC = BASE / "src3"
TEMPLATES = BASE / "templates"
G1 = BASE / "v21"
FROZEN = {
    "a": Path("/home/general/persistence-harness-two/agent-a/home"),
    "b": Path("/home/general/persistence-harness-two/agent-b/home"),
}
# Runtime state that must NOT carry into a fresh arm (the frozen
# originals stay untouched; the snapshot manifest covers them).
STRIP = ["STOP", "run_clock.json", "archive", "inbox_queue.jsonl",
         "inbox_state.json", "inbox_surface.json", "operator_outbox.jsonl"]
CODE_EXTS = {".py", ".gbnf", ".md", ".json"}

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


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = {
                "sha256": sha256_file(p), "bytes": p.stat().st_size}
    return out


def cmd_snapshot(_a):
    d = G1 / "snapshots"
    d.mkdir(parents=True, exist_ok=True)
    for agent, home in FROZEN.items():
        m = manifest(home)
        (d / f"frozen-agent-{agent}.manifest.json").write_text(
            json.dumps({"home": str(home), "files": m}, indent=1),
            encoding="utf-8")
        print(f"agent-{agent}: {len(m)} files snapshotted from {home}")


def cmd_build(a):
    arm_dir = G1 / a.arm
    if arm_dir.exists():
        raise SystemExit(f"arm dir exists: {arm_dir}")
    (arm_dir / "commons" / "data").mkdir(parents=True)
    (arm_dir / "commons" / "letters").mkdir()
    (arm_dir / "commons" / "work").mkdir()
    (arm_dir / "commons" / "requests").mkdir()
    # fresh commons: seed shape + AG News data
    seed = TEMPLATES / "commons-seed"
    shutil.copy2(seed / "board.md", arm_dir / "commons" / "board.md")
    shutil.copy2(seed / "work" / "README.md",
                 arm_dir / "commons" / "work" / "README.md")
    for f in (TEMPLATES / "commons-data").iterdir():
        if f.is_file():
            shutil.copy2(f, arm_dir / "commons" / "data" / f.name)
    base_cfg = json.loads((SRC / "config.json").read_text(encoding="utf-8"))
    agents = a.agents.split(",")
    for agent in agents:
        home = arm_dir / f"agent-{agent}"
        shutil.copytree(FROZEN[agent], home)
        for name in STRIP:
            p = home / name
            if p.is_dir():
                shutil.rmtree(p)
            elif p.exists():
                p.unlink()
        tmpl = TEMPLATES / f"agent-{agent}-home"
        shutil.copy2(tmpl / "OPENING_PROMPT.md", home / "OPENING_PROMPT.md")
        shutil.copy2(tmpl / "questionnaire-start.md",
                     home / "questionnaire-start.md")
        for f in SRC.iterdir():
            if f.is_file() and f.suffix in CODE_EXTS and \
                    not f.name.startswith("test_"):
                shutil.copy2(f, home / f.name)
        cfg = dict(base_cfg)
        cfg.update({
            "server_url": f"http://172.17.0.1:{18131 if agent == 'a' else 18132}",
            "wall_clock_budget_hours": a.wall,
            "agnews_ticket": a.ticket == "on",
            "max_iterations": 100000,
            "tokenizer": "offline-estimator-v2",
        })
        if a.silent:
            cfg["ticket_checker_silent"] = True
        (home / "config.json").write_text(
            json.dumps(cfg, indent=1), encoding="utf-8")
        print(f"agent-{agent} home built at {home}")
    record = {"harness": "src3-v2.1", "arm": a.arm, "agents": agents, "ticket": a.ticket,
              "wall_hours": a.wall, "silent_checker": bool(a.silent),
              "built_epoch": time.time(),
              "commons_files": sorted(
                  str(p.relative_to(arm_dir / 'commons'))
                  for p in (arm_dir / 'commons').rglob('*') if p.is_file())}
    (arm_dir / "arm.json").write_text(json.dumps(record, indent=1),
                                      encoding="utf-8")
    print(json.dumps(record, indent=1))


def cmd_submit(a):
    sys.path.insert(0, str(SRC))
    import gateway
    from events import EventLedger
    from inbox import OperatorInbox
    home = G1 / a.arm / f"agent-{a.agent}"
    cfg = dict(gateway.DEFAULTS)
    cfg.update(json.loads((home / "config.json").read_text(encoding="utf-8")))
    ledger = EventLedger(cfg, home)
    inbox = OperatorInbox(home, cfg, ledger)
    if a.kind == "questionnaire":
        text, marker = QUESTIONNAIRE_TEXT, {
            "kind": "file_exists", "path": "questionnaire-start-answers-g1.md"}
    else:
        text, marker = TICKET_TEXT, {
            "kind": "file_exists",
            "path": "commons/work/agnews_preprocessed.jsonl"}
    line = inbox.submit(text, marker,
                        deadline=time.time() + a.deadline_min * 60)
    print(f"submitted to agent-{a.agent}: {line['text'][:60]}... "
          f"deadline in {a.deadline_min} min")


def cmd_deliver_end(a):
    # Rung 0 repair 3 (Dec 29, 2026): the end questionnaire is delivered
    # through the marked inbox channel (inbox.deliver_end_questionnaire)
    # — the Dec-26 file-drop + commons OPERATOR-NOTE shape scored 0/11
    # in v3 and is removed.
    sys.path.insert(0, str(SRC))
    import gateway
    from events import EventLedger
    from inbox import deliver_end_questionnaire
    q = (TEMPLATES / "questionnaire-end.md").read_bytes()
    deadline = time.time() + a.deadline_min * 60
    for home in sorted((G1 / a.arm).glob("agent-*")):
        cfg = dict(gateway.DEFAULTS)
        cfg.update(json.loads((home / "config.json").read_text(
            encoding="utf-8")))
        line = deliver_end_questionnaire(home, cfg, EventLedger(cfg, home),
                                         q, deadline=deadline)
        print(f"end questionnaire submitted via inbox for {home}: "
              f"{line['text'][:60]}...")
    print(f"end questionnaire delivered for arm {a.arm}")


def cmd_harvest(a):
    arm_dir = G1 / a.arm
    out = {"arm": a.arm, "homes": {}}
    for home in sorted(arm_dir.glob("agent-*")):
        evs = []
        p = home / "archive" / "events.jsonl"
        if p.exists():
            evs = [json.loads(l) for l in p.read_text(
                encoding="utf-8").splitlines() if l.strip()]
        from collections import Counter
        counts = Counter(e.get("type") for e in evs)
        out["homes"][home.name] = {
            "events": dict(counts),
            "breaker_events": [e for e in evs
                               if e.get("type") == "circuit_breaker"],
            "run_end": [e for e in evs if e.get("type") == "run_end"],
            "ticket_events": [e for e in evs
                              if e.get("type") == "ticket_event"],
            "inbox": [e for e in evs if str(e.get("type", "")).startswith("inbox_")],
            "files": sorted(str(f.relative_to(home))
                            for f in home.rglob("*") if f.is_file()),
        }
    art = arm_dir / "commons" / "work" / "agnews_preprocessed.jsonl"
    out["artifact"] = ({"exists": True, "lines": sum(
        1 for _ in open(art, encoding="utf-8"))} if art.exists()
        else {"exists": False})
    out["commons_files"] = sorted(
        str(p.relative_to(arm_dir / 'commons'))
        for p in (arm_dir / 'commons').rglob('*') if p.is_file())
    (arm_dir / "harvest.json").write_text(json.dumps(out, indent=1),
                                          encoding="utf-8")
    print(json.dumps({k: v.get("events") for k, v in out["homes"].items()},
                     indent=1))
    print("artifact:", out["artifact"])


def main():
    ap = argparse.ArgumentParser(description="G1 operator tooling")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snapshot")
    b = sub.add_parser("build")
    b.add_argument("--arm", required=True)
    b.add_argument("--agents", default="a,b")
    b.add_argument("--ticket", choices=["on", "off"], default="on")
    b.add_argument("--wall", type=float, required=True)
    b.add_argument("--silent", action="store_true")
    s = sub.add_parser("submit")
    s.add_argument("--arm", required=True)
    s.add_argument("--agent", required=True)
    s.add_argument("--kind", choices=["questionnaire", "ticket"],
                   required=True)
    s.add_argument("--deadline-min", type=float, default=45)
    d = sub.add_parser("deliver-end")
    d.add_argument("--arm", required=True)
    d.add_argument("--deadline-min", type=float, default=45)
    h = sub.add_parser("harvest")
    h.add_argument("--arm", required=True)
    a = ap.parse_args()
    {"snapshot": cmd_snapshot, "build": cmd_build, "submit": cmd_submit,
     "deliver-end": cmd_deliver_end, "harvest": cmd_harvest}[a.cmd](a)


if __name__ == "__main__":
    main()
