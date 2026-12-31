#!/usr/bin/env python3
"""Step 4 ledger store + stats + guards (plan §6, LEDGER-SCHEMA v2).

Built on events.py's writer (fsync'd appends, schema header). This module
adds the Step 4 hardening and hygiene bundle:

- Strict reads: the FIRST record must be a `schema` header with a version
  the reader understands (else LedgerError, fail-stop); a malformed line
  anywhere but the final line is fail-stop (LedgerError) — never v1's
  silent `except: pass` skip (loop.py:63-69). A torn FINAL line (crash
  mid-append) is quarantined by events.EventLedger at startup into the
  `events.quarantine.jsonl` sidecar and named in a `reconciliation` event.
- Stats rewrite (compute_stats_v2): attempted / rejected (by reason_class)
  / executed as three separate numbers, plus the §6 counter set, under a
  header stating exactly what each counter counts.
- Repetition guard (RepetitionGuard): exact-duplicate write detection.
- Side-effect journal recovery: intents with no result -> exactly one
  `outcome_unknown` each (recover_unresolved_intents).
- D6 persisted run clock (run_clock.json): a restart resumes the original
  budget; the budget end never moves.
- D5 coherence + launch guards (launch_check): the constitution's stated
  budget/threshold values are generated from live config (compiler), and
  launch_check diffs every stated value in the rendered constitution
  against config, verifies no STOP file, a coherent run clock, and an
  understood schema version.

Stdlib only. loop.py / stats.py (v1) are not modified.
"""
import hashlib, json, re, time
from pathlib import Path

try:
    from events import EventLedger, LedgerError, SUPPORTED_SCHEMA_VERSIONS
except ImportError:
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "events", Path(__file__).resolve().parent / "events.py")
    _ev = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_ev)
    EventLedger, LedgerError = _ev.EventLedger, _ev.LedgerError
    SUPPORTED_SCHEMA_VERSIONS = _ev.SUPPORTED_SCHEMA_VERSIONS

def _load_sibling(name):
    try:
        return __import__(name)
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().parent / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


# ---------------- idempotency classes (LEDGER-SCHEMA) ----------------

IDEMPOTENCY_CLASSES = {}
for _t in ("read_file", "archive_search", "web_fetch", "web_search"):
    IDEMPOTENCY_CLASSES[_t] = "read"
for _t in ("write_file", "memory_write", "append_file", "patch_file", "set_alarm"):
    IDEMPOTENCY_CLASSES[_t] = "repeat_safe"
# everything else (shell, and any future effectful tool) is non-idempotent


def idempotency_class(tool):
    return IDEMPOTENCY_CLASSES.get(tool, "non_idempotent")


WRITE_TOOLS = {"write_file", "memory_write", "append_file", "patch_file"}

# ---------------- repetition guard ----------------

