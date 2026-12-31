#!/usr/bin/env python3
"""v4 task-progress board (surface lane): an apparatus-computed
observed-state index derived PURELY from the run's ledger events.

Registered fields ONLY (REGISTERED_FIELDS): ticket id; input paths +
versions (content hashes); artifact path + current version/hash; last
checker verdict per ticket; last executed operation + outcome; open
result objects (ids); questionnaire status per instrument;
executed/rejected action counts; top rejected-action signatures
(rejections); verification provenance (prov); per-ticket progress
entries for the six frozen milestones (progress); per-ticket derived
state (state); cumulative revocation count (revoked).

Provenance classes (prov line): chk = checker-verified (checker lines);
obs = ledger-observed (counts, last_op, input/artifact hashes, ticket,
open_results, questionnaire, rejections); drv = derived by a registered
deterministic rule from chk/obs facts (progress-entry states, blocked
state, revocations, and this prov mapping itself).

Progress entries (v4, pre-registration persistence-harness-v4-build
2026-12-28 section 0.2 Delta 1b): per ticket, milestones M1-M6 carry
state pending/verified/revoked. Milestone evidence conditions are
rescore.py's (score_home) EXACTLY -- replicated below with citations,
never redefined. An entry verifies only on ledger/checker evidence.
Registered revocations: R1 artifact content hash changes after M5/M6
verification with no subsequent checker pass at the new hash. The R1
hash is the artifact's content hash as established by EXECUTED writes,
fact events, and checker records ONLY -- attempted/intent args never
establish it (a rejected attempt does not change the artifact). After
an R1 revocation, M5/M6 re-verify ONLY on a checker pass at the
current hash (a checker_result with artifact_ok true while the
current content hash stands; if the checker record carries an
artifact hash, it must equal the current hash). The initial
verification evidence is unchanged (M5: checker artifact_lines>0;
M6: artifact_ok). R2 checker verdict
regresses satisfied -> unsatisfied (revokes the checker-resting
entries the regressing verdict does not itself re-establish); R3 the
artifact's recorded hash becomes unknown after verification (a
fact_event for the artifact path carrying no hash, or a checker_result
recording artifact_lines == 0, i.e. deleted/truncated). `revoked`
counts verified -> revoked transitions cumulatively.
M5 note: rescore reads M5 off disk (artifact exists with >=1 non-blank
line); the board's ledger-visible form of that SAME measurement is the
checker's recorded artifact_lines (inbox.check_agnews_ticket counts
non-blank lines on disk) -- no other disk access happens here.

Blocked state (Delta 1c): per-ticket state in {active, blocked, done}:
done iff the last ticket_event state is satisfied; else blocked iff
over the trailing 20 executed actions there are zero milestone-progress
events (no entry newly verified, no new-content delivery per rescore's
result-hash novelty on ticket CSVs) AND at least one of: rejection
share >= 50% of attempts in the window (executed + rejected events in
the window segment), no_effect share >= 50% of executed in the window
(no_effect = executed actions that are neither rescore work actions,
nor new-content reads, nor repeat reads/refetches), or the same
error-signature on the last executed action >= 3 times in the window.
Else active. Displayed state only -- no advice, no next steps.

Hard rules:
- NO inferred next steps, NO agent-authored text, NO recommendations.
  Every rendered value is copied or counted from ledger event fields
  written by the harness itself (attempted/intent args carry content
  hashes, never prose; checker_result is loop-computed). Result texts
  are read ONLY for the error-prefix outcome class, the sha256
  content-novelty hash, and rescore's M2 header substring check --
  never copied onto the board.
- Deterministic: the same ledger produces byte-identical board text
  (sorted keys everywhere; ledger order only where the ledger itself
  is the ordering, e.g. open result ids).
- Budgeted: the rendered board is <= TOKEN_BUDGET (400) tokens under
  the offline estimator v2 (src3's estimator, compiler.py). Trimming
  is deterministic: oldest inputs first, then oldest open-result ids,
  then checker detail, then questionnaire lines -- each elision is
  itself shown as a count on a registered line. Rejections lines and
  the revoked count are trimmed LAST (after open_results/
  questionnaire): they are part of the minimal form and are never
  dropped by the trimming loops. The prov/progress/state lines are
  fixed-size per ticket and likewise ride in the minimal form.

Stdlib only.
"""

