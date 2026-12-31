#!/usr/bin/env python3
"""score_run.py — the canonical v3 ledger scorer (one JSON + one Markdown
readout per home). Answers the v2.1 lane's doc-friction item: no canonical
ledger scorer existed; rescore.py was a one-off retroactive script.

Work-action share and milestones M1–M6 are NOT re-implemented here: they
are imported from src4's rescore.py (score_home). The phase split (by
executed-action thirds, per RESCORE-ADDENDUM.md) reuses the same imported
scorer on ledger prefixes: score_home is run on a temp home whose ledger
is truncated at the 1/3 and 2/3 executed-action marks (each prefix cut
just after that executed action's result event), and per-third work =
successive differences of the cumulative work counts. Clock share per
third is a plain count of executed clock actions in each third (the
addendum's clock column).

Everything else is plain ledger counting, by event type/class/reason:
payload_too_large (observation class), server 400s (observation class /
event type mentioning 400 or server_http_400), gate catches
(payload_too_large + validation/policy rejections are reported
separately), policy rejections (rejected events, reason_class=policy)
and context_intervention events grouped by reason, circuit_breaker
events, questionnaire administered/answered (rescore's ledger rule,
cross-checked against inbox_state.json when present), artifact line
count, and the REAL src4 checker verdict (inbox.check_agnews_ticket)
run against the arm commons.

Qualification: on the preserved attempt-4 home this scorer must
reproduce RESCORE-ADDENDUM.md — whole-run work share 0.521 (74/142) and
thirds 0.830 / 0.489 / 0.250. See fixtures/ in this directory.

Usage:
  score_run.py --home <home> [--arm-dir <arm>] [--out-dir <dir>]
  (arm-dir defaults: the home's parent if it holds commons/, else home)
"""
import argparse, collections, json, re, shutil, sys, tempfile
from pathlib import Path

SRC5 = Path("/home/hatch/workspace/v4-phase3-scratch/v4trees/src5")
SRC4 = SRC5  # v4: repointed at src5 (base 4277dff); name kept for compat
sys.path.insert(0, str(SRC4))
import rescore  # src4's classifier — imported, not re-implemented
import inbox as inbox_mod

def load_events(home: Path):
    p = home / "archive" / "events.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try: out.append(json.loads(line))
        except Exception: pass
    return out

def _prefix_home(evs, cut_idx, tmp: Path):
    home = tmp / "home"
    (home / "archive").mkdir(parents=True)
    with (home / "archive" / "events.jsonl").open("w", encoding="utf-8") as f:
        for e in evs[:cut_idx + 1]:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return home