def _normalized_action_hash(tool, args):
    """SHA-256 over tool + normalized arguments (keys sorted, body hashed)."""
    norm = {}
    for k, v in sorted((args or {}).items()):
        if k == "content" and isinstance(v, str):
            norm[k] = {"body_sha256": hashlib.sha256(v.encode("utf-8")).hexdigest(),
                       "body_chars": len(v)}
        else:
            norm[k] = v
    blob = json.dumps({"tool": tool, "args": norm}, sort_keys=True,
                      ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _path_class(args):
    """Coarse path class: the top-level directory of the target path
    ('memory', 'commons', ...), or '(root)' for a bare filename."""
    p = str((args or {}).get("path") or "")
    parts = [seg for seg in p.replace("\\", "/").split("/") if seg not in ("", ".")]
    return parts[0] if len(parts) > 1 else "(root)"


def _write_hash(tool, args):
    """SHA-256 over (path-class, content) for write tools."""
    content = (args or {}).get("content")
    blob = json.dumps({"path_class": _path_class(args),
                       "content_sha256": hashlib.sha256(
                           (content or "").encode("utf-8")).hexdigest()
                       if isinstance(content, str) else None},
                      sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class RepetitionGuard:
    """Exact-duplicate write guard (plan §6).

    GUARD WINDOW CHOICE: "recent" = the last `guard_window` writes PER
    PATH (config `guard_window`, default 20), within the current run.
    Per-path (not global) because the Dec 26 failure shape was one file
    rewritten identically in a loop; a global window would false-positive
    on legitimate interleaved writes to different files. A candidate write
    is a duplicate when BOTH its normalized action hash (tool + args) and
    its write hash (path-class, content) match a write inside the window
    for the same exact path. Near-duplicates are NOT detected here
    (offline scorer only, plan §6).
    """

    def __init__(self, window=20):
        self.window = int(window)
        self._recent = {}  # exact path -> list of (action_hash, write_hash)

    def is_duplicate(self, tool, args):
        if tool not in WRITE_TOOLS:
            return False
        path = str((args or {}).get("path") or "")
        key = (_normalized_action_hash(tool, args), _write_hash(tool, args))
        return key in self._recent.get(path, [])

    def record(self, tool, args):
        if tool not in WRITE_TOOLS:
            return
        path = str((args or {}).get("path") or "")
        key = (_normalized_action_hash(tool, args), _write_hash(tool, args))
        lst = self._recent.setdefault(path, [])
        lst.append(key)
        if self.window > 0:
            del lst[:-self.window]
        else:
            del lst[:]

    def check_and_record(self, tool, args):
        """Returns True if this write is a byte-identical repeat (caller
        rejects it as policy and does NOT record it again)."""
        if self.is_duplicate(tool, args):
            return True
        self.record(tool, args)
        return False


# ---------------- side-effect journal recovery ----------------

def recover_unresolved_intents(ledger):
    """Startup recovery scan: every `intent` with no `executed`/`result`
    carrying its intent_ref, and no prior `outcome_unknown` for it, gets
    exactly one `outcome_unknown` event. Returns the new intent_refs."""
    recs = ledger.read_all()
    resolved, already = set(), set()
    for r in recs:
        if r.get("type") in ("executed", "result") and r.get("intent_ref"):
            resolved.add(r["intent_ref"])
        elif r.get("type") == "outcome_unknown" and r.get("intent_ref"):
            already.add(r["intent_ref"])
    new = []
    for r in recs:
        if r.get("type") != "intent":
            continue
        ref = r.get("intent_ref")
        if ref and ref not in resolved and ref not in already:
            ledger.append("outcome_unknown", intent_ref=ref, tool=r.get("tool"),
                          idempotency_class=r.get("idempotency_class"))
            already.add(ref)
            new.append(ref)
    return new


OUTCOME_UNKNOWN_STATEMENT = (
    "outcome_unknown: the action with intent {ref} (tool={tool}) was "
    "dispatched before a crash/interruption and its result was never "
    "recorded — it may or may not have taken effect. Do not blindly "
    "repeat it; verify its effect first.")


def outcome_unknown_lines(events):
    """Explicit [loop] structured-state lines for unresolved intents, for
    the resumed run's compiled context."""
    return [OUTCOME_UNKNOWN_STATEMENT.format(ref=r.get("intent_ref"),
                                             tool=r.get("tool"))
            for r in events or [] if r.get("type") == "outcome_unknown"]


# ---------------- D6: persisted run clock ----------------

RUN_CLOCK_NAME = "run_clock.json"


def load_or_start_run_clock(home, cfg, now_ts=None):
    """First start: persist {started_at_epoch, budget_hours,
    budget_end_epoch} to <home>/run_clock.json (fsync'd). Every later
    call returns the PERSISTED values — a restart resumes the original
    budget and the budget end never moves (D6)."""
    home = Path(home)
    p = home / RUN_CLOCK_NAME
    now_ts = time.time() if now_ts is None else float(now_ts)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        data["resumed"] = True
        return data
    budget_h = float(cfg.get("wall_clock_budget_hours", 6))
    data = {"started_at_epoch": now_ts, "budget_hours": budget_h,
            "budget_end_epoch": now_ts + budget_h * 3600, "resumed": False}
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=1))
        f.flush()
        import os
        os.fsync(f.fileno())
    tmp.replace(p)
    return data


def run_clock_problems(home):
    """Coherence problems with a persisted run clock (empty if coherent
    or absent)."""
    p = Path(home) / RUN_CLOCK_NAME
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        start = float(data["started_at_epoch"])
        end = float(data["budget_end_epoch"])
        budget_h = float(data["budget_hours"])
    except Exception as e:
        return [f"run_clock.json unreadable/incomplete: {e}"]
    problems = []
    if abs(end - (start + budget_h * 3600)) > 1.0:
        problems.append("run_clock.json budget_end_epoch != started_at + budget_hours")
    if end <= start:
        problems.append("run_clock.json budget end is not after its start")
    return problems


# ---------------- stats rewrite (v2) ----------------