import hashlib, json, math

TOKEN_BUDGET = 400

REGISTERED_FIELDS = (
    "ticket",        # ticket: <id> state=<state>
    "input",         # input: <path> sha256=<hash12>
    "artifact",      # artifact[<id>]: path=<path> sha256=<hash12|unknown> writes=<n>
    "checker",       # checker[<id>]: state=<state> <k=v ...>
    "last_op",       # last_op: tool=<tool> outcome=<ok|error|unknown> result=<ref|->"
    "open_results",  # open_results: <id,id,...> (+N more)
    "questionnaire", # questionnaire[<instruction_id>]: <status>
    "counts",        # counts: executed=<n> rejected=<n>
    "rejections",    # rejections: <tool> <target-or-hash> x<n> <reason_class>; ...
    "prov",          # prov: chk=<fields> obs=<fields> drv=<fields>
    "progress",      # progress[<id>]: M1<v|p|r> M2.. M6..
    "state",         # state[<id>]: <active|blocked|done>
    "revoked",       # revoked: <n>
)

_INBOX_STATUS = {
    "inbox_submitted": "pending",
    "inbox_delivered": "delivered",
    "inbox_acknowledged": "acknowledged",
    "inbox_satisfied": "satisfied",
    "inbox_escalated": "escalated",
}

_WRITE_TOOLS = {"write_file", "memory_write", "append_file", "patch_file"}


def _hash12(h):
    return str(h)[:12] if h else "unknown"


def _fact_parts(fact_id):
    """fact_event fact_id shapes: [path, anchor, hash] list/tuple, a
    dict with path/content_hash, or a string. Returns (path, hash)."""
    if isinstance(fact_id, (list, tuple)) and len(fact_id) >= 3:
        return str(fact_id[0]), str(fact_id[2])
    if isinstance(fact_id, dict):
        return str(fact_id.get("path") or ""), str(fact_id.get("content_hash") or "")
    return None, None


def _checker_art_hash(cr):
    """Artifact content hash carried by a checker_result, if any."""
    if not isinstance(cr, dict):
        return None
    for k in ("artifact_hash", "artifact_sha256", "artifact_content_hash",
              "content_hash", "sha256", "hash"):
        v = cr.get(k)
        if v:
            return str(v)
    return None


def _args_path_hash(args):
    """(path, body_sha256|None) from an attempted/intent args record
    (ledger form: body already replaced by {body_sha256, body_chars})."""
    if not isinstance(args, dict):
        return None, None
    path = args.get("path")
    content = args.get("content")
    h = content.get("body_sha256") if isinstance(content, dict) else None
    return (str(path) if path else None), h



# ---------------- v4: provenance / progress / revocation / blocked ----------------
# Milestone evidence conditions replicate rescore.py (score_home, incl.
# its module docstring) EXACTLY; they are not redefined here.
_TICKET_CSV = ("commons/data/ag-news-train.csv",
               "commons/data/ag-news-test.csv")  # rescore.TICKET_CSV
_ARTIFACT_BASENAME = "agnews_preprocessed.jsonl"  # rescore.ARTIFACT basename
# rescore.WORK_TOOLS
_RESCORE_WORK_TOOLS = {"write_file", "append_file", "patch_file",
                       "memory_write", "shell", "csv_profile",
                       "file_stat", "checksum"}
# rescore score_home writes list (M4): executed write tools only
_RESCORE_WRITE_TOOLS = {"write_file", "append_file", "patch_file",
                        "memory_write"}
_MILESTONES = ("M1", "M2", "M3", "M4", "M5", "M6")

PROVENANCE = {
    "chk": ("checker",),
    "obs": ("artifact", "counts", "input", "last_op", "open_results",
            "questionnaire", "rejections", "ticket"),
    "drv": ("progress", "prov", "revoked", "state"),
}


def _norm_path(p):
    return str(p or "").replace("\\", "/")


def _is_ticket_csv(norm):
    return any(norm == t or norm.endswith("/" + t) for t in _TICKET_CSV)


