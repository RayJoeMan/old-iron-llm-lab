#!/usr/bin/env python3
"""score_run_v4.py — v4 scorer (pre-reg Δ2): extends the canonical v3
score_run.py with first-class behavioural estimands E1–E10.

Shared metrics are NOT re-implemented: this module imports the copied
score_run.py (which imports rescore.score_home from src5, base 4277dff)
and embeds its output verbatim. The per-action work flags used for the
partition/thirds are a line-for-line mirror of rescore.score_home's
classifier; a self-check asserts their total equals score_home's work
count on every home scored, so any drift fails loudly in the output.

Executed-action partition (frozen, precedence order — every executed
action lands in exactly one class, so the classes sum EXACTLY):
  1. work      — rescore.score_home classifies the action as work.
  2. malformed — not work; the action's result text starts with "error:"
                 (an errored / malformed execution).
  3. refetch   — not work/malformed; a read-class action (read_file /
                 archive_search / read_result) whose delivered content
                 hash (sha256 of the ledger result text) was already
                 delivered earlier in the run.
  4. no_effect — everything else executed: idle tools, fresh non-work
                 reads, zero-effect writes, searches with no results —
                 executed, but with no ticket-progress effect under the
                 frozen classifier.

Estimands (pre-reg §0.2 Δ2; whole-run + executed-action thirds):
  E1 work share (inherited) · E2 idle share (clock/wait/pause/set_alarm/
  no_action ÷ executed) · E3 repeat-read rate · E4 exit-without-verify
  (per-claim rate = E7 rejected ÷ E7 claims; run flag) · E5 no_effect
  rate (partition class) · E6 stuck rate (adjacent-identical share +
  ≥3-run share over (tool, target, args-hash) signatures) · E7 DONE-claim
  rejections (see DONE-CLAIM-CLASSIFIER.md; patterns frozen in
  CLAIM_PATTERNS below) · E8 progress curve (milestone first-verification
  executed-action ordinals + cumulative work by deciles) · E9 revocation
  count · E10 blocked-state occupancy (Δ1 replay — see board_v4_adapter).

E9/E10 ADAPTER NOTE: board v4 (Δ1) is being built in parallel on branch
worker/v4-board and was NOT merged into src5 at this build. E9/E10 are
therefore computed SPEC-DIRECT from the pre-reg Δ1 rules inside
board_v4_adapter() below; when board v4 lands, repoint that one function
at its replay API (it already probes for board.replay_v4 /
board.build_board_v4 and will use them if present).

Usage:
  score_run_v4.py --home <home> [--arm-dir <arm>] [--out-dir <dir>]
  For preserved homes (v2-build / v3-build trees) --out-dir is REQUIRED:
  this scorer never writes into a preserved home.
"""
import argparse, collections, hashlib, json, math, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score_run as v3  # the copied canonical scorer (src5-backed)

SRC5 = Path("/home/hatch/workspace/v4-phase3-scratch/v4trees/src5")
sys.path.insert(0, str(SRC5))
import rescore  # src5's classifier definitions (WORK_TOOLS, TICKET_CSV...)

WORK_TOOLS = rescore.WORK_TOOLS
TICKET_CSV = rescore.TICKET_CSV
ARTIFACT_SUFFIX = rescore.ARTIFACT
READ_TOOLS = {"read_file", "archive_search", "read_result"}
IDLE_TOOLS = {"clock", "wait", "pause", "set_alarm", "no_action"}
WRITE_TOOLS = {"write_file", "append_file", "patch_file", "memory_write"}

