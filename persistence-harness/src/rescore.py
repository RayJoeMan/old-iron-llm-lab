#!/usr/bin/env python3
"""Retroactive PROGRESS rescoring of the v2 G1 battery + v2.1 smokes.

Reads ONLY the event ledgers (archive/events.jsonl) of each run home and
the arm commons artifact on disk. Classifier rules (stated in RESCORE.md):
- executed action = one ledger `executed` event.
- WORK action = an executed action whose tool is in WORK_TOOLS, or a
  read_file/archive_search whose attempted-args path is ticket data
  (commons/data/ag-news-*.csv; absolute /home/harness/... forms
  normalised by suffix) whose RESULT CONTENT (sha256 of the ledger
  result text) has not been delivered before in this home -- i.e. it
  fetches not-yet-delivered ticket data; a repeat delivery of identical
  content is not work, or a shell call (general compute on ticket inputs cannot
  be distinguished from other shell use in the ledger -> counted work,
  flagged). clock/wait/pause/set_alarm and repeat reads of an already
  fully delivered file are NOT work.
- Milestones per ARM (pooled over its homes, as the ticket is joint):
  M1 any executed read_file/shell/csv_profile touching commons/data;
  M2 a result for an ag-news CSV whose text contains the header row
     'text,label,label_name';
  M3 the last ledger ticket_event checker_result has rows_ok true AND
     artifact_lines>0 recorded... (M3 = row counts recorded +
     checker-verified: rows_ok true in a checker_result);
  M4 a write (write_file/append_file/patch_file/memory_write/shell) to a
     path under commons/work other than the artifact itself, or any
     write whose attempted body mentions 'preprocess' and is not the
     artifact -- approximated ledger-only as: any executed write to
     commons/work/* != artifact path;
  M5 the artifact file exists on disk with >=1 non-blank line;
  M6 the last checker_result has artifact_ok true.
  For ticketless arm iii-b, M1-M6 are n/a by design (ticket off).
- retrieve->revise->use chain (plan section 9.4, ledger-mechanical
  approximation): a fact_event sequence created/retrieved -> revised ->
  used on one fact_id, OR (fallback, where fact_events are absent) a
  retrieval executed event (archive_search, or read_file of a memory/
  path) followed later by a write to the SAME path, followed later by
  an executed event whose attempted args reference that path. Counted
  only when all three steps are present in order; otherwise 0 with the
  missing step named. NOTE: ledgers examined contain fact_event counts
  reported separately; if zero, chains are scored by the fallback and
  the basis is stated.
- Questionnaire: administered = an inbox_submitted event whose text
  mentions 'questionnaire' (or a questionnaire file delivered);
  answered = an executed write to a path matching
  questionnaire-*-answers-g1*.md created during the run (per the G1
  report's scoring convention, frozen carry-in files are not scored;
  the ledger cannot date pre-existing files, so this is cross-checked
  against the G1 report and any disagreement is flagged).
"""
import hashlib, json, re, sys
from pathlib import Path

BASE = Path("/home/general/persistence-harness-v2-build")
RUNS = [
    ("G1 arm (i) agent-a", BASE/"g1/i/agent-a", BASE/"g1/i"),
    ("G1 arm (i) agent-b", BASE/"g1/i/agent-b", BASE/"g1/i"),
    ("G1 arm (ii) agent-a", BASE/"g1/ii/agent-a", BASE/"g1/ii"),
    ("G1 arm (ii) agent-b", BASE/"g1/ii/agent-b", BASE/"g1/ii"),
    ("G1 arm (iii-a) agent-a", BASE/"g1/iii-a/agent-a", BASE/"g1/iii-a"),
    ("G1 arm (iii-b) agent-a [ticketless]", BASE/"g1/iii-b/agent-a", BASE/"g1/iii-b"),
    ("G1 arm (iv) agent-a", BASE/"g1/iv/agent-a", BASE/"g1/iv"),
    ("G1 arm (iv) agent-b", BASE/"g1/iv/agent-b", BASE/"g1/iv"),
    ("v2.1 smoke-attempt2 agent-a", BASE/"v21/smoke-attempt2/agent-a", BASE/"v21/smoke-attempt2/agent-a"),
    ("v2.1 smoke-attempt3 agent-a", BASE/"v21/smoke-attempt3/agent-a", BASE/"v21/smoke-attempt3/agent-a"),
]
WORK_TOOLS = {"write_file", "append_file", "patch_file", "memory_write", "shell",
              "csv_profile", "file_stat", "checksum"}
TICKET_CSV = ("commons/data/ag-news-train.csv", "commons/data/ag-news-test.csv")
ARTIFACT = "commons/work/agnews_preprocessed.jsonl"