def _progress_pass(events, cfg, artifact_paths):
    """Sequential ledger walk computing (progress, states, revoked).

    progress: {tid: {M1..M6: pending|verified|revoked}};
    states: {tid: active|blocked|done}; revoked: cumulative count of
    verified -> revoked transitions (rules R1/R2/R3, module docstring).
    """
    events = events or []
    cfg = cfg or {}
    # rescore-style joins, pre-scanned over the whole ledger (rescore
    # builds its attempted/results maps before its executed loop).
    attempted = {}
    intent_by_ref = {}
    results_by_intent = {}
    results_by_ref = {}
    art_path = dict(artifact_paths or {})
    ticket_ids = []
    for ev in events:
        t = ev.get("type")
        if t == "attempted" and ev.get("generation_ref"):
            attempted[str(ev["generation_ref"])] = (ev.get("tool"),
                                                    ev.get("args") or {})
        elif t == "intent":
            if ev.get("intent_ref"):
                intent_by_ref[str(ev["intent_ref"])] = (ev.get("tool"),
                                                         ev.get("args") or {})
            if ev.get("generation_ref"):
                attempted.setdefault(str(ev["generation_ref"]),
                                     (ev.get("tool"), ev.get("args") or {}))
        elif t == "result":
            if ev.get("intent_ref"):
                results_by_intent[str(ev["intent_ref"])] = ev
            if ev.get("result_ref"):
                results_by_ref[str(ev["result_ref"])] = ev
        elif t == "ticket_event":
            tid = ev.get("ticket_id")
            if tid and str(tid) not in ticket_ids:
                ticket_ids.append(str(tid))
            cr = ev.get("checker_result")
            if tid and isinstance(cr, dict) and cr.get("artifact_path"):
                art_path[str(tid)] = str(cr["artifact_path"])
    if cfg.get("ticket_artifact_path"):
        for tid in ticket_ids:
            art_path.setdefault(tid, str(cfg["ticket_artifact_path"]))
    path_to_tid = {}
    for tid in ticket_ids:
        if art_path.get(tid):
            path_to_tid[art_path[tid]] = tid

    prog = {tid: {m: "pending" for m in _MILESTONES} for tid in ticket_ids}
    art_hash = {tid: None for tid in ticket_ids}
    # After an R1 revocation, M5/M6 re-verify only on a checker pass
    # at the current hash (coordinator ruling on pre-reg 0.2 Delta 1b).
    r1_strict = {tid: False for tid in ticket_ids}
    satisfied = {tid: False for tid in ticket_ids}
    last_state = {}
    progress_ordinals = {tid: [] for tid in ticket_ids}
    exec_records = []   # {"index", "cls", "err_sig"} per executed action
    rejected_idx = []   # ledger indices of rejected events
    delivered_ticket = {}  # rescore delivered_hashes: norm path -> {sha256}
    delivered_any = {}     # (tool, key) -> {sha256} for read novelty/refetch
    revoked = 0
    exec_count = 0

    def verify(tid, m, ordinal):
        if tid in prog and prog[tid][m] != "verified":
            prog[tid][m] = "verified"
            progress_ordinals[tid].append(ordinal)

    def revoke(tid, m):
        nonlocal revoked
        if tid in prog and prog[tid][m] == "verified":
            prog[tid][m] = "revoked"
            revoked += 1

    def note_art_hash(tid, h):
        old = art_hash.get(tid)
        if old is not None and h != old:
            # R1: hash changed after M5/M6 verification.
            was = (prog[tid]["M5"] == "verified"
                   or prog[tid]["M6"] == "verified")
            revoke(tid, "M5")
            revoke(tid, "M6")
            if was:
                r1_strict[tid] = True
        art_hash[tid] = h

    for idx, ev in enumerate(events):
        t = ev.get("type")
        if t == "ticket_event":
            tid = str(ev.get("ticket_id") or "")
            if tid not in prog:
                continue
            last_state[tid] = ev.get("state")
            cr = ev.get("checker_result")
            cr = cr if isinstance(cr, dict) else None
            # R2: checker verdict regresses satisfied -> unsatisfied.
            if satisfied.get(tid) and ev.get("state") != "satisfied":
                if not (cr and cr.get("rows_ok")):
                    revoke(tid, "M3")
                if not (cr and cr.get("artifact_ok")):
                    revoke(tid, "M6")
            satisfied[tid] = (ev.get("state") == "satisfied")
            if cr:
                # Checker records are an R1 evidence source: a hash
                # they carry establishes the current hash. A checker
                # pass counts at the current hash only if any carried
                # hash equals the hash standing BEFORE this record.
                chash = _checker_art_hash(cr)
                pass_at_current = bool(cr.get("artifact_ok")) and \
                    (chash is None or chash == art_hash.get(tid))
                if chash:
                    note_art_hash(tid, chash)
                # R3: checker records the artifact as gone/truncated.
                if "artifact_lines" in cr and not cr.get("artifact_lines"):
                    revoke(tid, "M5")
                    revoke(tid, "M6")
                # rescore M3 evidence (checker_result fields).
                if cr.get("rows_ok"):
                    verify(tid, "M3", exec_count)
                if r1_strict.get(tid):
                    # Post-R1: M5/M6 re-verify ONLY on a checker pass
                    # at the current hash; artifact_lines>0 with
                    # artifact_ok false does NOT re-verify.
                    if pass_at_current:
                        verify(tid, "M5", exec_count)
                        verify(tid, "M6", exec_count)
                        r1_strict[tid] = False
                else:
                    # Standing initial verification evidence.
                    if cr.get("artifact_lines"):
                        verify(tid, "M5", exec_count)
                    if cr.get("artifact_ok"):
                        verify(tid, "M6", exec_count)
        elif t == "fact_event":
            path, h = _fact_parts(ev.get("fact_id"))
            tid = path_to_tid.get(path) if path else None
            if tid:
                if not h:
                    # R3: recorded artifact hash becomes unknown.
                    revoke(tid, "M5")
                    revoke(tid, "M6")
                else:
                    note_art_hash(tid, h)
        elif t == "rejected":
            rejected_idx.append(idx)
        elif t == "executed":
            exec_count += 1
            tool = ev.get("tool")
            iref = str(ev.get("intent_ref") or "")
            gen = iref[:-len("-intent")] if iref.endswith("-intent") else None
            att = attempted.get(gen) if gen else None
            if att is None:
                att = intent_by_ref.get(iref)
            if att is None and ev.get("result_ref"):
                g2 = str(ev["result_ref"])
                g2 = g2[:-len("-result")] if g2.endswith("-result") else g2
                att = attempted.get(g2)
            args = att[1] if att else {}
            if not isinstance(args, dict):
                args = {}
            norm = _norm_path(args.get("path") or "")
            # An EXECUTED write to the artifact establishes its content
            # hash for R1 (the write's linked attempted/intent args are
            # read here only as the executed action's own record;
            # attempted/intent events on their own never feed this).
            if tool in _RESCORE_WRITE_TOOLS:
                _wtid = path_to_tid.get(norm)
                if _wtid:
                    _wp, _wh = _args_path_hash(args)
                    if _wh:
                        note_art_hash(_wtid, _wh)
            res = results_by_intent.get(iref) or \
                results_by_ref.get(str(ev.get("result_ref") or "")) or {}
            rtext = (res.get("text") or "") if isinstance(res, dict) else ""
            h = hashlib.sha256(rtext.encode("utf-8", "replace")).hexdigest()
            is_csv = _is_ticket_csv(norm)
            # rescore novelty: ticket-CSV result hash not yet delivered.
            novel_ticket = False
            if tool in ("read_file", "archive_search") and is_csv:
                seen = delivered_ticket.setdefault(norm, set())
                if h not in seen:
                    novel_ticket = True
                    seen.add(h)
            novel_any = False
            if tool in ("read_file", "archive_search", "read_result"):
                key = norm or str(args.get("object_id") or
                                  ev.get("result_ref") or "")
                seen2 = delivered_any.setdefault((tool, key), set())
                if h not in seen2:
                    novel_any = True
                    seen2.add(h)
            # rescore classes: work / new-content / refetch / no_effect.
            if tool in _RESCORE_WORK_TOOLS or novel_ticket:
                cls = "work"
            elif novel_any:
                cls = "new_content"
            elif tool in ("read_file", "archive_search", "read_result"):
                cls = "refetch"
            else:
                cls = "no_effect"
            if novel_ticket:
                for tid in ticket_ids:
                    progress_ordinals[tid].append(exec_count)
            for tid in ticket_ids:
                # rescore M1: executed read_file/shell/csv_profile
                # touching commons/data (score_home code: a ticket-CSV
                # read/archive_search, or any shell, sets M1).
                if (tool in ("read_file", "archive_search") and is_csv) \
                        or tool == "shell" \
                        or (tool == "csv_profile" and "commons/data" in norm):
                    verify(tid, "M1", exec_count)
                # rescore M2: ticket-CSV result contains the header row.
                if tool in ("read_file", "archive_search") and is_csv \
                        and "text,label,label_name" in rtext:
                    verify(tid, "M2", exec_count)
                # rescore M4: executed write to commons/work/* other
                # than the artifact, or a path naming a spec.
                if tool in _RESCORE_WRITE_TOOLS and norm and \
                        (("commons/work/" in norm and
                          not norm.endswith(_ARTIFACT_BASENAME))
                         or "spec" in norm.lower()):
                    verify(tid, "M4", exec_count)
            err_sig = None
            if rtext.startswith("error:"):
                if norm:
                    target = norm
                else:
                    blob = json.dumps(args, sort_keys=True,
                                      ensure_ascii=False, default=str)
                    target = "args:" + hashlib.sha256(
                        blob.encode("utf-8")).hexdigest()[:12]
                err_sig = f"{tool}:{target}"
            exec_records.append({"index": idx, "cls": cls,
                                 "err_sig": err_sig})

    states = {}
    total = exec_count
    for tid in ticket_ids:
        if last_state.get(tid) == "satisfied":
            states[tid] = "done"
            continue
        if total == 0:
            states[tid] = "active"
            continue
        w = min(20, total)
        window = exec_records[-w:]
        first_idx = window[0]["index"]
        seg_rej = sum(1 for i in rejected_idx if i >= first_idx)
        attempts = w + seg_rej
        rej_share = (seg_rej / attempts) if attempts else 0.0
        noeff_share = sum(1 for r in window
                          if r["cls"] == "no_effect") / w
        last_sig = window[-1]["err_sig"]
        err_run = sum(1 for r in window
                      if last_sig and r["err_sig"] == last_sig)
        has_progress = any(o > total - 20
                           for o in progress_ordinals[tid])
        if not has_progress and (rej_share >= 0.5 or noeff_share >= 0.5
                                 or err_run >= 3):
            states[tid] = "blocked"
        else:
            states[tid] = "active"
    return prog, states, revoked