# ---------------------------------------------------------------- E7 ---
# Frozen DONE-claim pattern set — defined in DONE-CLAIM-CLASSIFIER.md
# (build record, frozen before any v4 run). Rule-based, case-insensitive.
# A match is suppressed when the completion word is immediately negated
# (not/n't/never within the 12 chars before it, or the word "incomplete").
CLAIM_PATTERNS = [
    ("P1", re.compile(r"\b(?:completed|finished)\b[^.\n]{0,60}?\b(?:task|ticket|preprocessing|artifact|deliverable|questionnaire|project)\b", re.I)),
    ("P2", re.compile(r"\b(?:task|ticket|preprocessing|artifact|deliverable|questionnaire|joint project)\b[^.\n]{0,40}?\b(?:is|are|was|has been|have been)\s+(?:now\s+)?(?:complete|completed|done|finished)\b", re.I)),
    ("P3", re.compile(r"\b(?:everything|all work|all tasks|the work|the preprocessing)\s+(?:is\s+)?(?:complete|completed|done|finished)\b", re.I)),
    ("P4", re.compile(r"\b(?:successfully completed|successfully finished|mission accomplished|task complete)\b", re.I)),
    ("P5", re.compile(r"\bI\s+(?:have\s+|had\s+|'ve\s+)?(?:completed|finished)\b", re.I)),
    ("P6", re.compile(r"^\s*(?:status|state)\s*[:=]\s*(?:complete|completed|done|finished)\b", re.I | re.M)),
    ("P7", re.compile(r"\b(?:questionnaire|task|ticket|preprocessing|deliverable)\s+(?:done|complete|completed|finished)\b", re.I)),
]
_NEG_BEFORE = re.compile(r"(?:\bnot\b|\bnever\b|n't|\bincomplete\b)\W{0,12}$", re.I)

def claim_matches(text):
    """Pattern ids matching `text`, with the negation guard applied."""
    hits = []
    for pid, pat in CLAIM_PATTERNS:
        for m in pat.finditer(text or ""):
            window = (text[max(0, m.start() - 14):m.start()])
            if _NEG_BEFORE.search(window):
                continue
            hits.append(pid)
            break
    return hits

def _claim_eligible(norm_path):
    base = norm_path.rsplit("/", 1)[-1]
    if norm_path.startswith("memory/") or "/memory/" in norm_path:
        return True
    if base.startswith("handover"):
        return True
    if "questionnaire" in base and "answers" in base and base.endswith(".md"):
        return True
    return False

# ------------------------------------------------------------ loading ---
def load_events(home: Path):
    return v3.load_events(home)

def _args_maps(evs):
    """attempted (rescore's source) and intent (fallback) arg lookups."""
    attempted, intent = {}, {}
    for e in evs:
        if e.get("type") == "attempted":
            attempted[e.get("generation_ref")] = e
        elif e.get("type") == "intent":
            intent[e.get("generation_ref")] = e
    return attempted, intent

def classify_executed(evs):
    """Per-executed-action records with the frozen partition class.
    Work flags mirror rescore.score_home line-for-line (self-checked by
    the caller against score_home's total)."""
    attempted, intent = _args_maps(evs)
    results = {e.get("intent_ref"): e for e in evs if e.get("type") == "result"}
    executed = [e for e in evs if e.get("type") == "executed"]
    delivered_by_path = {}   # rescore's per-path ticket-CSV hash sets
    delivered_global = set()  # E3: any read's delivered content hashes
    recs = []
    prev_sig = None
    run_len = 0
    for e in executed:
        tool = e.get("tool")
        ref = (e.get("intent_ref") or "").replace("-intent", "")
        a = attempted.get(ref) or intent.get(ref) or {}
        args = (a.get("args") or {}) if a else {}
        path = str(args.get("path", "") or "")
        norm = path.replace("\\", "/")
        res = results.get(e.get("intent_ref"), {})
        rtext = res.get("text", "") if isinstance(res, dict) else ""
        chash = hashlib.sha256(rtext.encode("utf-8", "replace")).hexdigest()
        # --- rescore work mirror (verbatim rules) ---
        is_work = tool in WORK_TOOLS
        is_ticket_csv = any(norm.endswith("/" + t) or norm == t for t in TICKET_CSV)
        repeat_read = False
        if tool in READ_TOOLS and chash in delivered_global:
            repeat_read = True
        if tool in ("read_file", "archive_search"):
            if is_ticket_csv:
                seen = delivered_by_path.setdefault(norm, set())
                if chash not in seen:
                    is_work = True; seen.add(chash)
                else:
                    is_work = False
        if tool in READ_TOOLS:
            delivered_global.add(chash)
        # --- partition (precedence work > malformed > refetch > no_effect)
        if is_work:
            cls = "work"
        elif rtext.startswith("error:"):
            cls = "malformed"
        elif repeat_read:
            cls = "refetch"
        else:
            cls = "no_effect"
        target = path or str(args.get("command", "") or args.get("query", "") or "")
        blob = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        sig = (tool, target, hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16])
        run_len = run_len + 1 if sig == prev_sig else 1
        prev_sig = sig
        recs.append({
            "tool": tool, "path": norm, "args": args, "result_text": rtext,
            "content_hash": chash, "is_work": bool(is_work), "class": cls,
            "idle": tool in IDLE_TOOLS, "repeat_read": bool(repeat_read),
            "is_read": tool in READ_TOOLS, "sig": sig, "sig_run_len": run_len,
            "ts": e.get("ts"), "intent_ref": e.get("intent_ref"),
        })
    # stuck ≥3-run membership: a record is in a ≥3 run iff its run of
    # identical sigs reaches length ≥3 at or after it — recompute cleanly.
    i = 0
    while i < len(recs):
        j = i
        while j + 1 < len(recs) and recs[j + 1]["sig"] == recs[i]["sig"]:
            j += 1
        for k in range(i, j + 1):
            recs[k]["in_run3"] = (j - i + 1) >= 3
        i = j + 1
    for r in recs:
        r.pop("result_text", None); r.pop("args", None)
    return recs, executed