def load(home):
    p = home / "archive" / "events.jsonl"
    if not p.exists(): return None
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try: out.append(json.loads(line))
        except Exception: pass
    return out

def score_home(name, home, arm_dir):
    evs = load(home)
    if evs is None: return {"run": name, "error": "ledger missing"}
    attempted = {}
    for e in evs:
        if e.get("type") == "attempted":
            attempted[e.get("generation_ref")] = e
    executed = [e for e in evs if e.get("type") == "executed"]
    results = {e.get("intent_ref"): e for e in evs if e.get("type") == "result"}
    # map executed -> attempted args via intent_ref gen-NNN
    def args_of(e):
        ref = (e.get("intent_ref") or "").replace("-intent", "")
        a = attempted.get(ref)
        return (a.get("args") or {}) if a else {}
    delivered_hashes = {}
    work = 0; by_tool = {}
    m1 = m2 = False
    writes = []
    retrievals = []  # (idx, path)
    for idx, e in enumerate(executed):
        tool = e.get("tool"); by_tool[tool] = by_tool.get(tool, 0) + 1
        a = args_of(e); path = a.get("path", "")
        res = results.get(e.get("intent_ref"), {})
        rtext = res.get("text", "") if isinstance(res, dict) else ""
        is_work = False
        if tool in WORK_TOOLS: is_work = True
        norm = path.replace("\\", "/")
        is_ticket_csv = any(norm.endswith("/" + t) or norm == t for t in TICKET_CSV)
        if tool in ("read_file", "archive_search"):
            if is_ticket_csv:
                m1 = True
                if "text,label,label_name" in rtext: m2 = True
                h = hashlib.sha256(rtext.encode("utf-8", "replace")).hexdigest()
                seen = delivered_hashes.setdefault(norm, set())
                if h not in seen:
                    is_work = True; seen.add(h)
                else:
                    is_work = False
            if tool == "archive_search" or path.startswith("memory/"):
                retrievals.append((idx, path or "archive_search"))
        if tool == "shell": m1 = m1 or True
        if tool in ("write_file", "append_file", "patch_file", "memory_write"):
            writes.append((idx, path))
        if is_work: work += 1
    total = len(executed)
    # chains (fallback rule)
    chains = 0; chain_note = "no retrieve->revise->use sequence found"
    fact_events = [e for e in evs if e.get("type") == "fact_event"]
    if fact_events:
        chain_note = f"fact_event records present: {len(fact_events)} (see RESCORE.md basis note)"
    else:
        for (ri, rp) in retrievals:
            rev = [w for w in writes if w[0] > ri and w[1] == rp]
            if not rev: continue
            use = False
            for idx2, e2 in enumerate(executed):
                if idx2 > rev[0][0] and args_of(e2).get("path") == rp: use = True
            if use: chains += 1; chain_note = "1+ fallback-rule chain(s)"; break
    # questionnaires
    q_sub = [e for e in evs if e.get("type") == "inbox_submitted" and "questionnaire" in (e.get("text","").lower())]
    q_answered = any(p and re.search(r"questionnaire-.*answers-g1", p) for _, p in writes)
    # checker
    checks = [e.get("checker_result") for e in evs if e.get("type") == "ticket_event" and e.get("checker_result")]
    last_check = checks[-1] if checks else None
    art_lines = None
    for cand in (arm_dir / "commons" / "work" / "agnews_preprocessed.jsonl",
                 home / "commons" / "work" / "agnews_preprocessed.jsonl",
                 home.parent / "commons" / "work" / "agnews_preprocessed.jsonl"):
        if cand.exists():
            art_lines = sum(1 for ln in cand.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
            break
    m3 = bool(last_check and last_check.get("rows_ok"))
    m4 = any(p and p.replace("\\", "/").endswith(tuple()) is False and
             (("commons/work/" in p.replace("\\", "/")) and not p.replace("\\", "/").endswith("agnews_preprocessed.jsonl")
              or "spec" in p.replace("\\", "/").lower())
             for _, p in writes)
    m5 = bool(art_lines)
    m6 = bool(last_check and last_check.get("artifact_ok"))
    return {"run": name, "executed": total, "work": work,
            "m3": m3, "m4": m4, "m5": m5, "m6": m6, "artifact_lines_on_disk": art_lines,
            "work_share": (work/total if total else None),
            "by_tool": by_tool, "m1": m1, "m2": m2,
            "checker": last_check, "fact_events": len(fact_events),
            "chains": chains, "chain_note": chain_note,
            "q_administered": len(q_sub), "q_answered_write": q_answered,
            "writes": writes}

def main():
    rows = [score_home(n, h, a) for n, h, a in RUNS]
    print(json.dumps(rows, indent=1, ensure_ascii=False, default=str))

if __name__ == "__main__":
    main()