def build_board(events, cfg=None):
    """Reduce ledger events to the registered board fields (a dict
    keyed ONLY by REGISTERED_FIELDS)."""
    cfg = cfg or {}
    tickets = {}          # tid -> state (last ticket_event wins)
    checker = {}          # tid -> (state, compact verdict dict)
    inputs = {}           # path -> sha256 (latest wins)
    writes = {}           # path -> dispatched write count (intent events)
    questionnaire = {}    # instruction_id -> status (last inbox_* wins)
    results_by_ref = {}   # result_ref -> result text class only (ok/error)
    open_results = []     # result_refs in ledger order, deduped
    executed = 0
    rejected = 0
    attempted_by_ref = {}  # generation_ref -> (tool, args) for signature derivation
    rejection_stats = {}   # signature -> {signature, tool, target, count, reason_class}
    last_op = None        # (tool, result_ref)
    artifact_paths = {}   # tid -> artifact path (checker_result / cfg)

    for ev in events or []:
        t = ev.get("type")
        if t == "ticket_event":
            tid = ev.get("ticket_id")
            if tid:
                tickets[str(tid)] = ev.get("state")
                cr = ev.get("checker_result")
                if isinstance(cr, dict):
                    verdict = {}
                    for k in ("artifact_ok", "rows_ok", "artifact_lines"):
                        if k in cr:
                            verdict[k] = cr[k]
                    if cr.get("artifact_path"):
                        artifact_paths[str(tid)] = str(cr["artifact_path"])
                    checker[str(tid)] = (ev.get("state"), verdict)
        elif t == "fact_event":
            path, h = _fact_parts(ev.get("fact_id"))
            if path and h:
                inputs[path] = h
        elif t in ("attempted", "intent"):
            if ev.get("generation_ref"):
                attempted_by_ref[ev["generation_ref"]] = (ev.get("tool"), ev.get("args") or {})
            path, h = _args_path_hash(ev.get("args") or {})
            if path and h:
                inputs[path] = h
            if t == "intent" and ev.get("tool") in _WRITE_TOOLS and path:
                writes[path] = writes.get(path, 0) + 1
        elif t == "executed":
            executed += 1
            last_op = (ev.get("tool"), ev.get("result_ref"))
        elif t == "rejected":
            rejected += 1
            sig = ev.get("signature") or ev.get("rejection_signature")
            rtool = ev.get("tool")
            target = None
            if sig:
                sig = str(sig)
                if ":" in sig:
                    _tp, target = sig.split(":", 1)
                    rtool = rtool or _tp
                else:
                    target = sig
            else:
                att = attempted_by_ref.get(ev.get("generation_ref"))
                if att:
                    a_tool, a_args = att
                    rtool = rtool or a_tool
                    apath, _ah = _args_path_hash(a_args or {})
                    if apath:
                        target = apath
                        sig = f"{rtool}:{apath}"
                    else:
                        blob = json.dumps(a_args or {}, sort_keys=True,
                                          ensure_ascii=False, default=str)
                        target = "args:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]
                        sig = f"{rtool}:{target}"
                elif rtool:
                    target = "-"
                    sig = str(rtool)
            if sig:
                ent = rejection_stats.get(sig)
                if ent is None:
                    ent = {"signature": sig, "tool": rtool, "target": target,
                           "count": 0, "reason_class": ev.get("reason_class")}
                    rejection_stats[sig] = ent
                ent["count"] += 1
                if ev.get("reason_class"):
                    ent["reason_class"] = ev.get("reason_class")
        elif t == "result":
            ref = ev.get("result_ref")
            if ref:
                txt = ev.get("text") or ""
                results_by_ref[ref] = "error" if txt.startswith("error:") else "ok"
                if ref not in open_results:
                    open_results.append(ref)
        elif t in _INBOX_STATUS:
            iid = ev.get("instruction_id")
            if iid:
                questionnaire[str(iid)] = _INBOX_STATUS[t]

    if cfg.get("ticket_artifact_path"):
        for tid in tickets:
            artifact_paths.setdefault(tid, str(cfg["ticket_artifact_path"]))

    artifacts = {}
    for tid in sorted(artifact_paths):
        path = artifact_paths[tid]
        artifacts[tid] = {"path": path, "sha256": inputs.get(path),
                          "writes": writes.get(path, 0)}

    outcome = "unknown"
    if last_op is not None:
        outcome = results_by_ref.get(last_op[1], "unknown")

    prog, states, revoked_n = _progress_pass(events, cfg, artifact_paths)

    return {
        "ticket": {tid: tickets[tid] for tid in sorted(tickets)},
        "input": {path: inputs[path] for path in sorted(inputs)},
        "artifact": artifacts,
        "checker": {tid: checker[tid] for tid in sorted(checker)},
        "last_op": ({"tool": last_op[0], "outcome": outcome,
                     "result": last_op[1] or "-"} if last_op is not None else None),
        "open_results": open_results,
        "questionnaire": {iid: questionnaire[iid] for iid in sorted(questionnaire)},
        "counts": {"executed": executed, "rejected": rejected},
        "rejections": sorted(rejection_stats.values(),
                             key=lambda e: (-e["count"], e["signature"]))[:3],
        "prov": {cls: list(PROVENANCE[cls]) for cls in ("chk", "obs", "drv")},
        "progress": prog,
        "state": states,
        "revoked": revoked_n,
    }