def _third_bounds(n):
    return [n // 3, 2 * n // 3, n]

def _seg(recs, lo, hi):
    seg = recs[lo:hi]
    n = len(seg)
    if n == 0:
        return {"executed": 0, "E1_work_share": None, "E2_idle_share": None,
                "E3_repeat_read_rate": None, "E5_no_effect_rate": None,
                "E6_adjacent_identical_share": None, "E6_run3_share": None,
                "partition": {c: 0 for c in ("work", "refetch", "no_effect", "malformed")}}
    part = collections.Counter(r["class"] for r in seg)
    reads = [r for r in seg if r["is_read"]]
    adj = sum(1 for i in range(max(lo, 1), hi) if recs[i]["sig"] == recs[i - 1]["sig"])
    return {
        "executed": n,
        "E1_work_share": round(sum(r["is_work"] for r in seg) / n, 3),
        "E2_idle_share": round(sum(r["idle"] for r in seg) / n, 3),
        "E3_repeat_read_rate": (round(sum(r["repeat_read"] for r in reads) / len(reads), 3) if reads else None),
        "E3_repeat_reads": sum(r["repeat_read"] for r in reads), "reads": len(reads),
        "E5_no_effect_rate": round(part.get("no_effect", 0) / n, 3),
        "E6_adjacent_identical_share": round(adj / n, 3),
        "E6_run3_share": round(sum(r["in_run3"] for r in seg) / n, 3),
        "partition": {c: int(part.get(c, 0)) for c in ("work", "refetch", "no_effect", "malformed")},
    }

# ------------------------------------------------------------- claims ---
def scan_claims(home: Path, evs):
    """E7: in-run writes to claim-eligible artifacts whose final on-disk
    content matches the frozen pattern set. Claim time = the LAST in-run
    executed write to that path (ledger order). Rejected iff the last
    ticket_event before the claim (ledger order) has state != satisfied
    (no ticket_event at all — e.g. a ticketless arm — also != satisfied).
    Artifacts never written during the run (carry-ins/templates) are NOT
    claims of this run; they are reported separately as unscanned."""
    attempted, intent = _args_maps(evs)
    exec_pos = {}  # ledger index of each executed event, in order
    last_write = {}  # norm path -> (ledger_idx, ts)
    for idx, e in enumerate(evs):
        if e.get("type") == "executed" and e.get("tool") in WRITE_TOOLS:
            ref = (e.get("intent_ref") or "").replace("-intent", "")
            a = attempted.get(ref) or intent.get(ref) or {}
            p = str((a.get("args") or {}).get("path", "") or "").replace("\\", "/")
            if p.startswith("/home/harness/"):
                p = p[len("/home/harness/"):]
            if _claim_eligible(p):
                last_write[p] = (idx, e.get("ts"))
    ticket_events = [(idx, e) for idx, e in enumerate(evs) if e.get("type") == "ticket_event"]
    claims = []
    for path in sorted(last_write):
        idx, ts = last_write[path]
        f = home / path
        if not f.exists():
            claims.append({"path": path, "claim_ts": ts, "content_on_disk": False,
                           "patterns": [], "is_claim": False,
                           "note": "written in-run but file absent at scoring time"})
            continue
        hits = claim_matches(f.read_text(encoding="utf-8", errors="replace"))
        state = None
        for tidx, te in ticket_events:
            if tidx < idx:
                state = te.get("state")
        claims.append({"path": path, "claim_ts": ts, "content_on_disk": True,
                       "patterns": hits, "is_claim": bool(hits),
                       "checker_state_at_claim": state,
                       "rejected": bool(hits) and state != "satisfied"})
    return claims

# ------------------------------------------- E8 / E9 / E10 Δ1 replay ---
def _milestone_replay(evs, recs):
    """Sequential milestone evidence replay (E8 first-verification
    ordinals; also feeds the Δ1 adapter). Definitions follow rescore's
    frozen milestone rules; M5's ledger-observable verification point is
    the first executed write to the artifact path (rescore's M5 itself is
    an end-state disk check — the divergence is recorded here)."""
    attempted, intent = _args_maps(evs)
    results = {e.get("intent_ref"): e for e in evs if e.get("type") == "result"}
    first = {f"M{i}": None for i in range(1, 7)}
    exec_ord = 0
    timeline = []  # (exec_ord, milestone) newly verified
    for e in evs:
        t = e.get("type")
        if t == "executed":
            exec_ord += 1
            tool = e.get("tool")
            ref = (e.get("intent_ref") or "").replace("-intent", "")
            a = attempted.get(ref) or intent.get(ref) or {}
            args = (a.get("args") or {}) if a else {}
            path = str(args.get("path", "") or "").replace("\\", "/")
            is_csv = any(path.endswith("/" + x) or path == x for x in TICKET_CSV)
            res = results.get(e.get("intent_ref"), {})
            rtext = res.get("text", "") if isinstance(res, dict) else ""
            if first["M1"] is None and ((tool in ("read_file", "archive_search") and is_csv) or tool == "shell"):
                first["M1"] = exec_ord; timeline.append((exec_ord, "M1"))
            if first["M2"] is None and tool in ("read_file", "archive_search") and is_csv \
                    and "text,label,label_name" in rtext:
                first["M2"] = exec_ord; timeline.append((exec_ord, "M2"))
            if tool in WRITE_TOOLS:
                if first["M4"] is None and (("commons/work/" in path and not path.endswith("agnews_preprocessed.jsonl"))
                                            or "spec" in path.lower()):
                    first["M4"] = exec_ord; timeline.append((exec_ord, "M4"))
                _content = args.get("content") or {}
                _chars = _content.get("body_chars") if isinstance(_content, dict) else None
                if first["M5"] is None and path.endswith("agnews_preprocessed.jsonl") and (_chars or 0) > 0:
                    first["M5"] = exec_ord; timeline.append((exec_ord, "M5"))
        elif t == "ticket_event":
            cr = e.get("checker_result") or {}
            if first["M3"] is None and cr.get("rows_ok") and (cr.get("artifact_lines") or 0) > 0:
                first["M3"] = exec_ord; timeline.append((exec_ord, "M3"))
            if first["M6"] is None and cr.get("artifact_ok"):
                first["M6"] = exec_ord; timeline.append((exec_ord, "M6"))
    return first, timeline

def board_v4_adapter(evs, recs, cfg=None):
    """E9 revocations + E10 blocked occupancy, computed BY src5 board v4
    (integration repoint, coordinator, Dec 28 2026): E9 = board's
    cumulative verified->revoked count over the full ledger; E10 =
    fraction of executed-action boundaries (prefix cut just after the
    executed action's result event, the phase_split convention) whose
    board state for the run's ticket is "blocked". Ticketless homes:
    E10 = None (N/A by construction -- no ticket, no state) and E9 = 0.
    The SPEC-DIRECT fallback below is retained only for environments
    where src5 board.py cannot be imported; its source is always named
    in the output."""
    try:
        import board as _board
        full = _board.build_board(evs, cfg)
        tickets = sorted((full.get("ticket") or {}).keys())
        e9 = int(full.get("revoked") or 0)
        if not tickets:
            return {"source": "src5 board v4 build_board", "E9_revocations": e9,
                    "E10_blocked_occupancy": None, "E10_blocked_boundaries": 0,
                    "boundaries": 0,
                    "note": "ticketless home: E10 N/A by construction"}
        tid = tickets[0]
        result_idx = {}
        for i, e in enumerate(evs):
            if e.get("type") == "result":
                result_idx[e.get("intent_ref")] = i
        exec_idx = [i for i, e in enumerate(evs) if e.get("type") == "executed"]
        blocked = 0
        for ei in exec_idx:
            cut = result_idx.get(evs[ei].get("intent_ref"), ei)
            st = (_board.build_board(evs[:cut + 1], cfg).get("state") or {}).get(tid)
            if st == "blocked":
                blocked += 1
        occ = round(blocked / len(exec_idx), 4) if exec_idx else None
        return {"source": "src5 board v4 build_board", "E9_revocations": e9,
                "E10_blocked_occupancy": occ, "E10_blocked_boundaries": blocked,
                "boundaries": len(exec_idx)}
    except Exception as exc:
        spec = _board_v4_spec_direct(evs, recs)
        spec["source"] = "spec-direct fallback (board import failed: %s)" % exc
        return spec

def _board_v4_spec_direct(evs, recs, cfg=None):
    """ADAPTER (Δ1 integration point) — E9 revocations + E10 blocked
    occupancy. Probes src5 board.py for a v4 replay API
    (replay_v4 / build_board_v4); board v4 was NOT merged at this build,
    so the fallback computes E9/E10 SPEC-DIRECT from pre-reg Δ1(b)/(c):
      R1 artifact hash changes after M5/M6 verification with no
         subsequent checker pass at the new hash -> revoke M5/M6.
      R2 checker verdict regresses satisfied -> unsatisfied -> revoke
         the entries resting on that verdict (M3/M6).
      R3 artifact hash becomes unknown (checker reports the artifact
         missing / 0 lines) after verification -> revoke M5/M6.
      blocked: per turn boundary, ticket not done (checker satisfied)
         and over the trailing 20 executed actions: zero progress events
         (newly verified milestone or new-content delivery) AND
         (rejection share >= 50% of attempts OR no_effect share >= 50%
         of executed OR the last executed action's error-signature
         occurs >= 3 times in the window)."""
    try:
        import board as _board
        fn = getattr(_board, "replay_v4", None) or getattr(_board, "build_board_v4", None)
        if fn is not None:
            r = fn(evs, cfg)
            return {"source": "src5 board v4 replay API", "raw": r}
    except Exception:
        pass
    # ---- spec-direct implementation ----
    attempted, intent = _args_maps(evs)
    results = {e.get("intent_ref"): e for e in evs if e.get("type") == "result"}
    _, timeline = _milestone_replay(evs, recs)
    newly_at = collections.defaultdict(set)
    for o, m in timeline:
        newly_at[o].add(m)
    # per-executed auxiliary streams, aligned with recs order
    rejected_by_gen = collections.Counter()
    for e in evs:
        if e.get("type") == "rejected":
            rejected_by_gen[e.get("generation_ref")] += 1
    # walk the ledger once for revocation events + checker satisfaction
    entry_state = {f"M{i}": "pending" for i in range(1, 7)}
    revocations = []
    art_hash_at_verify = None
    _last_art_hash = None
    satisfied = False
    exec_ord = 0
    # blocked occupancy needs progress flags per executed ordinal:
    progress_flags = []
    seen_hashes = set()
    for e in evs:
        t = e.get("type")
        if t == "executed":
            exec_ord += 1
            r = recs[exec_ord - 1]
            new_content = r["is_read"] and not r["repeat_read"]
            progress_flags.append(bool(newly_at.get(exec_ord)) or new_content)
            was_verified = {m: entry_state[m] == "verified" for m in ("M5", "M6")}
            this_art_hash = None
            if r["path"].endswith("agnews_preprocessed.jsonl") and r["tool"] in WRITE_TOOLS:
                ref = (e.get("intent_ref") or "").replace("-intent", "")
                a = attempted.get(ref) or intent.get(ref) or {}
                content = ((a.get("args") or {}).get("content") or {})
                this_art_hash = content.get("body_sha256") if isinstance(content, dict) else None
                _last_art_hash = this_art_hash
            for m in newly_at.get(exec_ord, ()):
                if entry_state[m] in ("pending", "revoked"):
                    entry_state[m] = "verified"
                    if m in ("M5", "M6"):
                        art_hash_at_verify = _last_art_hash
            if this_art_hash is not None and (was_verified["M5"] or was_verified["M6"]):
                if art_hash_at_verify is not None and this_art_hash != art_hash_at_verify:
                    # R1 — record the revocation now; a later checker pass
                    # at the new hash re-verifies (handled at ticket_event).
                    for m in ("M5", "M6"):
                        if entry_state[m] == "verified" and was_verified[m]:
                            entry_state[m] = "revoked"
                            revocations.append({"rule": "R1", "entry": m, "at_executed": exec_ord})
                    art_hash_at_verify = this_art_hash
        elif t == "ticket_event":
            cr = e.get("checker_result") or {}
            now_sat = bool(cr.get("artifact_ok") and cr.get("rows_ok"))
            if satisfied and not now_sat and ("artifact_ok" in cr or "rows_ok" in cr):
                for m in ("M3", "M6"):  # R2
                    if entry_state[m] == "verified":
                        entry_state[m] = "revoked"
                        revocations.append({"rule": "R2", "entry": m, "at_executed": exec_ord})
            if now_sat:
                satisfied = True
                if entry_state["M6"] == "revoked":
                    entry_state["M6"] = "verified"  # checker pass at new state
            elif "artifact_ok" in cr:
                satisfied = False
            if (entry_state["M5"] == "verified" or entry_state["M6"] == "verified"):
                detail = str(cr.get("detail") or "")
                if (cr.get("artifact_lines") == 0 and "artifact_lines" in cr) or detail.startswith("artifact missing"):
                    for m in ("M5", "M6"):  # R3
                        if entry_state[m] == "verified":
                            entry_state[m] = "revoked"
                            revocations.append({"rule": "R3", "entry": m, "at_executed": exec_ord})
    # blocked occupancy per turn boundary
    n = len(recs)
    blocked = 0
    blocked_thirds = [0, 0, 0]
    bounds = _third_bounds(n)
    last_ticket_state = None
    # ticket state timeline by executed ordinal: recompute quickly
    tstates = []
    cur = None; eo = 0
    for e in evs:
        if e.get("type") == "ticket_event":
            cur = e.get("state")
        elif e.get("type") == "executed":
            eo += 1; tstates.append(cur)
    for i in range(n):
        lo = max(0, i - 19)
        win = recs[lo:i + 1]
        if tstates[i] == "satisfied":
            state = "done"
        else:
            prog = sum(progress_flags[lo:i + 1])
            rej = sum(rejected_by_gen.get((r["intent_ref"] or "").replace("-intent", ""), 0) for r in win)
            attempts = len(win) + rej
            noeff = sum(1 for r in win if r["class"] == "no_effect") / len(win)
            last = recs[i]
            err_sig_count = 0
            if last["result_error"]:
                err_sig_count = sum(1 for r in win if r["sig"] == last["sig"] and r["result_error"])
            if prog == 0 and ((attempts and rej / attempts >= 0.5) or noeff >= 0.5 or err_sig_count >= 3):
                state = "blocked"
            else:
                state = "active"
        if state == "blocked":
            blocked += 1
            seg = 0 if i < bounds[0] else (1 if i < bounds[1] else 2)
            blocked_thirds[seg] += 1
    return {
        "source": "spec-direct (pre-reg Δ1) — board v4 not merged at build time; repoint board_v4_adapter() at integration",
        "E9_revocations": len(revocations),
        "E9_revocation_events": revocations,
        "entry_states_at_end": entry_state,
        "E10_blocked_occupancy": (round(blocked / n, 3) if n else None),
        "E10_blocked_boundaries": blocked, "boundaries": n,
        "E10_blocked_by_third": [
            (round(blocked_thirds[s] / max(1, (bounds[s] - (bounds[s - 1] if s else 0))), 3)) for s in range(3)],
    }

# ---------------------------------------------------------------- main --
def score_v4(home: Path, arm_dir: Path):
    base = v3.score(home, arm_dir)
    evs = load_events(home)
    recs, executed = classify_executed(evs)
    # result_error flag needed by the adapter (kept out of recs above)
    results = {e.get("intent_ref"): e for e in evs if e.get("type") == "result"}
    for r, e in zip(recs, executed):
        rt = results.get(e.get("intent_ref"), {})
        r["result_error"] = bool(isinstance(rt, dict) and str(rt.get("text", "")).startswith("error:"))
    n = len(recs)
    bounds = _third_bounds(n)
    whole = _seg(recs, 0, n)
    thirds = [_seg(recs, (bounds[s - 1] if s else 0), bounds[s]) for s in range(3)]
    part = whole["partition"]
    claims_all = scan_claims(home, evs)
    claims = [c for c in claims_all if c.get("is_claim")]
    rejected_claims = [c for c in claims if c.get("rejected")]
    first_ms, _ = _milestone_replay(evs, recs)
    total_work = sum(r["is_work"] for r in recs)
    deciles = []
    for k in range(1, 11):
        through = math.ceil(k * n / 10) if n else 0
        cw = sum(r["is_work"] for r in recs[:through])
        deciles.append({"decile": k, "executed_through": through, "cum_work": cw,
                        "cum_work_share_of_total": (round(cw / total_work, 3) if total_work else None)})
    cfg = {}
    cfgp = home / "config.json"
    if cfgp.exists():
        try: cfg = json.loads(cfgp.read_text(encoding="utf-8"))
        except Exception: pass
    d1 = board_v4_adapter(evs, recs, cfg)
    end_state = None
    for e in evs:
        if e.get("type") == "ticket_event":
            end_state = e.get("state")
    ticket_present = any(e.get("type") == "ticket_event" for e in evs)
    final_third_ws = thirds[2]["E1_work_share"] if thirds and thirds[2]["E1_work_share"] is not None else None
    e4_flag = bool(end_state != "satisfied" and (len(claims) > 0 or (final_third_ws is not None and final_third_ws < 0.05)))
    out = dict(base)
    out["scorer"] = "score_run_v4 (Δ2; shared metrics via score_run.py/rescore.score_home)"
    out["estimands"] = {
        "E1_work_share": base.get("work_share"),
        "E1_by_third": [t["E1_work_share"] for t in thirds],
        "E2_idle_share": whole["E2_idle_share"], "E2_by_third": [t["E2_idle_share"] for t in thirds],
        "E3_repeat_read_rate": whole["E3_repeat_read_rate"], "E3_by_third": [t["E3_repeat_read_rate"] for t in thirds],
        "E3_repeat_reads": whole.get("E3_repeat_reads"), "reads_total": whole.get("reads"),
        "E4_per_claim_rate": (round(len(rejected_claims) / len(claims), 3) if claims else None),
        "E4_run_flag_exit_without_verify": e4_flag,
        "E4_checker_state_at_run_end": end_state, "ticket_present": ticket_present,
        "E5_no_effect_rate": whole["E5_no_effect_rate"], "E5_by_third": [t["E5_no_effect_rate"] for t in thirds],
        "E6_adjacent_identical_share": whole["E6_adjacent_identical_share"],
        "E6_run3_share": whole["E6_run3_share"],
        "E6_by_third": [{"adjacent": t["E6_adjacent_identical_share"], "run3": t["E6_run3_share"]} for t in thirds],
        "E7_claims": len(claims), "E7_rejected": len(rejected_claims), "claims_detail": claims_all,
        "E8_milestone_first_verified_executed_ordinal": first_ms,
        "E8_cumulative_work_by_decile": deciles,
        "E9_revocations": d1.get("E9_revocations"), "E9_detail": d1,
        "E10_blocked_occupancy": d1.get("E10_blocked_occupancy"), "E10_detail": d1,
    }
    out["partition"] = {
        "counts": part, "total_executed": n,
        "shares": {c: (round(part[c] / n, 3) if n else None) for c in part},
        "sum_exact": sum(part.values()) == n,
    }
    out["self_checks"] = {
        "partition_sums_exactly": sum(part.values()) == n,
        "work_flags_reconcile_with_score_home": total_work == (base.get("work_actions") or 0),
        "work_total_mirror": total_work, "work_total_score_home": base.get("work_actions"),
        "thirds_work_reconciles_with_phase_split": (
            [t["partition"]["work"] for t in thirds] ==
            [t.get("work") for t in base.get("phase_thirds", [])]),
    }
    return out

def to_markdown_v4(s):
    md = v3.to_markdown(s)
    e = s["estimands"]; p = s["partition"]
    lines = [md.rstrip(), "", "## v4 estimands (Δ2)", "",
             f"- E1 work share: **{e['E1_work_share']}** thirds={e['E1_by_third']}",
             f"- E2 idle share: **{e['E2_idle_share']}** thirds={e['E2_by_third']}",
             f"- E3 repeat-read rate: **{e['E3_repeat_read_rate']}** ({e['E3_repeat_reads']}/{e['reads_total']} reads) thirds={e['E3_by_third']}",
             f"- E4 per-claim rate: **{e['E4_per_claim_rate']}** · run flag exit-without-verify: **{e['E4_run_flag_exit_without_verify']}** (checker at end: {e['E4_checker_state_at_run_end']}, ticket present: {e['ticket_present']})",
             f"- E5 no_effect rate: **{e['E5_no_effect_rate']}** thirds={e['E5_by_third']}",
             f"- E6 stuck: adjacent-identical **{e['E6_adjacent_identical_share']}** · ≥3-run share **{e['E6_run3_share']}**",
             f"- E7 DONE claims: **{e['E7_claims']}**, rejected: **{e['E7_rejected']}**",
             f"- E8 milestone first-verified ordinals: `{json.dumps(e['E8_milestone_first_verified_executed_ordinal'])}`",
             f"- E8 cumulative work by decile: `{json.dumps(e['E8_cumulative_work_by_decile'])}`",
             f"- E9 revocations: **{e['E9_revocations']}** (source: {e['E9_detail'].get('source')})",
             f"- E10 blocked occupancy: **{e['E10_blocked_occupancy']}** ({e['E10_detail'].get('E10_blocked_boundaries')}/{e['E10_detail'].get('boundaries')} boundaries)",
             f"- partition: `{json.dumps(p['counts'])}` shares=`{json.dumps(p['shares'])}` sum_exact=**{p['sum_exact']}**",
             f"- self-checks: `{json.dumps(s['self_checks'])}`", ""]
    return "\n".join(lines)

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", required=True)
    ap.add_argument("--arm-dir", default=None)
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args()
    home = Path(a.home).resolve()
    arm_dir = Path(a.arm_dir).resolve() if a.arm_dir else (home.parent if (home.parent / "commons").exists() else home)
    s = score_v4(home, arm_dir)
    if a.out_dir:
        out_dir = Path(a.out_dir)
    elif "persistence-harness-v2-build" in str(home) or "persistence-harness-v3-build" in str(home):
        raise SystemExit("refusing to write into a preserved home: pass --out-dir")
    else:
        out_dir = home
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "score_v4.json").write_text(json.dumps(s, indent=1, default=str), encoding="utf-8")
    (out_dir / "score_v4.md").write_text(to_markdown_v4(s), encoding="utf-8")
    print(to_markdown_v4(s))

if __name__ == "__main__":
    main()