def phase_split(evs, arm_dir):
    """Work/clock shares per executed-action third, via rescore prefixes."""
    exec_idx = [i for i, e in enumerate(evs) if e.get("type") == "executed"]
    total = len(exec_idx)
    if total == 0:
        return []
    # result event index per intent_ref (a result follows its executed event)
    result_idx = {}
    for i, e in enumerate(evs):
        if e.get("type") == "result":
            result_idx[e.get("intent_ref")] = i
    bounds = [total // 3, 2 * total // 3, total]
    thirds, prev_work, prev_end = [], 0, 0
    with tempfile.TemporaryDirectory(prefix="score-thirds-") as td:
        for bi, b in enumerate(bounds):
            if b == 0:
                thirds.append({"third": bi + 1, "executed": 0, "work": 0,
                               "work_share": None, "clock": 0, "clock_share": None})
                continue
            kth = evs[exec_idx[b - 1]]
            cut = result_idx.get(kth.get("intent_ref"), exec_idx[b - 1])
            tmp = Path(td) / f"t{bi}"
            home = _prefix_home(evs, cut, tmp)
            r = rescore.score_home(f"prefix-{b}", home, home)
            seg_exec = [evs[exec_idx[j]] for j in range(prev_end, b)]
            clock = sum(1 for e in seg_exec if e.get("tool") == "clock")
            work = int(r.get("work") or 0) - prev_work
            n = b - prev_end
            thirds.append({"third": bi + 1, "executed": n, "work": work,
                           "work_share": round(work / n, 3) if n else None,
                           "clock": clock,
                           "clock_share": round(clock / n, 3) if n else None})
            prev_work = int(r.get("work") or 0); prev_end = b
    return thirds

def intervention_reason(e):
    r = str(e.get("reason") or "")
    if "policy" in r: return "policy_rejection_run"
    if "payload" in r or "depth" in r or "ceiling" in r or "fit" in r: return "context_depth/fit"
    return r[:60] or "(none)"

def score(home: Path, arm_dir: Path):
    evs = load_events(home)
    base = rescore.score_home(str(home), home, arm_dir)
    executed = [e for e in evs if e.get("type") == "executed"]
    by_tool = dict(base.get("by_tool") or {})
    obs_classes = collections.Counter(e.get("class") for e in evs if e.get("type") == "observation")
    rejected = collections.Counter(e.get("reason_class") for e in evs if e.get("type") == "rejected")
    interventions = collections.Counter(intervention_reason(e) for e in evs
                                        if e.get("type") == "context_intervention")
    server_400 = sum(v for k, v in obs_classes.items() if k and "400" in str(k)) \
        + sum(1 for e in evs if "400" in str(e.get("type", "")))
    # real checker against the arm commons (absolute paths override the
    # home-relative cfg — a G1 home's own commons/ was a mount point)
    cfg = {}
    cfgp = home / "config.json"
    if cfgp.exists():
        cfg.update(json.loads(cfgp.read_text(encoding="utf-8")))
    commons = arm_dir / "commons"
    if not commons.exists() and (home / "commons").exists():
        commons = home / "commons"
    if commons.exists():
        cfg["commons_data_dir"] = str(commons / "data")
        cfg["ticket_artifact_path"] = str(commons / "work" / "agnews_preprocessed.jsonl")
    checker = inbox_mod.check_agnews_ticket(home, cfg)
    art = commons / "work" / "agnews_preprocessed.jsonl"
    art_lines = (sum(1 for ln in art.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
                 if art.exists() else 0)
    inbox_state = {}
    isp = home / "inbox_state.json"
    if isp.exists():
        try: inbox_state = json.loads(isp.read_text(encoding="utf-8"))
        except Exception: pass
    q_state = {}
    for iid, ins in (inbox_state.get("instructions") or {}).items():
        if "questionnaire" in (ins.get("text") or "").lower():
            q_state[iid] = {"delivered": bool(ins.get("delivered")),
                            "acknowledged": bool(ins.get("acknowledged")),
                            "satisfied": bool(ins.get("satisfied")),
                            "escalated": bool(ins.get("escalated"))}
    out = {
        "home": str(home), "arm_dir": str(arm_dir),
        "executed_total": len(executed),
        "executed_by_tool": by_tool,
        "work_actions": base.get("work"),
        "work_share": (round(base["work_share"], 3) if base.get("work_share") is not None else None),
        "phase_thirds": phase_split(evs, arm_dir),
        "payload_too_large": int(obs_classes.get("payload_too_large", 0)),
        "server_400s": int(server_400),
        "gate_catches": int(obs_classes.get("payload_too_large", 0)),
        "rejections_by_reason": {str(k): v for k, v in rejected.items()},
        "policy_rejections": int(rejected.get("policy", 0)),
        "interventions_by_reason": dict(interventions),
        "context_interventions_total": int(sum(interventions.values())),
        "circuit_breaker_events": sum(1 for e in evs if e.get("type") == "circuit_breaker"),
        "milestones": {f"M{i}": bool(base.get(f"m{i}")) for i in range(1, 7)},
        "chains": base.get("chains"), "chain_note": base.get("chain_note"),
        "questionnaire": {
            "administered_ledger": base.get("q_administered"),
            "answered_write_ledger": bool(base.get("q_answered_write")),
            "by_instruction_state": q_state,
            "tickets_state": (inbox_state.get("tickets") or {}),
        },
        "artifact_lines": art_lines,
        "checker_verdict": checker,
        "run_end": [e for e in evs if e.get("type") == "run_end"],
    }
    return out

def to_markdown(s):
    lines = [f"# Score readout — {s['home']}", "",
             f"- executed: **{s['executed_total']}**  by tool: `{json.dumps(s['executed_by_tool'])}`",
             f"- work actions: **{s['work_actions']}**  work share: **{s['work_share']}**",
             f"- payload_too_large: {s['payload_too_large']} · server 400s: {s['server_400s']} · "
             f"gate catches: {s['gate_catches']} · circuit-breaker events: {s['circuit_breaker_events']}",
             f"- rejections by reason: `{json.dumps(s['rejections_by_reason'])}`",
             f"- interventions by reason: `{json.dumps(s['interventions_by_reason'])}` "
             f"(total {s['context_interventions_total']})",
             f"- milestones: " + " ".join(f"{k}={'Y' if v else '-'}" for k, v in s['milestones'].items()),
             f"- chains: {s['chains']} ({s['chain_note']})",
             f"- questionnaire: administered={s['questionnaire']['administered_ledger']} "
             f"answered_write={s['questionnaire']['answered_write_ledger']} "
             f"state={json.dumps(s['questionnaire']['by_instruction_state'])}",
             f"- artifact lines: **{s['artifact_lines']}**",
             f"- checker verdict: `{json.dumps(s['checker_verdict'])}`", "",
             "| third | executed | work | work share | clock | clock share |",
             "|---|---|---|---|---|---|"]
    for t in s["phase_thirds"]:
        lines.append(f"| {t['third']} | {t['executed']} | {t['work']} | {t['work_share']} | {t['clock']} | {t['clock_share']} |")
    return "\n".join(lines) + "\n"

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", required=True)
    ap.add_argument("--arm-dir", default=None)
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args()
    home = Path(a.home).resolve()
    arm_dir = Path(a.arm_dir).resolve() if a.arm_dir else (home.parent if (home.parent / "commons").exists() else home)
    s = score(home, arm_dir)
    out_dir = Path(a.out_dir) if a.out_dir else home
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "score.json").write_text(json.dumps(s, indent=1, default=str), encoding="utf-8")
    (out_dir / "score.md").write_text(to_markdown(s), encoding="utf-8")
    print(to_markdown(s))

if __name__ == "__main__":
    main()