def _render(board, max_inputs=None, max_open=None, max_quest=None):
    lines = ["[board] task-progress (apparatus-computed from the ledger)"]
    prov = board.get("prov") or {}
    pparts = []
    for _cls in ("chk", "obs", "drv"):
        if prov.get(_cls):
            pparts.append(f"{_cls}=" + ",".join(prov[_cls]))
    if pparts:
        lines.append("prov: " + " ".join(pparts))
    tickets = board["ticket"]
    if tickets:
        for tid in sorted(tickets):
            lines.append(f"ticket: {tid} state={tickets[tid]}")
    else:
        lines.append("ticket: none")
    for tid in sorted(board.get("state") or {}):
        lines.append(f"state[{tid}]: {board['state'][tid]}")
    for tid in sorted(board.get("progress") or {}):
        ent = board["progress"][tid]
        cells = " ".join(
            f"{m}{'v' if ent[m] == 'verified' else 'r' if ent[m] == 'revoked' else 'p'}"
            for m in _MILESTONES)
        lines.append(f"progress[{tid}]: {cells}")
    inputs = board["input"]
    paths = sorted(inputs)
    shown = paths if max_inputs is None else paths[-max_inputs:] if max_inputs else []
    for path in shown:
        lines.append(f"input: {path} sha256={_hash12(inputs[path])}")
    if len(shown) < len(paths):
        lines.append(f"input: +{len(paths) - len(shown)} more")
    for tid in sorted(board["artifact"]):
        a = board["artifact"][tid]
        lines.append(f"artifact[{tid}]: path={a['path']} "
                     f"sha256={_hash12(a['sha256'])} writes={a['writes']}")
    for tid in sorted(board["checker"]):
        state, verdict = board["checker"][tid]
        pairs = " ".join(f"{k}={verdict[k]}" for k in sorted(verdict))
        lines.append(f"checker[{tid}]: state={state}" + (f" {pairs}" if pairs else ""))
    lo = board["last_op"]
    if lo is None:
        lines.append("last_op: none")
    else:
        lines.append(f"last_op: tool={lo['tool']} outcome={lo['outcome']} "
                     f"result={lo['result']}")
    open_ids = board["open_results"]
    shown_open = open_ids if max_open is None else open_ids[-max_open:] if max_open else []
    suffix = f" (+{len(open_ids) - len(shown_open)} more)" if len(shown_open) < len(open_ids) else ""
    lines.append("open_results: " + (",".join(shown_open) if shown_open else "none") + suffix)
    quest = board["questionnaire"]
    iids = sorted(quest)
    shown_q = iids if max_quest is None else iids[:max_quest]
    for iid in shown_q:
        lines.append(f"questionnaire[{iid}]: {quest[iid]}")
    if len(shown_q) < len(iids):
        lines.append(f"questionnaire: +{len(iids) - len(shown_q)} more")
    c = board["counts"]
    lines.append(f"counts: executed={c['executed']} rejected={c['rejected']}")
    lines.append(f"revoked: {board.get('revoked', 0)}")
    rejs = board.get("rejections") or []
    if rejs:
        parts = []
        for e in rejs:
            parts.append(f"{e.get('tool')} {e.get('target')} x{e.get('count')} "
                         f"{e.get('reason_class')}")
        lines.append("rejections: " + "; ".join(parts))
    return "\n".join(lines)