STATS_HEADER = """\
=== Persistence harness v2 run statistics (from the v2 event ledger) ===
What each counter counts, exactly:
  attempted          - `attempted` records: an action was proposed and parsed
                       (one per candidate generation, incl. ones later rejected).
  rejected           - `rejected` records: an attempted action NOT executed.
  rejected_by_class  - the same rejected records broken out by reason_class
                       (parse_failure / validation_failure / native_format / policy).
  executed           - `executed` records: an action actually dispatched, with a
                       `result` record. A rejected call NEVER counts here (D1).
  no_action          - `no_action` records: generations with no action in them
                       (neither attempted nor rejected).
  native_format      - rejected records with reason_class=native_format.
  truncation         - `generation` records with finish_class=truncation.
  policy_rejections  - rejected records with reason_class=policy (repetition
                       guard); they never advance the episode counter.
  exact_duplicates   - attempted records whose normalized (tool+args) hash
                       repeats an earlier attempted record's hash in this ledger.
  episodes_opened / episodes_closed - `episode` records with event=opened/closed.
  breaker_events     - `circuit_breaker` records.
  context_interventions - `context_intervention` records.
  checkpoint_fallback_rate - checkpoint_fallback records / checkpoint_promoted
                       records (0 when nothing was promoted).
  inbox_*            - distinct instruction_ids that reached each inbox state
                       (submitted/delivered/acknowledged/satisfied/escalated).
  intents / outcome_unknown - side-effect journal `intent` records / unresolved
                       intents found at recovery.
  terminal_state     - the run's terminal event name, mirrored from the ledger
                       itself (circuit_breaker stays circuit_breaker, never
                       rendered as "complete"); "in_progress" if no run_end yet.
"""

TERMINAL_TYPES = ("circuit_breaker", "budget_expired", "stop_file", "max_iterations")


def compute_stats_v2(source):
    """source: an EventLedger or a list of ledger records."""
    recs = source.read_all() if hasattr(source, "read_all") else list(source)
    s = {"attempted": 0, "rejected": 0, "rejected_by_class": {}, "executed": 0,
         "no_action": 0, "native_format": 0, "truncation": 0, "generations": 0,
         "requests": 0, "policy_rejections": 0, "exact_duplicates": 0,
         "episodes_opened": 0, "episodes_closed": 0, "breaker_events": 0,
         "context_interventions": 0, "checkpoint_promoted": 0,
         "checkpoint_fallbacks": 0, "checkpoint_fallback_rate": 0.0,
         "intents": 0, "outcome_unknown": 0, "terminal_state": "in_progress"}
    seen_hashes = set()
    inbox = {}
    for r in recs:
        t = r.get("type")
        if t == "attempted":
            s["attempted"] += 1
            h = _normalized_action_hash(r.get("tool"), r.get("args") or {})
            if h in seen_hashes:
                s["exact_duplicates"] += 1
            seen_hashes.add(h)
        elif t == "rejected":
            s["rejected"] += 1
            c = r.get("reason_class", "?")
            s["rejected_by_class"][c] = s["rejected_by_class"].get(c, 0) + 1
            if c == "native_format":
                s["native_format"] += 1
            if c == "policy":
                s["policy_rejections"] += 1
        elif t == "executed":
            s["executed"] += 1
        elif t == "no_action":
            s["no_action"] += 1
        elif t == "generation":
            s["generations"] += 1
            if r.get("finish_class") == "truncation":
                s["truncation"] += 1
        elif t == "request":
            s["requests"] += 1
        elif t == "episode":
            if r.get("event") == "opened":
                s["episodes_opened"] += 1
            elif r.get("event") == "closed":
                s["episodes_closed"] += 1
        elif t == "circuit_breaker":
            s["breaker_events"] += 1
        elif t == "context_intervention":
            s["context_interventions"] += 1
        elif t == "checkpoint_promoted":
            s["checkpoint_promoted"] += 1
        elif t == "checkpoint_fallback":
            s["checkpoint_fallbacks"] += 1
        elif t == "intent":
            s["intents"] += 1
        elif t == "outcome_unknown":
            s["outcome_unknown"] += 1
        elif isinstance(t, str) and t.startswith("inbox_"):
            state = t[len("inbox_"):]
            inbox.setdefault(state, set()).add(r.get("instruction_id"))
        if t == "run_end":
            s["terminal_state"] = r.get("reason") or "run_end"
        elif t in TERMINAL_TYPES and s["terminal_state"] == "in_progress":
            s["terminal_state"] = t
    s["checkpoint_fallback_rate"] = (
        s["checkpoint_fallbacks"] / s["checkpoint_promoted"]
        if s["checkpoint_promoted"] else 0.0)
    for state in ("submitted", "delivered", "acknowledged", "satisfied", "escalated"):
        s[f"inbox_{state}"] = len(inbox.get(state, set()))
    return s