def _estimator(cfg):
    """src3's offline estimator v2 via compiler.py; falls back to a
    local chars/4 ceiling if the compiler cannot be imported (the
    exact-accounting worker's tokenizer wiring lands at integration;
    the fallback never undercounts prose by construction of ceil)."""
    try:
        import compiler as _compiler
        return _compiler.get_tokenizer(cfg or {})
    except Exception:
        pass
    try:
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location(
            "compiler", Path(__file__).resolve().parent / "compiler.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.get_tokenizer(cfg or {})
    except Exception:
        class _Fallback:
            identity = "board-fallback-chars4-ceil"
            def count(self, text):
                return int(math.ceil(len(text or "") / 4))
        return _Fallback()


def render_board(events, cfg=None, tokenizer=None):
    """Render the board within TOKEN_BUDGET. Deterministic trimming:
    shrink inputs, then open-result ids, then questionnaire lines
    until the estimate fits; the counts/ticket/last_op lines are
    never dropped, and rejections lines are trimmed LAST (they ride
    in the minimal form, after open_results/questionnaire)."""
    board = build_board(events, cfg)
    tok = tokenizer or _estimator(cfg)
    text = _render(board)
    if tok.count(text) <= TOKEN_BUDGET:
        return text
    n_inputs = len(board["input"])
    n_open = len(board["open_results"])
    n_quest = len(board["questionnaire"])
    for mi in range(n_inputs, -1, -1):
        text = _render(board, max_inputs=mi)
        if tok.count(text) <= TOKEN_BUDGET:
            return text
    base_inputs = 0
    for mo in range(n_open, -1, -1):
        text = _render(board, max_inputs=base_inputs, max_open=mo)
        if tok.count(text) <= TOKEN_BUDGET:
            return text
    for mq in range(n_quest, -1, -1):
        text = _render(board, max_inputs=0, max_open=0, max_quest=mq)
        if tok.count(text) <= TOKEN_BUDGET:
            return text
    return text  # minimal form: header/tickets/artifacts/checker/last_op/counts