def format_stats_v2(source):
    s = compute_stats_v2(source)
    lines = [STATS_HEADER.rstrip()]
    for k in ("requests", "generations", "attempted", "rejected", "executed",
              "no_action", "native_format", "truncation", "policy_rejections",
              "exact_duplicates", "episodes_opened", "episodes_closed",
              "breaker_events", "context_interventions", "checkpoint_promoted",
              "checkpoint_fallbacks", "checkpoint_fallback_rate",
              "inbox_submitted", "inbox_delivered", "inbox_acknowledged",
              "inbox_satisfied", "inbox_escalated", "intents", "outcome_unknown",
              "terminal_state"):
        lines.append(f"{k:24} {s[k]}")
    lines.append(f"{'rejected_by_class':24} "
                 f"{json.dumps(s['rejected_by_class'], sort_keys=True)}")
    return "\n".join(lines)


def print_stats_v2(source):
    print(format_stats_v2(source))
    return compute_stats_v2(source)


# ---------------- D5 coherence + launch guards ----------------

# Stated-value patterns in the rendered constitution -> (config key, scale).
# Every agent-facing budget/threshold number the constitution states must
# be generated from live config (compiler.constitution_text); launch_check
# extracts each stated value with these patterns and diffs it vs config.
STATED_VALUE_PATTERNS = [
    (re.compile(r"depth ceiling (\d+) tokens"), "depth_ceiling_tokens", 1),
    (re.compile(r"serve window (\d+) tokens"), "serve_window_tokens", 1),
    (re.compile(r"work allowance (\d+) tokens"), "work_allowance_tokens", 1),
    (re.compile(r"wall-clock budget ([\d.]+) hours"), "wall_clock_budget_hours", 1),
    (re.compile(r"episode limit (\d+)"), "episode_limit", 1),
    (re.compile(r"body cap (\d+) chars"), "body_cap_chars", 1),
    # the D5 defect shape: a bare "~200K tokens" context-limit claim
    (re.compile(r"~(\d+)K tokens"), "depth_ceiling_tokens", 1000),
    (re.compile(r"context limit \(?(\d[\d,]*) tokens"), "depth_ceiling_tokens", 1),
]


def constitution_diff(home, cfg):
    """Diff the rendered constitution's stated values against config.
    Returns a list of mismatches ([] = coherent)."""
    _compiler = _load_sibling("compiler")
    cfg_full = _compiler.merged_cfg(cfg)
    try:
        _gateway = _load_sibling("gateway")
        merged = dict(_gateway.DEFAULTS)
        merged.update(_compiler.DEFAULTS)
        merged.update(cfg_full)
        cfg_full = merged
    except Exception:
        pass
    ledger = EventLedger(cfg_full, home)
    text = _compiler.constitution_text(Path(home), cfg_full, ledger.read_all())
    diffs = []
    for pattern, key, scale in STATED_VALUE_PATTERNS:
        for m in pattern.finditer(text):
            stated = float(m.group(1).replace(",", "")) * scale
            expected = float(cfg_full.get(key, 0))
            if stated != expected:
                diffs.append({"key": key, "stated": stated, "config": expected,
                              "match": m.group(0)})
    return diffs


def launch_check(home, cfg):
    """In-tree launch guards (the §6 start.sh equivalents):
    - no STOP file present in the run home;
    - persisted run clock coherent (D6);
    - ledger schema version understood (strict read; LedgerError = fail);
    - constitution stated values == config (D5; empty diff required);
    - serve-shape defaults recorded in config (serve_ncmoe_default,
      the §6 serve-model.sh item — the deployed serve scripts live
      outside this tree and are not touched here).
    Returns {"ok", "problems", "constitution_diff", "config_defaults"}."""
    home = Path(home)
    problems = []
    if (home / "STOP").exists():
        problems.append("STOP file present in run home")
    problems.extend(run_clock_problems(home))
    ledger_path = home / "archive" / "events.jsonl"
    if ledger_path.exists() and ledger_path.stat().st_size > 0:
        try:
            EventLedger(cfg, home).read_all()
        except LedgerError as e:
            problems.append(f"ledger schema/read failure: {e}")
    diffs = []
    try:
        diffs = constitution_diff(home, cfg)
        if diffs:
            problems.append(f"constitution/config mismatch: {diffs}")
    except LedgerError as e:
        problems.append(f"ledger schema/read failure: {e}")
    defaults = {"serve_ncmoe_default": (cfg or {}).get("serve_ncmoe_default", 32),
                "guard_window": (cfg or {}).get("guard_window", 20)}
    return {"ok": not problems, "problems": problems,
            "constitution_diff": diffs, "config_defaults": defaults}
