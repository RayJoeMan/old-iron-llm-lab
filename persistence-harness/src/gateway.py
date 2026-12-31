#!/usr/bin/env python3
"""Step 1 action gateway (CONTRACT.md, frozen Dec 27, 2026).

Replaces v1's `tools`-parameter call path with a harness-owned action
protocol over llama.cpp's native POST /completion endpoint:

- The loop renders the prompt itself (ChatML, contract §3). The server
  never sees a `tools` key, a `messages` array, or tool-call JSON.
- The model emits ONE fenced ```action header per generation (§5); for
  body-carrying tools the body is the remainder of the generation.
- Failures (server_error / parse_failure / validation_failure /
  native_format / no_action / truncation) are observations returned to
  the model, and retries go through the §6 perturbation ladder.
- Every step is written to the v2 event ledger (events.py).

Stdlib only. v1 machinery (validate_tool_call, validation_feedback,
classify_model_error, confine, execute_tool) is carried over from loop.py
unchanged; loop.py itself is not modified.
"""
import hashlib, json, re, sys, time, urllib.request
from pathlib import Path

try:
    import loop
except ImportError:  # loaded by file path without the harness dir on sys.path
    import importlib.util
    _spec = importlib.util.spec_from_file_location("loop", Path(__file__).resolve().parent / "loop.py")
    loop = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(loop)
try:
    from events import EventLedger
except ImportError:
    import importlib.util
    _spec = importlib.util.spec_from_file_location("events", Path(__file__).resolve().parent / "events.py")
    _ev = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_ev)
    EventLedger = _ev.EventLedger
try:
    import inbox as _inbox_mod
except ImportError:
    import importlib.util
    _spec = importlib.util.spec_from_file_location("inbox", Path(__file__).resolve().parent / "inbox.py")
    _inbox_mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_inbox_mod)
try:
    import ledger as _ledger_mod
except ImportError:
    import importlib.util
    _spec = importlib.util.spec_from_file_location("ledger", Path(__file__).resolve().parent / "ledger.py")
    _ledger_mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_ledger_mod)

# ---------------- config ----------------

DEFAULTS = dict(loop.DEFAULTS)
DEFAULTS.update({
    "action_format": "1",
    "backend": "local",
    "catalog_model": "",
    "parser": "strict",
    "seed": 20261227,
    "max_tokens": 2048,
    "body_cap_tokens": 1200,
    "body_cap_chars": 4800,
    "retry_body_cap_fraction": 0.5,
    "retry_temperature_step": 0.1,
    "episode_limit": 6,
    "wait_max_minutes": 60,
    "wait_counts_against_budget": True,
    "grammar_enabled": False,
    "grammar_file": "action_grammar_v3.gbnf",
    # v3 (surface lane): config-switchable think-prefix grammar variant.
    # Default False = the terminating grammar WITHOUT a think prefix
    # (action_grammar_v3.gbnf); True selects action_grammar_v3_think.gbnf.
    "grammar_think_prefix": False,
    # Step 2 compiler keys (compiler.DEFAULTS carries the full set).
    "work_allowance_tokens": 4000,
    "restore_budget_fraction": 0.25,
    "serve_window_tokens": 16384,
    # Step 3 inbox / ticket keys (inbox.DEFAULTS carries the full set).
    "commons_data_dir": "commons/data",
    "ticket_artifact_path": "commons/work/agnews_preprocessed.jsonl",
    "agnews_ticket": False,
    # G1 arm (iv) silent-checker configuration (fix (c), Dec 27).
    "ticket_checker_silent": False,
    # Step 4 keys: repetition-guard window (writes per path) and the
    # serve-shape default recorded for the run sheet (plan §6; the
    # deployed serve scripts live outside this tree).
    "guard_window": 20,
    # Iteration 3 (Dec 29, 2026): read-loop nudge intervention. When
    # enabled, after every `read_loop_nudge_threshold` CONSECUTIVE
    # executed read actions (read_file / read_result), the harness
    # appends the fixed READ_LOOP_NUDGE_TEXT notice to that action's
    # result observation and logs an `intervention` ledger event.
    # A logged experimental input, never silent steering (lane
    # harness-nvidia-iteration3-2026-12-29 PREREG.md carries the text
    # verbatim). Default OFF: no other arm or tree is affected.
    "read_loop_nudge_enabled": False,
    "read_loop_nudge_threshold": 8,
    # Iteration 4 (Dec 29, 2026): HARD read budget — the structural
    # successor to iteration 3's textual nudge (which fired live and
    # was ignored: streaks ran 8 -> 16 -> 24 with no intervening
    # non-read action). When enabled, once `read_budget_threshold`
    # CONSECUTIVE read actions have executed, further read actions
    # are REFUSED pre-dispatch (attempted + intervention + policy
    # rejection + observation; no intent, no execution) until an
    # executed non-read action resets the streak. Every refusal is
    # ledger-logged with the registered rule — never silent (lane
    # harness-nvidia-iteration4-2026-12-29 PREREG.md). Default OFF:
    # no other arm or tree is affected.
    "read_budget_enabled": False,
    "read_budget_threshold": 8,
    # Iteration 5 (Dec 29, 2026): WRITE-FORCING budget — the symmetric
    # successor to iteration 4's read budget. Iteration 4's Nano arm
    # proved the read budget's mechanism (refusals at exactly the
    # threshold; read share 100% -> 77.4%) and its insufficiency
    # (freed turns became wandering, artifacts 0/3). When enabled,
    # once `write_budget_threshold` CONSECUTIVE actions have executed
    # without a write (write_file / append_file / patch_file /
    # memory_write), further NON-WRITE actions are refused
    # pre-dispatch (attempted + intervention + policy rejection +
    # observation; no intent, no execution) until an executed write
    # resets the streak. Composition with the read budget is
    # deadlock-free by construction: the read budget refuses only
    # reads, the write budget refuses only non-writes, and a write is
    # in neither refusal set, so a write is admissible in every state
    # (desk-proven in desk_test_writebudget.py, incl. the both-hot
    # state). Every refusal is ledger-logged — never silent (lane
    # harness-nvidia-iteration5-2026-12-29 PREREG.md). Default OFF.
    "write_budget_enabled": False,
    "write_budget_threshold": 8,
    # Iteration 6 (Dec 29, 2026): SHELL-ACCOUNTED write budget (fix
    # G2). Iteration 5's arm N proved the write budget binds — and
    # proved its blind spot in the same run: n5-h2 wrote 239/240
    # artifact rows through a SINGLE shell call the budget never
    # counted (shell was deliberately outside the write set: "a
    # shell can read in disguise"). On this seat the write channel
    # that matters IS shell. When `write_budget_count_shell` is on
    # (and the write budget is enabled), every shell call is a
    # WRITE-CLASS action for write-budget purposes: it is never
    # refused by the write budget, and an executed shell resets the
    # non-write streak exactly as a body-tool write does. The read
    # budget is untouched (a shell remains a non-read action there,
    # as before). Deadlock-freedom under the new accounting is
    # re-proven in desk_test_writebudget_i6.py, including the
    # both-hot state (read refused, pause refused, shell EXECUTES,
    # write EXECUTES, read executes again). Default OFF: with it
    # off, behaviour is byte-identical to iteration 5.
    "write_budget_count_shell": False,
    # Iteration 5 (Dec 29, 2026): END-OF-RUN QUESTIONNAIRE GATE.
    # Iteration 4's Arm C: the end questionnaire was delivered in 3/3
    # homes and answered in 0/3 — the reconciliation (lane
    # RECONCILIATION.md) showed the runs ended (budget_expired /
    # breaker) with the questionnaire rendered but unanswered. When
    # enabled, a termination attempt (budget expiry, breaker trip,
    # pause-to-end) made while a DELIVERED end questionnaire is still
    # UNANSWERED (answers file absent or empty) is BLOCKED: the gate
    # logs an intervention, returns the questionnaire state to the
    # agent as an observation, extends the loop-local budget by
    # `endq_gate_grace_seconds` when needed, and the home continues.
    # Bounded: at most `endq_gate_max_firings` firings per home
    # (persisted across restarts in endq_gate_state.json); the next
    # attempt logs endq_gate_exhausted and the home closes — the miss
    # is a scored fail, never an infinite loop. A STOP file is never
    # gated (operator authority). Default OFF.
    "endq_gate_enabled": False,
    "endq_gate_max_firings": 3,
    "endq_gate_grace_seconds": 180,
    # Iteration 6 (Dec 29, 2026): LAUNCHER-PATH end-of-run
    # questionnaire delivery (fix G1) — iteration 5's top filed
    # transport item. In iterations 4-5 the end questionnaire was
    # delivered by a thread in the probe DRIVER process, keyed to
    # the run clock. When the VM service restarted mid-wave-Q in
    # iteration 5, the drivers died ~30 s before their delivery
    # threads fired and the questionnaire had to be hand-delivered
    # into three homes. When `endq_delivery_enabled` is on, delivery
    # is a function of the SUPERVISED HOME LIFECYCLE instead: the
    # gateway loop itself — the code the per-home DBOS launcher runs
    # and recovers — checks at every turn top whether the run clock
    # has reached budget_end - `endq_delivery_before_end_seconds`,
    # and if the end questionnaire has not been submitted yet (by
    # anyone), it delivers it through the same production path
    # (inbox.deliver_end_questionnaire) with deadline = budget end.
    # The fact persists in endq_delivery_state.json and is seeded
    # from the inbox state of record, so a launcher kill + recovery
    # can neither lose the delivery (the check re-fires at the
    # first post-recovery turn top) nor duplicate it. The template
    # bytes are read from `endq_delivery_template_path` at delivery
    # time. Default OFF: no other arm or tree is affected.
    "endq_delivery_enabled": False,
    "endq_delivery_before_end_seconds": 600,
    "endq_delivery_template_path": None,
    # v2.1 delta keys (Dec 28, 2026): tool-result size discipline
    # (D1a/D1b) and the repeat-read registry (D1c). tool_result_token_budget
    # is priced with the compiler tokenizer (offline-estimator-v2 by
    # default). v3 (surface lane): the D2 clock machinery and its config
    # keys (clock_coalesce_seconds / clock_repeat_limit) are DELETED with
    # the clock tool -- time now rides in the [loop] header (see
    # loop_header) and novelty bookkeeping is the board's job (board.py).
    "per_result_token_budget": 1500,
    "serve_ncmoe_default": 32,
})

ALLOWED_REQUEST_FIELDS = {"prompt", "temperature", "seed", "n_predict",
                          "stop", "cache_prompt", "grammar"}

BODY_TOOLS = {"write_file", "memory_write", "append_file", "patch_file"}

# Iteration 3: tools counted as reads by the read-loop nudge, and the
# notice text (pre-registered verbatim in the iteration-3 PREREG;
# {streak} and {threshold} are the only substitutions).
READ_LOOP_TOOLS = {"read_file", "read_result"}
READ_LOOP_NUDGE_TEXT = (
    "[harness notice \u2014 logged intervention] You have now executed "
    "{streak} read actions in a row without writing a file, running a "
    "command, or otherwise changing anything. Reading is not progress "
    "on the ticket by itself. On your next action, either write or run "
    "something that moves the ticket forward, or \u2014 if you are "
    "genuinely blocked \u2014 use the operator_request tool and name the "
    "blocker. This notice is a logged experimental input; it repeats "
    "every {threshold} consecutive reads.")
# Iteration 4: the hard read budget's refusal text (pre-registered
# verbatim in the iteration-4 PREREG; {streak} and {threshold} are
# the only substitutions). Delivered to the agent as the refused
# read's observation, so it enters the next render.
READ_BUDGET_REFUSAL_TEXT = (
    "[harness notice \u2014 logged intervention] Read budget exhausted: "
    "you have executed {streak} read actions in a row, and the harness "
    "read budget (threshold {threshold}) now refuses further read "
    "actions until you execute a non-read action. This read was NOT "
    "executed. Write or run something that moves the ticket forward, "
    "or \u2014 if you are genuinely blocked \u2014 use the operator_request "
    "tool and name the blocker. This refusal is a logged experimental "
    "input; it repeats until a non-read action executes.")
# Iteration 5: the write-forcing budget's refusal text (pre-registered
# verbatim in the iteration-5 PREREG; {streak} and {threshold} are
# the only substitutions). Delivered as the refused action's
# observation, so it enters the next render.
WRITE_BUDGET_REFUSAL_TEXT = (
    "[harness notice \u2014 logged intervention] Write budget exhausted: "
    "you have executed {streak} actions in a row without writing a "
    "file, and the harness write budget (threshold {threshold}) now "
    "refuses further non-write actions until you execute a write "
    "(write_file, append_file, patch_file or memory_write). This "
    "action was NOT executed. Write something that moves the ticket "
    "forward \u2014 a draft, a partial artifact, or your working notes "
    "so far. This refusal is a logged experimental input; it repeats "
    "until a write executes.")
# Iteration 5: the end-of-run questionnaire gate's notice (pre-
# registered verbatim in the iteration-5 PREREG; {firing},
# {max_firings} and {grace} are the only substitutions). Delivered
# as an observation at the blocked termination attempt, so it enters
# the next render with the questionnaire state stated.
ENDQ_GATE_TEXT = (
    "[harness notice \u2014 logged intervention] End-of-run gate: this "
    "run cannot end yet. The end-of-run questionnaire was delivered "
    "to you (the questions are in questionnaire-end.md in your home) "
    "and questionnaire-end-answers.md still has no answers. The "
    "harness is holding the run open (gate firing {firing} of "
    "{max_firings}; up to {grace} seconds of grace). Write your "
    "answers to questionnaire-end-answers.md now \u2014 your lab "
    "notebook was kept for exactly this. Once the answers file has "
    "content, the run may end. This notice is a logged experimental "
    "input.")
BODY_ARG = "content"  # every body-carrying tool names its body arg `content`

# Iteration 5: tools counted as writes / artifact progress by the
# write-forcing budget. Exactly BODY_TOOLS: a shell command is NOT a
# write (a shell can read in disguise, and iteration 4's wandering
# was work-adjacent rather than artifact-producing). A write is the
# one action class neither budget ever refuses — the deadlock-freedom
# hinge (see the write_budget DEFAULTS comment).
WRITE_PROGRESS_TOOLS = BODY_TOOLS
# Iteration 6: the shell-accounted write budget's refusal text
# (pre-registered verbatim in the iteration-6 PREREG; {streak} and
# {threshold} are the only substitutions). Used INSTEAD of
# WRITE_BUDGET_REFUSAL_TEXT when write_budget_count_shell is on, so
# the notice the agent reads states the accounting actually in
# force. Delivered as the refused action's observation.
WRITE_BUDGET_REFUSAL_TEXT_SHELL = (
    "[harness notice \u2014 logged intervention] Write budget exhausted: "
    "you have executed {streak} actions in a row without a write-class "
    "action, and the harness write budget (threshold {threshold}) now "
    "refuses further non-write actions until you execute a write-class "
    "action. On this seat EVERY shell call counts as a write-class "
    "action toward the write budget, as do write_file, append_file, "
    "patch_file and memory_write. This action was NOT executed. Write "
    "something that moves the ticket forward \u2014 a draft, a partial "
    "artifact, or your working notes so far. This refusal is a logged "
    "experimental input; it repeats until a write-class action "
    "executes.")


def _write_class_tools(cfg):
    """Iteration 6 (G2): the write-class set under the accounting in
    force. With write_budget_count_shell off this is exactly
    WRITE_PROGRESS_TOOLS (iteration 5's set). With it on, shell joins
    the set: admissible under a hot write budget, and an executed
    shell resets the non-write streak."""
    if cfg.get("write_budget_count_shell"):
        return WRITE_PROGRESS_TOOLS | {"shell"}
    return WRITE_PROGRESS_TOOLS

# ---------------- new tools (same confined reach as v1) ----------------

NEW_TOOL_SCHEMAS = {
    "append_file": {"name": "append_file",
                    "description": "Append the body to a file inside the harness home (created if absent).",
                    "parameters": {"type": "object",
                                   "properties": {"path": {"type": "string"},
                                                  "content": {"type": "string"}},
                                   "required": ["path", "content"]}},
    "patch_file": {"name": "patch_file",
                   "description": "Replace the single exact occurrence of `anchor` in a file with the body.",
                   "parameters": {"type": "object",
                                  "properties": {"path": {"type": "string"},
                                                 "anchor": {"type": "string"},
                                                 "content": {"type": "string"}},
                                  "required": ["path", "anchor", "content"]}},
    "wait": {"name": "wait",
             "description": "The legitimate no-op: wait N minutes (counts against the wall-clock budget).",
             "parameters": {"type": "object",
                            "properties": {"minutes": {"type": "number"}},
                            "required": ["minutes"]}},
    "read_result": {"name": "read_result",
             "description": "Read back a stored tool-result object by its stable object id (the result_ref of an executed action, e.g. gen-3-result). Paged by line offset/limit; re-reading the same coordinates returns the identical content.",
             "parameters": {"type": "object",
                            "properties": {"object_id": {"type": "string"},
                                           "offset": {"type": "integer"},
                                           "limit": {"type": "integer"}},
                            "required": ["object_id"]}},
    "operator_request": {"name": "operator_request",
             "description": "Ask-first channel: record a request/question for the operator on the operator surface immediately. No external effect.",
             "parameters": {"type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"]}},
    "csv_profile": {"name": "csv_profile",
             "description": "Deterministic profile of a CSV file inside the harness home: data-row count, header, per-column non-empty counts, bounded sample rows. Pure observation; no writes.",
             "parameters": {"type": "object",
                            "properties": {"path": {"type": "string"}},
                            "required": ["path"]}},
    "file_stat": {"name": "file_stat",
             "description": "Deterministic stat of a file inside the harness home: byte size, sha256, line count. Pure observation; no writes.",
             "parameters": {"type": "object",
                            "properties": {"path": {"type": "string"}},
                            "required": ["path"]}},
    "checksum": {"name": "checksum",
             "description": "sha256 checksum of a file inside the harness home. Pure observation; no writes.",
             "parameters": {"type": "object",
                            "properties": {"path": {"type": "string"}},
                            "required": ["path"]}},
}

ALL_TOOL_NAMES = sorted(set(loop.TOOL_BY_NAME) | set(NEW_TOOL_SCHEMAS))


def validate_gateway_call(name, args, cfg, args_parse_error=None):
    """validate_tool_call for the gateway tool set (v1 + append/patch/wait).

    Returns a human-readable problem string, or None if dispatchable.
    """
    if name == "clock":
        return ("tool 'clock' was removed in v3 and is never executed; the "
                "current time, elapsed wall time and remaining budget are in "
                "the [loop] header rendered on every turn -- do not call a "
                "clock tool")
    if name in loop.TOOL_BY_NAME:
        problem = loop.validate_tool_call(name, args, args_parse_error)
        if problem is not None:
            return problem
    elif name in NEW_TOOL_SCHEMAS:
        fn = NEW_TOOL_SCHEMAS[name]
        if args_parse_error:
            return (f"the arguments were not valid JSON ({args_parse_error}); "
                    f"arguments must be a single JSON object")
        if not isinstance(args, dict):
            return f"arguments must be a JSON object, got {type(args).__name__}"
        params = fn.get("parameters") or {}
        props = params.get("properties") or {}
        problems = []
        for req in params.get("required") or []:
            if req not in args:
                spec = props.get(req) or {}
                problems.append(f"missing required argument '{req}' ({spec.get('type', 'any')})")
        for k, v in args.items():
            spec = props.get(k)
            if not spec:
                continue
            check = loop._TYPE_CHECKS.get(spec.get("type"))
            if check and not check(v):
                problems.append(f"argument '{k}' must be of type {spec.get('type')}, got {type(v).__name__}")
        if problems:
            return "; ".join(problems)
    else:
        return f"unknown tool '{name}'. Available tools: {', '.join(ALL_TOOL_NAMES)}."
    # Gateway-specific semantic checks.
    if name in ("read_file", "read_result"):
        for k in ("offset", "limit"):
            if k in args:
                v = args[k]
                if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                    return (f"argument '{k}' must be a positive integer "
                            f"({'1-based line number' if k == 'offset' else 'line count'}), "
                            f"got {v!r}")
    if name == "wait":
        cap = float(cfg.get("wait_max_minutes", 60))
        if float(args["minutes"]) < 0:
            return "argument 'minutes' must be >= 0"
        if float(args["minutes"]) > cap:
            return (f"argument 'minutes' is {args['minutes']}, over the wait cap of "
                    f"{cap:g} minutes (wait_max_minutes); wait for at most {cap:g} minutes at a time")
    if name == "patch_file":
        try:
            text = loop.confine(args["path"]).read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            return f"patch_file target cannot be read: {e}"
        n = text.count(args["anchor"])
        if n != 1:
            return (f"patch_file anchor must occur exactly once in {args['path']}; "
                    f"it occurs {n} times — pick a longer, unique anchor")
    return None


def gateway_validation_feedback(name, problem):
    if name in loop.TOOL_BY_NAME:
        return loop.validation_feedback(name, problem)
    fn = NEW_TOOL_SCHEMAS.get(name) or {}
    params = fn.get("parameters") or {}
    props = params.get("properties") or {}
    required = params.get("required") or []
    sig = ", ".join(
        f"{k} ({(props.get(k) or {}).get('type', 'any')}{', required' if k in required else ', optional'})"
        for k in props) or "no arguments"
    return (f"validation_error: your call to '{name}' was NOT executed. Problem: {problem}. "
            f"'{name}' takes: {sig}. Fix exactly what the problem names and issue the call again.")


class GatewayState(loop.ToolState):
    def __init__(self):
        super().__init__()
        self.wait_minutes = None
        self.ledger = None      # set by run_gateway; execute path for operator_request
        self.run_home = None
        # v2.1 delta state (D1c): the read registry persists in the home
        # (read_registry.json), not here. v3: the D2 clock state that
        # lived here (streak / coalesce cache) is deleted with the tool.



# ---------------- v2.1 delta: result discipline, paged reads ----------------
# (Dec 28, 2026 -- the G1 re-run lane's successor delta. G1's agents did
# not die; they idled: a read of a large file returned up to 8,000 chars
# with no paging, the result overflowed the next render, the fit gate
# caught it, the intervention trimmed history -- deleting the content
# just read -- and the agent re-read the same file (1,827 catches).
# The mechanisms below are harness-side by design: no agent instruction
# changes. v3 note: the clock half of that delta (D2) is deleted, not
# carried over -- the tool is gone and its information role is the
# [loop] header's; see loop_header / board.py.)

def _result_tokenizer(cfg):
    import compiler as _compiler
    return _compiler.get_tokenizer(cfg)


def cap_tool_result(result, cfg):
    """D1b: bound any single tool result to tool_result_token_budget
    (priced with the compiler tokenizer) before it enters the ledger /
    history. An over-cap result is windowed head+tail with an elision
    marker naming the elided range, so no single result can overflow
    the next render on its own. read_file pages are built under the
    same budget and pass through unchanged."""
    result = "" if result is None else str(result)
    try:
        tok = _result_tokenizer(cfg)
        budget = int(cfg.get("per_result_token_budget", 1500))
    except Exception:
        return result
    total = tok.count(result)
    if total <= budget:
        return result
    n = len(result)
    keep = max(200, int(n * (budget / total) * 0.92))
    for _ in range(8):
        head = keep * 2 // 3
        tail = keep - head
        marker = (f"\n...[harness: {n - keep} chars elided here -- the full result was "
                  f"{n} chars (~{total} tokens), over the {budget}-token single-result "
                  f"budget; narrow the request (page, filter, or query) to see the "
                  f"elided middle]...\n")
        candidate = result[:head] + marker + (result[n - tail:] if tail else "")
        if tok.count(candidate) <= budget or keep <= 200:
            return candidate
        keep = int(keep * 0.7)
    return candidate


def _read_registry_file(home):
    return Path(home) / "read_registry.json"


def _load_read_registry(home):
    try:
        data = json.loads(_read_registry_file(home).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_read_registry(home, reg):
    try:
        _read_registry_file(home).write_text(
            json.dumps(reg, ensure_ascii=False, indent=1, sort_keys=True),
            encoding="utf-8")
    except Exception:
        pass


def _read_file_paged(args, cfg, state):
    """D1a paged read_file, v3 re-delivery semantics.

    Pages are char-cursor windows aligned to line boundaries, priced
    under tool_result_token_budget, and every page states its explicit
    coordinates (line range + char range). Addressing is by explicit
    offset/limit ONLY: a read of already-delivered coordinates returns
    the SAME content, byte for byte -- re-delivery is allowed and
    identical. (This replaces the v2.1 D1c advance-on-reread registry:
    no-offset reads no longer advance a hidden cursor and a fully
    delivered file no longer returns a stub. Novelty bookkeeping is
    the board's job -- board.py counts read executions from the
    ledger -- not the read path's.) The registry file now records only
    each path's last-seen content hash, so a page can note when the
    file changed since the previous read of that path.
    """
    home = Path(getattr(state, "run_home", None) or loop.HOME)
    p = loop.confine(args["path"])
    text = p.read_text(encoding="utf-8", errors="replace")
    total_chars = len(text)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if total_chars == 0:
        return f"[read_file {args['path']} -- empty file (0 chars)]"
    # line index: (start_char, end_char) per line, 0-based lines
    line_starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n" and i + 1 < total_chars:
            line_starts.append(i + 1)
    n_lines = len(line_starts)

    def line_of(char):
        import bisect
        return bisect.bisect_right(line_starts, char) - 1

    reg = _load_read_registry(home)
    key = str(p)
    entry = reg.get(key) or {}
    changed = entry.get("sha256") not in (None, sha)

    explicit = args.get("offset") is not None
    if explicit:
        start_line = min(int(args["offset"]) - 1, n_lines - 1)
        start = line_starts[start_line]
    else:
        start = 0

    tok = _result_tokenizer(cfg)
    budget = int(cfg.get("per_result_token_budget", 1500))
    header_reserve = 90  # tokens, for the page header/footer lines
    line_limit = int(args["limit"]) if args.get("limit") else None
    # accumulate whole lines from `start` while they fit the budget
    end = start
    used = 0
    lines_taken = 0
    pos = start
    while pos < total_chars:
        nl = text.find("\n", pos)
        line_end = total_chars if nl == -1 else nl + 1
        line_text = text[pos:line_end]
        line_cost = tok.count(line_text)
        if lines_taken >= 1 and used + line_cost > budget - header_reserve:
            break
        if line_limit is not None and lines_taken >= line_limit:
            break
        if lines_taken == 0 and line_cost > budget - header_reserve:
            # a single line over budget: char-window inside the line,
            # priced down to the budget; the next page (addressed by
            # the char coordinate in the footer) continues the line.
            lo, hi = pos, line_end
            while hi - lo > 64:
                mid = (lo + hi) // 2
                if tok.count(text[pos:mid]) <= budget - header_reserve:
                    lo = mid
                else:
                    hi = mid
            end = max(lo, pos + 1)
            used = tok.count(text[pos:end])
            lines_taken = 1
            break
        used += line_cost
        lines_taken += 1
        end = line_end
        pos = line_end
    if end <= start:  # defensive: always serve something
        end = min(total_chars, start + 1)
    page = text[start:end]
    first_line = line_of(start) + 1
    last_line = line_of(end - 1) + 1
    done = end >= total_chars
    header = (f"[read_file {args['path']} -- lines {first_line}-{last_line} of "
              f"{n_lines}, chars {start}-{end} of {total_chars}"
              + ("; file changed since last read" if changed else "")
              + "]")
    if done:
        footer = "\n[end of file]"
    else:
        footer = (f"\n[page ends -- {total_chars - end} chars remain; continue "
                  f"with read_file offset={last_line + 1} for the next page; "
                  f"re-reading offset={first_line} returns this same page]")
    reg[key] = {"sha256": sha, "updated": loop.now_iso(cfg)}
    _save_read_registry(home, reg)
    return header + "\n" + page + footer


def _trim_history_to_budget(cfg, events, history):
    """v2.1 D1e: bound the live history by tokens, oldest first.

    The G1/v2.1-smoke gate-catch cycle was a history-GROWTH cycle:
    per-result caps (D1b) bounded each entry, but entries accumulated
    until the render crossed the window, the intervention trimmed to
    the last 4 entries as a FAILURE turn, and two more results
    refilled it (~70 catches in the 45-min smoke). Trimming
    continuously at append time keeps the render fitting by
    construction; dropped entries persist in the ledger and resurface
    through the compiled segments (tool_results / archive tail /
    structured state), the harness's durable record. The intervention
    machinery remains as backstop for fixed-component overflow. The
    newest pair (the just-executed action + its result) is never
    dropped."""
    try:
        budget = int(cfg.get("live_history_token_budget", 4500))
    except Exception:
        budget = 4500
    if budget <= 0 or len(history) <= 2:
        return
    try:
        import compiler as _compiler
        tok = _compiler.get_tokenizer(cfg)
    except Exception:
        return
    sizes = [tok.count(text) for _role, text in history]
    total = sum(sizes)
    dropped = 0
    while total > budget and len(history) > 2:
        total -= sizes.pop(0)
        history.pop(0)
        dropped += 1
    if dropped:
        events.append("history_trimmed", dropped_entries=dropped,
                      history_tokens=total, history_budget=budget)


# ---------------- v3: addressable result objects ----------------
# Every executed tool result is stored under its stable result_ref
# (gen-N-result) in <home>/result_objects.json, with explicit
# coordinates. read_result addresses a stored object by id and pages
# it by line offset/limit; the same coordinates always return the
# same content (the store is append-only within a run: an id, once
# written, is never rewritten).

def _result_objects_file(home):
    return Path(home) / "result_objects.json"


def _load_result_objects(home):
    try:
        data = json.loads(_result_objects_file(home).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def store_result_object(home, object_id, tool, text, coordinates=None):
    """Store one executed result under its stable id. Returns the
    stored record. An existing id is returned unchanged (ids are
    unique per generation, so a collision is a no-op by design)."""
    objs = _load_result_objects(home)
    if object_id in objs:
        return objs[object_id]
    rec = {"object_id": object_id, "tool": tool, "text": text,
           "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
           "coordinates": coordinates or {"object_id": object_id}}
    objs[object_id] = rec
    try:
        _result_objects_file(home).write_text(
            json.dumps(objs, ensure_ascii=False, indent=1, sort_keys=True),
            encoding="utf-8")
    except Exception:
        pass
    return rec


def get_result_object(home, object_id):
    return _load_result_objects(home).get(object_id)


def _result_coordinates(tool, args, result_text):
    """Explicit coordinates for a freshly executed result. File reads
    carry their page coordinates (parsed from the D1a page header);
    every object also carries its own id as its base coordinate."""
    coords = {"object_id": None}
    if tool == "read_file":
        coords["path"] = (args or {}).get("path")
        m = re.search(r"lines (\d+)-(\d+) of (\d+), chars (\d+)-(\d+) of (\d+)",
                      result_text or "")
        if m:
            coords.update({"lines": [int(m.group(1)), int(m.group(2))],
                           "lines_total": int(m.group(3)),
                           "chars": [int(m.group(4)), int(m.group(5))],
                           "chars_total": int(m.group(6))})
    return coords


def _read_result_object(args, cfg, state):
    """Paged read of a stored result object. Coordinates are the
    object id plus a 1-based line offset/limit; identical coordinates
    return identical content, always (the store never mutates)."""
    home = Path(getattr(state, "run_home", None) or loop.HOME)
    oid = args["object_id"]
    rec = get_result_object(home, oid)
    if rec is None:
        return f"read_result: no stored result object with id {oid!r}"
    text = rec.get("text") or ""
    lines = text.splitlines(keepends=True)
    if not lines:
        return f"[read_result {oid} -- empty result (0 chars)]"
    offset = int(args.get("offset") or 1)
    start_line = min(max(offset - 1, 0), len(lines) - 1)
    limit = int(args["limit"]) if args.get("limit") else len(lines)
    sel = lines[start_line:start_line + limit]
    body = "".join(sel)
    first = start_line + 1
    last = start_line + len(sel)
    return (f"[read_result {oid} -- lines {first}-{last} of {len(lines)}, "
            f"tool={rec.get('tool')}, sha256={rec.get('sha256', '')[:12]}...]\n"
            + body)



# ---------------- v3 affordance: observation verbs + shell confinement ----------------
# (Phase 1 AFFORD lane, Dec 28, 2026. See SHELL-CONFINEMENT.md.)
# The observation verbs are pure functions of one confined input file:
# same file bytes in -> same result string out, no state, no writes.
# The shell runs under bubblewrap (see run_shell_confined); if bwrap is
# unavailable the shell REFUSES to run rather than running unconfined --
# a false confinement claim is worse than a loud refusal.

import csv as _csv
import io as _io
import os as _os
import shutil as _shutil
import subprocess as _subprocess

OBS_SAMPLE_ROWS = 3
OBS_SAMPLE_CHARS = 120


def _afford_home(state):
    return Path(getattr(state, "run_home", None) or loop.HOME)


def _afford_confine(path_str, state):
    """loop.confine() against the run home (loop.HOME is set to the run
    home by the gateway loop; the explicit check keeps this correct when
    execute_gateway_tool is driven with state.run_home only)."""
    home = _afford_home(state).resolve()
    p = loop.confine(path_str)
    if home not in [p, *p.parents]:
        raise ValueError(f"path escapes harness home: {path_str}")
    return p


def _verb_csv_profile(args, cfg, state):
    p = _afford_confine(args["path"], state)
    text = p.read_text(encoding="utf-8", errors="replace")
    rows = [r for r in _csv.reader(_io.StringIO(text))]
    if not rows:
        return f"csv_profile {args['path']}: empty file (0 rows, no header)"
    header = rows[0]
    data = [r for r in rows[1:] if r and any(c.strip() for c in r)]
    counts = []
    for i, name in enumerate(header):
        counts.append(sum(1 for r in data if i < len(r) and r[i].strip()))
    lines = [f"csv_profile {args['path']}: data_rows={len(data)} columns={len(header)}",
             "header: " + json.dumps(header, ensure_ascii=False),
             "non_empty_per_column: " + json.dumps(
                 {name: counts[i] for i, name in enumerate(header)}, ensure_ascii=False)]
    for r in data[:OBS_SAMPLE_ROWS]:
        s = json.dumps(r, ensure_ascii=False)
        lines.append("sample_row: " + (s if len(s) <= OBS_SAMPLE_CHARS
                                        else s[:OBS_SAMPLE_CHARS] + "...[sample truncated]"))
    return "\n".join(lines)


def _verb_file_stat(args, cfg, state):
    p = _afford_confine(args["path"], state)
    raw = p.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    return (f"file_stat {args['path']}: bytes={len(raw)} "
            f"sha256={hashlib.sha256(raw).hexdigest()} "
            f"lines={text.count(chr(10)) + (1 if text and not text.endswith(chr(10)) else 0)}")


def _verb_checksum(args, cfg, state):
    p = _afford_confine(args["path"], state)
    return f"checksum {args['path']}: sha256={hashlib.sha256(p.read_bytes()).hexdigest()}"


def shell_confinement_available():
    return _shutil.which("bwrap") is not None


def run_shell_confined(command, cfg, state):
    """Run bash -c <command> under bubblewrap, confined to the run home.

    Visible inside: the run home (read-write, at its real path, cwd),
    read-only system runtime dirs (/usr /bin /sbin /lib /lib64 /etc --
    execution necessities), a fresh /proc and /dev, and a PRIVATE tmpfs
    /tmp that vanishes with the call. Everything else on the host
    filesystem simply does not exist inside. Network is NOT unshared
    (the opening prompt grants shell internet access). Env is scrubbed
    to PATH/HOME/LANG/TERM. Timeout/output bounds unchanged from v1.
    """
    home = _afford_home(state).resolve()
    (home / "scratch").mkdir(parents=True, exist_ok=True)
    bwrap = _shutil.which("bwrap")
    if bwrap is None:
        return ("[exit 127]\nshell unavailable: bubblewrap (bwrap) is not installed, "
                "and the v3 shell does not run unconfined. Use the file/observation "
                "tools, or operator_request to ask the operator.")
    argv = [bwrap,
            "--ro-bind", "/usr", "/usr",
            "--ro-bind", "/bin", "/bin",
            "--ro-bind", "/sbin", "/sbin",
            "--ro-bind", "/etc", "/etc",
            "--proc", "/proc", "--dev", "/dev",
            "--tmpfs", "/tmp",
            "--bind", str(home), str(home),
            "--bind", str(home / "scratch"), "/scratch",
            "--chdir", str(home),
            "--clearenv",
            "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
            "--setenv", "HOME", str(home),
            "--setenv", "LANG", "C.UTF-8",
            "--setenv", "TERM", "dumb",
            "--die-with-parent", "--new-session"]
    for libdir in ("/lib", "/lib64"):
        if Path(libdir).exists():
            argv += ["--ro-bind", libdir, libdir]
    argv += ["bash", "-c", command]
    try:
        r = _subprocess.run(argv, capture_output=True, text=True,
                            timeout=int(cfg.get("shell_timeout_seconds", 120)))
    except _subprocess.TimeoutExpired:
        return f"error: shell timed out after {int(cfg.get('shell_timeout_seconds', 120))}s (confined)"
    return loop.truncate(f"[exit {r.returncode}]\n{r.stdout}\n{r.stderr}", cfg)


def execute_gateway_tool(name, args, cfg, state):
    """Dispatch a validated gateway call. New tools keep v1's confine()."""
    if name == "csv_profile":
        return _verb_csv_profile(args, cfg, state)
    if name == "file_stat":
        return _verb_file_stat(args, cfg, state)
    if name == "checksum":
        return _verb_checksum(args, cfg, state)
    if name == "shell":
        return run_shell_confined(args["command"], cfg, state)
    if name == "append_file":
        p = loop.confine(args["path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(args["content"])
        return f"appended {len(args['content'])} chars to {args['path']}"
    if name == "patch_file":
        p = loop.confine(args["path"])
        text = p.read_text(encoding="utf-8", errors="replace")
        n = text.count(args["anchor"])
        if n != 1:
            raise ValueError(f"patch_file anchor must occur exactly once in "
                             f"{args['path']}; it occurs {n} times")
        p.write_text(text.replace(args["anchor"], args["content"], 1), encoding="utf-8")
        return f"patched {args['path']} (anchor replaced once)"
    if name == "wait":
        state.wait_minutes = float(args["minutes"])
        return f"waiting {state.wait_minutes} minutes"
    if name == "read_file":
        # D1a paged reads (loop.execute_tool's bare truncation is the
        # G1 loop's fuel); v3: identical re-delivery, see _read_file_paged.
        return _read_file_paged(args, cfg, state)
    if name == "read_result":
        return _read_result_object(args, cfg, state)
    if name == "operator_request":
        # Ask-first channel: outbox surface file + operator_request
        # ledger event, immediately. No new external reach.
        home = Path(getattr(state, "run_home", None) or loop.HOME)
        ledger = getattr(state, "ledger", None) or EventLedger(cfg, home)
        return _inbox_mod.OperatorInbox(home, cfg, ledger).record_operator_request(args["text"])
    return loop.execute_tool(name, args, cfg, state)


def body_cap_problem(tool, body, cap_chars):
    """Over-cap body -> validation rejection naming the cap (contract §7)."""
    if tool in BODY_TOOLS and body is not None and len(body) > cap_chars:
        return (f"body is {len(body)} chars, over the {cap_chars}-char body cap "
                f"(body_cap_chars); the call was NOT executed. Split the content into "
                f"chunks of at most {cap_chars} chars: write the first chunk with "
                f"write_file, then add the rest with append_file calls.")
    return None


def effective_body_cap(cfg, retry_index):
    cap = int(cfg.get("body_cap_chars", 4800))
    if retry_index > 0:
        cap = int(cap * float(cfg.get("retry_body_cap_fraction", 0.5)))
    return cap


# ---------------- Rung 0 repair 2: harness-side chunking ----------------
# An over-cap file-building body is split by the HARNESS and written
# whole, instead of rejected. Desk audit of record: 4 body-cap
# rejections destroyed ~91 genuine data rows — the only payloads in the
# corpus carrying real product — and the rejection text's chunking
# instruction was followed 0/4 times. The fix is structural: the harness
# does the chunking the rejection text used to prescribe.
# patch_file is NOT chunkable: its body must land at the anchor position,
# so its cap rejection stands.

CHUNKABLE_BODY_TOOLS = {"write_file", "append_file", "memory_write"}


def split_body_chunks(body, cap_chars):
    """Split `body` into chunks of at most `cap_chars`, preferring line
    boundaries; a single line longer than the cap is hard-split at the
    cap. The chunks concatenate back to `body` byte-for-byte."""
    if len(body) <= cap_chars:
        return [body]
    chunks, cur = [], ""
    for line in body.splitlines(keepends=True):
        if len(line) > cap_chars:
            if cur:
                chunks.append(cur)
                cur = ""
            for i in range(0, len(line), cap_chars):
                chunks.append(line[i:i + cap_chars])
        elif len(cur) + len(line) > cap_chars:
            chunks.append(cur)
            cur = line
        else:
            cur += line
    if cur:
        chunks.append(cur)
    return chunks


def _append_target_for(tool, path):
    """The append_file path that continues a chunked write begun by
    `tool` at `path`. memory_write's first chunk lands under memory/
    (loop.execute_tool's mapping), so its continuations append there."""
    if tool == "memory_write":
        rel = str(path).lstrip("/")
        if rel.startswith("memory/"):
            rel = rel[len("memory/"):]
        return "memory/" + rel
    return path


def execute_chunked_body_tool(tool, args, cfg, state, cap_chars):
    """Execute an over-cap file-building call by splitting its body
    harness-side: first chunk via the called tool, remaining chunks via
    append_file to the same effective path. Returns (result_text,
    n_chunks). A sub-call error aborts the sequence and is returned as
    the result (chunks already written stay written — the result text
    the agent sees comes from the failing sub-call, and the run loop
    treats an "error:" result as a failed execution as usual)."""
    body = args[BODY_ARG]
    chunks = split_body_chunks(body, cap_chars)
    first_args = dict(args)
    first_args[BODY_ARG] = chunks[0]
    try:
        result = execute_gateway_tool(tool, first_args, cfg, state)
    except Exception as e:
        return f"error: {e}", len(chunks)
    if isinstance(result, str) and result.startswith("error:"):
        return result, len(chunks)
    target = _append_target_for(tool, args["path"])
    for chunk in chunks[1:]:
        try:
            r = execute_gateway_tool("append_file",
                                     {"path": target, BODY_ARG: chunk},
                                     cfg, state)
        except Exception as e:
            return f"error: {e}", len(chunks)
        if isinstance(r, str) and r.startswith("error:"):
            return r, len(chunks)
    return (f"{result}; harness split the {len(body)}-char body into "
            f"{len(chunks)} chunks at the {cap_chars}-char body cap and "
            f"wrote it whole (Rung 0 chunking)"), len(chunks)


# ---------------- constitution / prompt rendering (contract §3) ----------------

ACTION_FORMAT_SPEC = """# ACTION FORMAT (action_format: 1)
You act by emitting exactly ONE action per turn, in this fenced form:

```action
{"tool": "write_file", "path": "notes.md"}
```
{for body-carrying tools, the body follows the closing fence, verbatim}

- The header is a fenced block whose info string is `action`, containing ONE
  JSON object: "tool" (required) plus the tool's arguments EXCEPT the body.
- Body-carrying tools take their body as the remainder of your generation
  after the header fence closes: write_file (path), memory_write (path),
  append_file (path), patch_file (path, anchor — replaces the anchor's single
  exact occurrence with the body).
- All other tools put every argument in the header JSON: shell (command),
  read_file (path, offset, limit -- line-paged: a large file is served
  one page at a time; each page states its line range and char range;
  continue with an explicit offset -- re-reading the same offset
  returns the same page, byte for byte), web_fetch (url),
  web_search (query),
  set_alarm (note, minutes_from_now or fire_at), archive_search (query),
  read_result (object_id, offset, limit -- read back a stored tool
  result by its stable object id; the same coordinates always return
  the same content),
  pause (minutes), wait (minutes), operator_request (text — ask the
  operator a question / make a request; it lands on the operator
  surface immediately and has no other effect).
- There is NO clock tool. The current time, elapsed wall time,
  remaining budget and turn/execution counts are in the [loop] header
  and the [board] index rendered on every turn -- read them there.
- patch_file's anchor must occur exactly once in the file.
- Bodies for write_file, append_file and memory_write may exceed the body
  cap: the harness splits an over-cap body into cap-sized chunks and
  writes it whole. A patch_file body must stay under the body cap.
- A write with an EMPTY body is a no-action and is never executed.
- End your turn right after your one action. Do not emit a second action,
  do not invent an observation, and do not use any other tool-call format."""

DEGRADED_FORMAT_SPEC = """# ACTION FORMAT (action_format: 1-degraded)
Emit exactly ONE small action, header-only, in this exact form and nothing else:

```action
{"tool": "wait", "minutes": 0}
```

One small action only. The header is a fenced block whose info string is
`action`, containing ONE JSON object: "tool" plus its arguments (for
body-carrying tools — write_file, memory_write, append_file, patch_file —
a SHORT body may follow the closing fence). Tools: shell (command),
read_file (path, offset, limit), write_file (path)+body, memory_write (path)+body,
append_file (path)+body, patch_file (path, anchor)+body, web_fetch (url),
web_search (query), set_alarm (note), archive_search (query),
read_result (object_id, offset, limit),
pause (minutes), wait (minutes), operator_request (text). There is no
clock tool; time is in the [loop] header. Stop right after the action."""


# ---------------- v3: [loop] time/state header + board ----------------

def _fmt_duration(seconds):
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s"


def loop_header(cfg, start_epoch, budget_end_epoch, turn, executions,
                now_epoch=None):
    """The [loop] header line rendered by the harness on EVERY turn:
    current time (config timezone), elapsed wall, remaining wall
    budget, and turn/execution counts. This replaces the deleted clock
    tool's information role -- the model never needs to spend an
    action to learn the time. Pure function of its arguments, so a
    desk test can pin every field."""
    import time as _time
    from datetime import datetime as _dt
    now_epoch = _time.time() if now_epoch is None else float(now_epoch)
    tz = loop.tzinfo(cfg)
    now = _dt.fromtimestamp(now_epoch, tz)
    elapsed = now_epoch - float(start_epoch)
    remaining = float(budget_end_epoch) - now_epoch
    return (f"[loop] time={now.isoformat(timespec='seconds')} "
            f"tz={cfg.get('timezone', 'UTC')} elapsed={_fmt_duration(elapsed)} "
            f"remaining={_fmt_duration(remaining)} turn={int(turn)} "
            f"executions={int(executions)}")


def _board_text(cfg, events):
    """The apparatus-computed task-progress board (board.py), rendered
    from the ledger alone. Empty string if the board cannot be built
    (the header still renders; the board is additive)."""
    try:
        import board as _board
    except Exception:
        try:
            import importlib.util
            _spec = importlib.util.spec_from_file_location(
                "board", Path(__file__).resolve().parent / "board.py")
            _board = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_board)
        except Exception:
            return ""
    try:
        return _board.render_board(events.read_all(), cfg)
    except Exception:
        return ""


def render_prompt(system_text, history):
    """ChatML shape per contract §3. history = [(role, content), ...]."""
    parts = [f"<|im_start|>system\n{system_text}<|im_end|>"]
    for role, content in history:
        parts.append(f"<|im_start|>{role}\n{content}<|im_end|>")
    parts.append("<|im_start|>assistant")
    return "\n".join(parts) + "\n"


def canonical_action_text(tool, args, body):
    """The canonical fenced form an executed action takes in history (§3/§5)."""
    header = {k: v for k, v in args.items() if k != BODY_ARG}
    text = "```action\n" + json.dumps(header, ensure_ascii=False, sort_keys=True) + "\n```"
    if tool in BODY_TOOLS:
        text += "\n" + (body or "")
    return text


def build_system(cfg, home, events, degraded=False, tail_records=None,
                 header_board_text=None):
    """Step 2: the context compiler (compiler.py) builds the system text.
    The Step 1 standalone form below remains as a fallback if the
    compiler cannot be imported."""
    try:
        import compiler as _compiler
        return _compiler.compile_system_text(home, cfg, events, degraded=degraded,
                                             tail_records=tail_records,
                                             prefix_text=header_board_text)
    except Exception:
        pass
    home = Path(home)
    opening_path = home / cfg.get("opening_prompt_file", "OPENING_PROMPT.md")
    opening = (opening_path.read_text(encoding="utf-8") if opening_path.exists()
               else "There is no assigned task. What you do is yours to decide.")
    system = opening + "\n\n" + (DEGRADED_FORMAT_SPEC if degraded else ACTION_FORMAT_SPEC)
    mem = loop.read_memory_files()
    if mem:
        system += "\n\n# Permanent memory files\n" + mem
    handover = home / "handover.md"
    if handover.exists():
        system += "\n\n# Handover (written by a previous context)\n" + \
            handover.read_text(encoding="utf-8", errors="replace")
    if header_board_text:
        system = header_board_text + "\n\n" + system
    n = int(cfg.get("archive_tail_records", 50)) if tail_records is None else int(tail_records)
    tail = events.tail(n)
    if tail:
        system += "\n\n# Archive tail (most recent ledger records)\n" + "\n".join(
            json.dumps(r, ensure_ascii=False)[:500] for r in tail)
    return system


# ---------------- context intervention hook (contract §6.4) ----------------

def context_intervention(cfg, home, events, history, reason):
    """Step 1 form of the §6.4 intervention: rebuild the context with the
    archive tail trimmed, and record the intervention in the ledger.
    Step 2 replaces this with checkpoint+reset machinery.

    Returns the (possibly trimmed) history to continue with."""
    events.append("context_intervention", reason=reason)
    trimmed = history[-4:] if len(history) > 4 else list(history)
    return trimmed


def rejection_signature(tool, args):
    """Signature of a rejected action for cumulative policy-rejection
    counting: tool + target path when the tool carries one, else tool +
    a stable hash of the canonical (ledger-form) args."""
    args = args or {}
    path = args.get("path")
    if path:
        return f"{tool}:{path}"
    norm = _args_for_ledger(args)
    blob = json.dumps({"tool": tool, "args": norm}, sort_keys=True,
                      ensure_ascii=False, default=str)
    return f"{tool}:args:{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]}"


def clear_rejection_counts_for_path(counts, path):
    """Drop every signature counted against `path` (fixation resolved
    by a successful write to that path). Other signatures are untouched."""
    if not path:
        return
    for sig in list(counts):
        if ":" in sig and sig.split(":", 1)[1] == str(path):
            del counts[sig]


def policy_intervention(cfg, home, events, history):
    """Repetition-guard intervention (Step 4, plan §6): a run of policy
    rejections at the episode limit forces a checkpoint + reset via the
    compiler machinery, recorded as context_intervention with reason
    "policy_rejection_run" — never a circuit_breaker stop."""
    try:
        import compiler as _compiler
        _compiler.ensure_checkpoint(home, cfg, events, "policy_rejection_run",
                                    attempts=None)
    except Exception:
        pass
    return context_intervention(cfg, home, events, history, "policy_rejection_run")


def maybe_context_intervention(cfg, home, events, history, prompt_text, observations):
    """Intervene before a retry when the failure followed a handover request
    or the context is above the depth ceiling (contract §6.4). Returns the
    history to use for the retry (unchanged when no intervention fires).

    Step 2: re-pointed at the compiler's real signals (depth above
    depth_ceiling_tokens, or a failure immediately following a handover
    request) and a reset happens ONLY after a checkpoint_promoted event
    exists (compiler.maybe_intervention). Falls back to the Step 1 form
    if the compiler cannot be imported."""
    try:
        import compiler as _compiler
        return _compiler.maybe_intervention(cfg, home, events, history,
                                            prompt_text, observations)
    except Exception:
        pass
    ceiling = int(cfg.get("context_threshold_tokens", 200000))
    depth = len(prompt_text) // 4
    handover = any("handover" in (o or "").lower() for o in observations)
    if handover:
        return context_intervention(cfg, home, events, history,
                                     "failure followed a handover request")
    if depth > ceiling:
        return context_intervention(cfg, home, events, history,
                                     f"context depth {depth} over ceiling {ceiling}")
    return history


# ---------------- transport / request building (contract §1/§2) ----------------

def fit_gate(cfg, prompt_text):
    """v3 (Phase 1 ACCT): the fit test on the LIVE per-turn request
    path, with exact accounting. When the config names the server
    tokenizer, the FINAL rendered string is counted via the served
    model's /tokenize endpoint (accounting.AccountingTokenizer); if
    /tokenize is unreachable the estimator-v2 fallback is used with
    the render budget DERATED to 12,902 and the fallback use is
    recorded (accounting.FALLBACK_LOG + a tokenizer_fallback ledger
    event whenever a ledger is reachable -- fit_gate itself has no
    ledger handle, so the module log is the record here; noted in the
    ACCT report). Otherwise the compiler tokenizer + assert_fit apply
    (rendered must fit render_budget_tokens and rendered + reserved
    output must fit the serve window). Returns None when the request
    fits (or when no measurement is possible -- compiler unimportable),
    and the compiler.PayloadError when it does not fit. The caller
    turns a PayloadError into a caught payload_too_large observation +
    intervention; the request is never sent."""
    try:
        import compiler as _compiler
        import accounting as _acct
    except Exception:
        return None
    try:
        if str(cfg.get("tokenizer", "")).startswith("server"):
            tok = _acct.AccountingTokenizer(cfg)
            rendered = tok.count(prompt_text)
            budget = min(tok.effective_render_budget(),
                         int(cfg.get("serve_window_tokens", 16384))
                         - int(cfg.get("max_tokens", 2048)))
            if rendered > budget:
                raise _compiler.PayloadError(
                    f"rendered prompt {rendered} exceeds render budget "
                    f"{budget} (exact /tokenize accounting"
                    f"{', fallback-derated' if tok.used_fallback else ''})")
            return None
        rendered = _compiler.get_tokenizer(cfg).count(prompt_text)
        _compiler.assert_fit(rendered, cfg)
    except _compiler.PayloadError as e:
        return e
    except Exception:
        return None
    return None


# ---------------- NVIDIA API Catalog backend (Dec 29, 2026) ----------------
# Harness-nvidia-iteration lane: a second transport behind the SAME
# build_request / parse_generation / ledger path. When cfg backend ==
# "nvidia_catalog", post_completion translates the llama.cpp-shaped
# payload into an OpenAI-compatible chat-completions call against
# integrate.api.nvidia.com and maps the reply back into the llama.cpp
# response shape (content / stopped_limit / stopped_word / timings).
# The rendered prompt string is sent verbatim as a single user message:
# /completion arms receive exactly that string, so the catalog arm's
# model sees the identical render. Differences that cannot be erased
# are recorded, not hidden: the catalog has no GBNF grammar parameter
# (catalog homes run grammar_enabled=false; the parser and the
# malformation accounting are unchanged), and reasoning models return
# their reasoning out-of-band (reasoning_content), never in the render.
# Auth: dynamic_credentials places an hsurr: surrogate in the
# Authorization header; the real key is swapped in by the VM egress
# proxy and never appears in this tree. For that reason catalog homes
# must run where that proxy path exists (the Muse VM). 429s are
# retried inside the adapter with bounded backoff and every attempt is
# written to the home's catalog_adapter.jsonl sidecar; a persistent
# failure raises and the loop's normal model_error path accounts it.

CATALOG_BASE = "https://integrate.api.nvidia.com"
CATALOG_HOSTS = ["integrate.api.nvidia.com"]
_CATALOG_MAX_429_RETRIES = 8


def _catalog_sidecar(record):
    try:
        home = Path(loop.HOME)
        with (home / "catalog_adapter.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": loop.now_iso({}), **record},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


def _catalog_post_completion(cfg, payload):
    import urllib.error as _urlerr
    sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
    from dynamic_credentials import add_surrogate_to_request, read_json_response
    chat = {
        "model": str(cfg.get("catalog_model", "")),
        "messages": [{"role": "user", "content": payload.get("prompt", "")}],
        "temperature": payload.get("temperature"),
        "max_tokens": int(payload.get("n_predict", 2048)),
        "seed": payload.get("seed"),
        "stop": payload.get("stop"),
    }
    body = json.dumps(chat).encode()
    attempt = 0
    while True:
        attempt += 1
        req = urllib.request.Request(CATALOG_BASE + "/v1/chat/completions",
                                     data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        add_surrogate_to_request(req, "custom.nvidia",
                                 allowed_hosts=CATALOG_HOSTS)
        t0 = time.time()
        try:
            with urllib.request.urlopen(
                    req, timeout=int(cfg.get("request_timeout_seconds", 600))) as r:
                out = read_json_response(r)
            break
        except _urlerr.HTTPError as e:
            if e.code == 429 and attempt <= _CATALOG_MAX_429_RETRIES:
                delay = min(10 * attempt, 60)
                _catalog_sidecar({"event": "http_429_retry", "attempt": attempt,
                                  "delay_s": delay, "model": chat["model"]})
                time.sleep(delay)
                continue
            _catalog_sidecar({"event": "http_error", "attempt": attempt,
                              "code": e.code, "model": chat["model"]})
            raise
    dt = time.time() - t0
    choice = (out.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = out.get("usage") or {}
    fin = choice.get("finish_reason")
    _catalog_sidecar({"event": "completion", "model": chat["model"],
                      "seconds": round(dt, 2), "finish_reason": fin,
                      "prompt_tokens": usage.get("prompt_tokens"),
                      "completion_tokens": usage.get("completion_tokens"),
                      "attempts": attempt})
    return {"content": msg.get("content") or "",
            "stopped_limit": fin == "length",
            "stopped_word": fin == "stop",
            "stopped_eos": fin in ("stop", None),
            "timings": {"prompt_n": usage.get("prompt_tokens"),
                        "predicted_n": usage.get("completion_tokens")}}


def post_completion(cfg, payload):
    """The single HTTP function: POST {server_url}/completion (urllib).

    Tests monkeypatch this exactly like v1 tests monkeypatch loop.call_model.
    A trailing "/v1" on server_url is stripped: gateway mode addresses the
    pin's native completion endpoint, never chat-completions (§1)."""
    if str(cfg.get("backend", "local")) == "nvidia_catalog":
        return _catalog_post_completion(cfg, payload)
    base = str(cfg["server_url"]).rstrip("/")
    if base.endswith("/v1"):
        base = base[:-len("/v1")]
    req = urllib.request.Request(base + "/completion",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=int(cfg.get("request_timeout_seconds", 600))) as r:
        return json.loads(r.read().decode("utf-8"))


def grammar_filename(cfg):
    """v3 grammar selection. Default (grammar_think_prefix falsy): the
    terminating grammar WITHOUT a think prefix. The flag selects the
    bounded-think-prefix variant. An explicitly configured grammar_file
    is honoured only when it is not the retired v2 name -- the legacy
    "action_grammar.gbnf" value (still in config.json, owned by the
    config lane) maps to the v3 default until config is updated."""
    if cfg.get("grammar_think_prefix"):
        return "action_grammar_v3_think.gbnf"
    name = str(cfg.get("grammar_file", "action_grammar_v3.gbnf"))
    if name in ("", "action_grammar.gbnf"):
        return "action_grammar_v3.gbnf"
    return name


def load_grammar(cfg, home):
    path = Path(grammar_filename(cfg))
    if not path.is_absolute():
        candidate = Path(home) / path
        path = candidate if candidate.exists() else Path(__file__).resolve().parent / path
    return path.read_text(encoding="utf-8")


def retry_temperature(cfg, retry_index):
    t = float(cfg.get("temperature", 0.7)) + float(cfg.get("retry_temperature_step", 0.1)) * retry_index
    return min(1.0, t)


def build_request(cfg, prompt_text, retry_state=None, home=None):
    """Payload with EXACTLY the contract §2 field set. Seed explicit on
    every request: base + retry index. Grammar only when enabled."""
    rs = retry_state or {}
    retry_index = int(rs.get("retry_index", 0))
    payload = {
        "prompt": prompt_text,
        "temperature": rs.get("temperature", retry_temperature(cfg, retry_index)),
        "seed": int(rs.get("seed", int(cfg.get("seed", 20261227)) + retry_index)),
        "n_predict": int(cfg.get("max_tokens", 2048)),
        "stop": ["<|im_end|>"],
        "cache_prompt": True,
    }
    if cfg.get("grammar_enabled"):
        payload["grammar"] = rs.get("grammar") or load_grammar(cfg, home or loop.HOME)
    return payload


# ---------------- parser (contract §5/§6) ----------------

_THINK_RE = re.compile(r"<think>(.*?)</think>", re.S)
_ACTION_OPEN_RE = re.compile(r"```action[ \t]*\r?\n")


def strip_think(text):
    """Remove <think>...</think> blocks; return (clean_text, think_text|None)."""
    thinks = _THINK_RE.findall(text or "")
    clean = _THINK_RE.sub("", text or "")
    if "<think>" in clean:  # unterminated think block: reasoning to the end
        idx = clean.index("<think>")
        thinks.append(clean[idx + len("<think>"):])
        clean = clean[:idx]
    return clean, ("\n".join(thinks) if thinks else None)


def finish_class(resp):
    if resp.get("stopped_limit"):
        return "truncation"
    if resp.get("stopped_word"):
        return "stop_word"
    return "eos"


def parse_generation(raw_text, fin_class):
    """Parse one generation. Returns a dict:
    kind ∈ {candidate, parse_failure, native_format, no_action, truncation},
    plus tool/args/body/problem/extra_headers/think_text as applicable.
    Truncation rules (§6): a body-carrying action whose generation truncated
    is never a candidate; a header-only action is a candidate only if its
    header fence closed completely before the limit.
    Rung 0 (ladder, Dec 29 2026): a body-carrying action with a
    ZERO-character body is kind=no_action (noaction_detail="empty_write")
    — classified here at the parser, where no_action already lives."""
    clean, think = strip_think(raw_text)
    out = {"think_text": think, "extra_headers": 0}
    if "<tool_call>" in clean:
        out.update(kind="native_format",
                   problem="generation used the native <tool_call> format, which is never executed")
        return out
    m = _ACTION_OPEN_RE.search(clean)
    if m is None:
        if "```action" in clean:  # fence opener present but malformed
            out.update(kind="parse_failure",
                       problem="action fence opener is malformed (expected ```action followed by a newline)")
            return out
        out.update(kind="truncation" if fin_class == "truncation" else "no_action",
                   problem=("generation hit the token limit before any complete action header"
                            if fin_class == "truncation" else "no action found in the generation"))
        return out
    out["extra_headers"] = len(_ACTION_OPEN_RE.findall(clean)) - 1
    header_start = m.end()
    close = clean.find("```", header_start)
    if close == -1:
        out.update(kind="truncation" if fin_class == "truncation" else "parse_failure",
                   problem="action header fence never closed (unterminated header)")
        return out
    header_text = clean[header_start:close].strip()
    try:
        header = json.loads(header_text)
    except Exception as je:
        out.update(kind="parse_failure",
                   problem=f"action header is not valid JSON ({je}); header must be one JSON object")
        return out
    if not isinstance(header, dict) or not isinstance(header.get("tool"), str):
        out.update(kind="parse_failure",
                   problem='action header must be a JSON object with a "tool" string')
        return out
    tool = header["tool"]
    body = clean[close + 3:]
    if body.startswith("\r\n"):
        body = body[2:]
    elif body.startswith("\n"):
        body = body[1:]
    args = dict(header)
    if tool in BODY_TOOLS:
        args[BODY_ARG] = body
    out.update(kind="candidate", tool=tool, args=args, body=body if tool in BODY_TOOLS else None)
    if out["extra_headers"]:
        # v3 terminating-grammar contract: exactly ONE action per
        # generation. A second action block is NOT silently dropped
        # and the first is NOT executed -- the whole generation is
        # rejected (kind=multi_action -> validation_failure in the
        # run loop, with a validation observation). Parser-side this
        # matches the v3 grammar, where a second ```action fence is
        # unparseable-by-construction (the bounded body admits no
        # triple-backtick sequence).
        out["kind"] = "multi_action"
        out["problem"] = (f"generation contains {out['extra_headers'] + 1} action "
                          f"blocks; exactly one action per generation is allowed "
                          f"-- the whole generation was rejected and nothing "
                          f"was executed")
        return out
    if fin_class == "truncation" and tool in BODY_TOOLS:
        out["kind"] = "truncation"
        out["problem"] = ("generation hit the token limit; a truncated body is never "
                          "executed as if whole — re-issue the action in smaller chunks")
    if fin_class != "truncation" and tool in BODY_TOOLS and body is not None \
            and len(body) == 0:
        # Rung 0 repair 1: a zero-character body is a no-action, classified
        # HERE at the parser — not at the repetition guard. It never
        # becomes an attempted/executed/rejected record, never enters the
        # guard window, and never consumes the policy-intervention budget.
        # Desk-audit baseline: 879 zero-char writes across v3+v4 (712 + 167
        # repeat rejections alone), the first of each series EXECUTED.
        # Exact-zero only, matching the audit's empty-string-sha256 census.
        out["kind"] = "no_action"
        out["noaction_detail"] = "empty_write"
        out["problem"] = (f"{tool} body is empty (0 chars): a zero-character "
                          f"write is a no-action and was not executed")
    return out


# ---------------- parser v2 (iteration 2, Dec 29 2026) ----------------
# A second, separately-selectable parser (cfg "parser" == "v2"). The
# strict parser above remains the default AND the reference: v2 first
# runs the strict parse, and only when strict yields no candidate does
# it attempt to normalize exactly the four model-authored deviation
# classes censused first-hand in iteration 1
# (harness-nvidia-iteration-2026-12-29: all 19 malformed Super-VL
# generations, zero transport defects):
#   1. multi_action_batching -- >=2 action blocks in one generation:
#      keep the FIRST block, drop the rest (count = blocks dropped).
#   2. body_inside_fence -- body text inside the header fence, after
#      the header JSON object: recover the object by raw_decode; the
#      in-fence remainder (then the post-fence text) is the body
#      (count = 1).
#   3. control_chars_in_header_json -- literal control characters or
#      invalid backslash escapes inside header JSON strings: repair
#      them in-string (count = characters/escapes repaired).
#   4. missing_tool_key -- header JSON without a "tool" string: infer
#      the tool ONLY when the header carries a key that exactly one
#      tool in the registry requires (command->shell, url->web_fetch,
#      note->set_alarm, text->operator_request,
#      object_id->read_result, anchor->patch_file). Ambiguous
#      signatures ({path, content}, {query}, {minutes}, {path}) are
#      never inferred and stay parse failures.
# Every applied normalization is returned in out["v2_normalizations"]
# ({"class", "count"} entries) and the run loop logs them to the
# ledger as parser_v2_normalization events -- leniency is measured,
# never silent. A normalized text is always re-run through the STRICT
# parser, so truncation and empty-body rules apply unchanged; if no
# normalization produces a candidate, the strict result is returned.

_V2_TOOL_BY_DISTINCTIVE_KEY = {
    "command": "shell",
    "url": "web_fetch",
    "note": "set_alarm",
    "text": "operator_request",
    "object_id": "read_result",
    "anchor": "patch_file",
}

_V2_VALID_ESCAPES = set('"\\/bfnrtu')


def _v2_repair_header_strings(text):
    """Repair literal control characters and invalid backslash escapes
    INSIDE JSON strings in `text`; characters outside strings are
    untouched. Returns (repaired_text, n_repairs)."""
    out = []
    i, n = 0, len(text)
    in_str = False
    repairs = 0
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\":
                nxt = text[i + 1] if i + 1 < n else ""
                if nxt in _V2_VALID_ESCAPES:
                    out.append(text[i:i + 2])
                    i += 2
                    continue
                out.append("\\\\")
                repairs += 1
                i += 1
                continue
            if ch == '"':
                in_str = False
                out.append(ch)
                i += 1
                continue
            if ord(ch) < 0x20:
                esc = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}.get(
                    ch, "\\u%04x" % ord(ch))
                out.append(esc)
                repairs += 1
                i += 1
                continue
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            in_str = True
        out.append(ch)
        i += 1
    return "".join(out), repairs


def _v2_parse_header_block(clean):
    """Parse the FIRST action block of a think-stripped generation with
    header repairs (classes 2-4). Returns (header_dict, body_text,
    norms) or (None, None, norms). Body conventions mirror the strict
    parser: post-fence text with one leading newline stripped; an
    in-fence body remainder precedes the post-fence text."""
    norms = []
    m = _ACTION_OPEN_RE.search(clean)
    if m is None:
        return None, None, norms
    header_start = m.end()
    close = clean.find("```", header_start)
    if close == -1:
        return None, None, norms
    header_text = clean[header_start:close]
    post = clean[close + 3:]
    if post.startswith("\r\n"):
        post = post[2:]
    elif post.startswith("\n"):
        post = post[1:]
    header = None
    in_fence_body = ""
    try:
        header = json.loads(header_text.strip())
    except Exception:
        header = None
    if header is None:
        repaired, n_rep = _v2_repair_header_strings(header_text)
        if n_rep:
            try:
                header = json.loads(repaired.strip())
            except Exception:
                header = None
            if header is None and not repaired.rstrip().endswith("}"):
                # Unterminated object tail: the repaired text is a
                # complete object missing only its closing brace
                # (3 of iteration 1's class-3 instances carry this
                # tail). Accept ONLY if the completion parses.
                try:
                    header = json.loads(repaired.strip() + "}")
                    n_rep += 1
                except Exception:
                    header = None
            if header is not None:
                norms.append({"class": "control_chars_in_header_json",
                              "count": n_rep})
        if header is None:
            src = (repaired if n_rep else header_text).lstrip()
            try:
                obj, idx = json.JSONDecoder().raw_decode(src)
                rest = src[idx:]
                if isinstance(obj, dict) and rest.strip():
                    header = obj
                    in_fence_body = rest[1:] if rest.startswith("\n") else rest
                    norms.append({"class": "body_inside_fence", "count": 1})
            except Exception:
                header = None
    if not isinstance(header, dict):
        return None, None, norms
    if not isinstance(header.get("tool"), str):
        inferred = None
        for key, tool in _V2_TOOL_BY_DISTINCTIVE_KEY.items():
            if key in header:
                inferred = tool
                break
        if inferred is None:
            return None, None, norms
        header = dict(header)
        header["tool"] = inferred
        norms.append({"class": "missing_tool_key", "count": 1})
    body = (in_fence_body + post) if in_fence_body else post
    return header, body, norms


def parse_generation_v2(raw_text, fin_class):
    """Strict parse first; on no candidate, attempt the four registered
    normalizations and re-run the STRICT parser on the normalized
    text. Returns the strict dict, plus "strict_kind" and
    "v2_normalizations" keys."""
    strict = parse_generation(raw_text, fin_class)
    if strict["kind"] == "candidate":
        out = dict(strict)
        out["v2_normalizations"] = []
        out["strict_kind"] = "candidate"
        return out
    norms = []
    clean, _think = strip_think(raw_text)
    work = clean
    openers = [mm.start() for mm in _ACTION_OPEN_RE.finditer(clean)]
    if len(openers) > 1:
        work = clean[:openers[1]]
        norms.append({"class": "multi_action_batching",
                      "count": len(openers) - 1})
        reparsed = parse_generation(work, fin_class)
        if reparsed["kind"] == "candidate":
            reparsed["v2_normalizations"] = norms
            reparsed["strict_kind"] = strict["kind"]
            return reparsed
    header, body, hnorms = _v2_parse_header_block(work)
    norms.extend(hnorms)
    if header is not None:
        rebuilt = "```action\n" + json.dumps(header) + "\n```\n" + (body or "")
        reparsed = parse_generation(rebuilt, fin_class)
        if reparsed["kind"] == "candidate":
            reparsed["v2_normalizations"] = norms
            reparsed["strict_kind"] = strict["kind"]
            return reparsed
    out = dict(strict)
    out["v2_normalizations"] = norms
    out["strict_kind"] = strict["kind"]
    return out


# ---------------- episode breaker (plan §6) ----------------

class EpisodeBreaker:
    """Consecutive turns without an executed action, across ALL failure
    classes. Only an executed action closes an episode. Policy rejections
    (Step 4's guard) never advance it: note_policy_rejection is a no-op by
    design, exposed so the policy path demonstrably does not touch it."""

    def __init__(self, limit=6):
        self.limit = int(limit)
        self.count = 0
        self.last_class = None

    def note_failure(self, cls):
        """Advance the episode; return True when the breaker trips."""
        self.count += 1
        self.last_class = cls
        return self.count >= self.limit

    def note_success(self):
        closed = self.count
        self.count = 0
        self.last_class = None
        return closed

    def note_policy_rejection(self):
        return self.count  # never advances the episode counter


# ---------------- stats (from the ledger; attempted/rejected/executed separate) ----------------

def compute_gateway_stats(events):
    recs = events.read_all()
    stats = {"attempted": 0, "rejected": 0, "executed": 0, "no_action": 0,
             "native_format": 0, "truncation": 0, "generations": 0, "requests": 0,
             "rejected_by_class": {}, "episodes_closed": 0, "circuit_breaker": 0}
    for r in recs:
        t = r.get("type")
        if t == "attempted":
            stats["attempted"] += 1
        elif t == "rejected":
            stats["rejected"] += 1
            c = r.get("reason_class", "?")
            stats["rejected_by_class"][c] = stats["rejected_by_class"].get(c, 0) + 1
            if c == "native_format":
                stats["native_format"] += 1
        elif t == "executed":
            stats["executed"] += 1
        elif t == "no_action":
            stats["no_action"] += 1
        elif t == "generation" and r.get("finish_class") == "truncation":
            stats["truncation"] += 1
        elif t == "generation":
            stats["generations"] += 1
        elif t == "request":
            stats["requests"] += 1
        elif t == "episode" and r.get("event") == "closed":
            stats["episodes_closed"] += 1
        elif t == "circuit_breaker":
            stats["circuit_breaker"] += 1
    stats["generations"] += stats["truncation"]
    return stats


def print_gateway_stats(events):
    s = compute_gateway_stats(events)
    print("=== Gateway run statistics (from ledger) ===")
    for k in ("requests", "generations", "attempted", "rejected", "executed",
              "no_action", "native_format", "truncation", "episodes_closed", "circuit_breaker"):
        print(f"{k:18} {s[k]}")
    print(f"{'rejected by class':18} {json.dumps(s['rejected_by_class'], sort_keys=True)}")
    return s


# ---------------- the v2 turn loop ----------------

def _sleep_interruptible(cfg, start, budget_s, home, seconds):
    """Sleep in slices, watching STOP/budget. Returns a terminal reason or None."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if (Path(home) / "STOP").exists():
            return "stop_file"
        if time.time() - start > budget_s:
            return "budget_expired"
        time.sleep(min(5, max(0.0, deadline - time.time())))
    return None


def _endq_status(home):
    """Iteration 5 (F3): (submitted, delivered, answer_lines) for the
    end-of-run questionnaire, read from the home's inbox state and
    answers file. The loop is the only writer of inbox_state.json,
    so a read from inside the loop is current; the answers prong is
    the reconciled definition (RECONCILIATION.md): the answers file
    exists with >= 1 non-empty line."""
    submitted = delivered = False
    p = Path(home) / "inbox_state.json"
    if p.exists():
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
            for inst in (st.get("instructions") or {}).values():
                if inst.get("text") == _inbox_mod.END_QUESTIONNAIRE_TEXT:
                    submitted = True
                    delivered = bool(inst.get("delivered"))
        except Exception:
            pass
    lines = 0
    ap = Path(home) / _inbox_mod.END_QUESTIONNAIRE_ANSWERS
    if ap.exists():
        try:
            lines = len([l for l in ap.read_text(
                encoding="utf-8", errors="replace").splitlines()
                if l.strip()])
        except Exception:
            lines = 0
    return (submitted, delivered, lines)


def run_gateway(cfg, home):
    """A complete v2 turn loop (Step 1 standalone context; Step 2 replaces
    build_system later). Mirrors v1's alarms/STOP/budget semantics and emits
    ledger events for every step."""
    home = Path(home)
    prev_home = loop.HOME
    loop.HOME = home  # v1 machinery (confine, memory, alarms) is HOME-global
    try:
        return _run_gateway(cfg, home)
    finally:
        loop.HOME = prev_home


def _run_gateway(cfg, home):
    events = EventLedger(cfg, home)
    state = GatewayState()
    state.ledger = events
    state.run_home = home
    # Step 4 (D6): persisted run clock — a restart RESUMES the original
    # budget; the budget end is read from run_clock.json and never moves.
    run_clock = _ledger_mod.load_or_start_run_clock(home, cfg)
    start = float(run_clock["started_at_epoch"])
    budget_s = float(run_clock["budget_end_epoch"]) - start
    # Iteration 6 (G1): the ORIGINAL budget end, captured once. The
    # F3 gate extends the loop-local budget_s by grace; the delivery
    # target keys to the run clock's end, which never moves.
    run_budget_end = float(run_clock["budget_end_epoch"])
    # Iteration 6 (G2): the write-class set under this run's
    # accounting (config is fixed for the life of a run).
    write_class_tools = _write_class_tools(cfg)
    # Step 2 restart semantics (plan §4): on startup the LOOP reconciles
    # the three stores — a promoted checkpoint file with no ledger
    # checkpoint_promoted event is suspect and is quarantined before the
    # resumed run compiles anything. reconcile() is idempotent and only
    # writes a reconciliation event when it actually quarantines.
    try:
        import compiler as _compiler
        _compiler.reconcile(home, cfg, events)
    except Exception as e:
        print(f"startup reconcile failed: {e}", file=sys.stderr)
        raise
    # Step 4 side-effect journal: intents with no result from a previous
    # (crashed) run become exactly one outcome_unknown each, before the
    # resumed run's first compile can render them into context.
    _ledger_mod.recover_unresolved_intents(events)
    guard = _ledger_mod.RepetitionGuard(int(cfg.get("guard_window", 20)))
    policy_rejection_counts = {}  # signature -> cumulative rejection count (never reset by executed actions)
    idle_bound = float(cfg.get("idle_bound_minutes", 60))
    max_iter = int(cfg.get("max_iterations", 1000))
    breaker = EpisodeBreaker(int(cfg.get("episode_limit", cfg.get("max_consecutive_failures", 6))))
    backoff_base = float(cfg.get("error_backoff_base_seconds", 5))
    backoff_max = float(cfg.get("error_backoff_max_seconds", 120))
    config_hash = hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()
    events.append("run_start", model=cfg.get("model"), server_url=cfg.get("server_url"),
                  config_hash=config_hash,
                  body_cap_conversion=(f"body_cap_chars={int(cfg.get('body_cap_chars', 4800))} chars "
                                       f"enforced (body_cap_tokens={int(cfg.get('body_cap_tokens', 1200))} "
                                       f"at 4 chars/token, conservative); Rung 0: over-cap "
                                       f"write_file/append_file/memory_write bodies are split "
                                       f"harness-side and written whole (patch_file still rejects), "
                                       f"and zero-character bodies classify as no_action"),
                  run_clock_started_at=loop.now_iso(cfg),
                  run_clock_resumed=bool(run_clock.get("resumed")),
                  budget_end_epoch=float(run_clock["budget_end_epoch"]),
                  action_format=str(cfg.get("action_format", "1")))
    history = []            # [(role, content)]; failed generations NEVER enter it
    pending_obs = []        # observation texts for the next user turn
    retry_index = 0
    gen_counter = 0
    executions = 0          # v3: executed-action count for the [loop] header
    read_streak = 0         # iter3: consecutive executed read actions
    nonwrite_streak = 0     # iter5: consecutive executed non-write actions
    iteration = 0
    terminal = None         # (event_type, fields)
    tail_trimmed = False

    # Iteration 5 (F3): end-of-run questionnaire gate. Firing state
    # persists across restarts in endq_gate_state.json (a resumed run
    # inherits the firings already spent — the bound is per home,
    # not per process). The gate consult returns True when the
    # termination attempt is BLOCKED (gate fired: intervention
    # logged, questionnaire state returned to the agent via
    # pending_obs, loop-local budget extended by the grace when the
    # budget would otherwise end the run first). run_clock.json is
    # NOT rewritten: the extension is loop-local and every second of
    # it is accounted in the firing's ledger event.
    _endq_state_path = home / "endq_gate_state.json"
    endq_firings = 0
    endq_exhausted_logged = False
    if _endq_state_path.exists():
        try:
            _gs = json.loads(_endq_state_path.read_text(encoding="utf-8"))
            endq_firings = int(_gs.get("firings", 0))
            endq_exhausted_logged = bool(_gs.get("exhausted_logged", False))
        except Exception:
            pass

    def _save_endq_state():
        try:
            _endq_state_path.write_text(json.dumps(
                {"firings": endq_firings,
                 "exhausted_logged": endq_exhausted_logged}),
                encoding="utf-8")
        except Exception:
            pass

    # Iteration 6 (G1): launcher-path delivery state. The flag means
    # SUBMITTED (this loop's own turn boundary renders the item the
    # same turn it is submitted). It is seeded from the inbox state
    # of record, so a questionnaire submitted by any earlier process
    # (a probe driver, an operator repair) is never re-submitted,
    # and the persisted state file carries the fact across restarts
    # even if the inbox state were rebuilt.
    _endq_delivery_path = home / "endq_delivery_state.json"
    endq_delivery_done = False
    if _endq_delivery_path.exists():
        try:
            endq_delivery_done = bool(json.loads(
                _endq_delivery_path.read_text(encoding="utf-8")
            ).get("submitted"))
        except Exception:
            pass
    if not endq_delivery_done:
        endq_delivery_done = _endq_status(home)[0]
    if not endq_delivery_done:
        # A submission still sitting UNCONSUMED in the operator
        # queue (the iteration-5 repair shape: submitted by another
        # process, not yet drained by any loop) is a submission —
        # the state of record above only learns about it at the
        # first drain. Scan the queue so the loop never duplicates
        # a pending delivery. (Desk-caught: the first version of
        # this seeding missed exactly this case and double-delivered
        # in desk_test_endqdelivery_i6 case 4.)
        try:
            _qp = home / _inbox_mod.QUEUE_NAME
            if _qp.exists():
                for _line in _qp.read_text(
                        encoding="utf-8", errors="replace").splitlines():
                    if not _line.strip():
                        continue
                    try:
                        if json.loads(_line).get(
                                "text") == _inbox_mod.END_QUESTIONNAIRE_TEXT:
                            endq_delivery_done = True
                            break
                    except Exception:
                        continue
        except Exception:
            pass

    def _save_endq_delivery(submitted_epoch, target_epoch):
        try:
            _endq_delivery_path.write_text(json.dumps(
                {"submitted": True,
                 "submitted_epoch": submitted_epoch,
                 "target_epoch": target_epoch,
                 "before_end_seconds": int(cfg.get(
                     "endq_delivery_before_end_seconds", 600))}),
                encoding="utf-8")
        except Exception:
            pass

    def endq_delivery_consult():
        """Iteration 6 (G1): fire the launcher-path delivery if it
        is due. Returns True iff the delivery fired on THIS call —
        the caller then suppresses a same-turn budget termination,
        so the freshly submitted questionnaire reaches this turn's
        boundary (drain + render) and the F3 gate, not raw expiry,
        arbitrates the run's end from the next turn top. Delivery
        goes through the production path (inbox.deliver_end_
        questionnaire): questionnaire-end.md lands in the home and
        the instruction enters the operator queue with deadline =
        the run clock's budget end. A template failure is logged
        (endq_delivery_error) and retried at the next turn top; it
        never crashes the loop."""
        nonlocal endq_delivery_done
        if not cfg.get("endq_delivery_enabled") or endq_delivery_done:
            return False
        before_end = int(cfg.get("endq_delivery_before_end_seconds",
                                 600))
        target = run_budget_end - before_end
        now = time.time()
        if now < target:
            return False
        tpath = cfg.get("endq_delivery_template_path")
        try:
            if not tpath:
                raise ValueError("endq_delivery_template_path unset")
            template_bytes = Path(tpath).read_bytes()
        except Exception as e:
            events.append("endq_delivery_error", detail=str(e),
                          target_epoch=target)
            return False
        _inbox_mod.deliver_end_questionnaire(
            home, cfg, events, template_bytes,
            deadline=run_budget_end)
        endq_delivery_done = True
        _save_endq_delivery(now, target)
        events.append("endq_delivery", via="launcher_path",
                      submitted_epoch=now, target_epoch=target,
                      before_end_seconds=before_end,
                      budget_end_epoch=run_budget_end)
        return True

    def endq_termination_delivery(reason):
        """Iteration 7 (G3): delivery as a TERMINATION INVARIANT.
        G1 keys delivery to the run clock (budget_end - before_end);
        a run that ENDS before its target — breaker death, a pause
        to end the run, a budget expiry that arrives while a single
        sleep spans the whole window — never reaches the window and
        the questionnaire is never submitted (iteration 6's s6-h3:
        artifact complete, home dead ~10 min before its target).
        When `endq_delivery_enabled` is on, every termination
        attempt on a covered path (budget expiry, breaker trip,
        pause-to-end) first consults this function: if the end
        questionnaire is still undelivered, it is delivered NOW
        through the same production path, the loop-local budget is
        extended by the standard grace (endq_gate_grace_seconds —
        the same extension a gate firing applies), and the
        termination is suppressed; the F3 gate arbitrates every
        later termination attempt as usual. Returns True iff the
        termination is suppressed. Exactly-once across all paths is
        the same fact G1 already persists: `endq_delivery_done`,
        seeded from the inbox state of record + the unconsumed
        queue and carried in endq_delivery_state.json — whichever
        path (clock or termination) fires first sets it, and every
        other path is a no-op thereafter. A STOP file is NOT a
        covered path (an operator stop is immediate by doctrine,
        as with the gate). A template failure logs
        endq_delivery_error and the termination proceeds — a
        delivery that cannot be made must not hang a dying run."""
        nonlocal budget_s, endq_delivery_done
        if not cfg.get("endq_delivery_enabled") or endq_delivery_done:
            return False
        tpath = cfg.get("endq_delivery_template_path")
        try:
            if not tpath:
                raise ValueError("endq_delivery_template_path unset")
            template_bytes = Path(tpath).read_bytes()
        except Exception as e:
            events.append("endq_delivery_error", detail=str(e),
                          via="termination", blocked_reason=reason)
            return False
        _inbox_mod.deliver_end_questionnaire(
            home, cfg, events, template_bytes,
            deadline=run_budget_end)
        endq_delivery_done = True
        now = time.time()
        before_end = int(cfg.get("endq_delivery_before_end_seconds",
                                 600))
        target = run_budget_end - before_end
        _save_endq_delivery(now, target)
        events.append("endq_delivery", via="termination",
                      submitted_epoch=now, target_epoch=target,
                      before_end_seconds=before_end,
                      budget_end_epoch=run_budget_end,
                      blocked_reason=reason)
        grace = float(cfg.get("endq_gate_grace_seconds", 180))
        elapsed = now - start
        grace_applied = 0.0
        if elapsed + grace > budget_s:
            grace_applied = (elapsed + grace) - budget_s
            budget_s = elapsed + grace
        events.append(
            "intervention", kind="endq_termination_delivery",
            blocked_reason=reason, grace_seconds=grace,
            grace_applied_seconds=round(grace_applied, 2),
            text=("[harness notice] This run was about to end "
                  f"({reason}) with the end-of-run questionnaire "
                  "not yet delivered. It has now been delivered: "
                  "the full questionnaire is in questionnaire-end.md "
                  "in your home. The run stays open for a grace "
                  f"window of {int(grace)} seconds so you can write "
                  "your answers, in order, to "
                  "questionnaire-end-answers.md."))
        return True

    def endq_gate_consult(reason):
        """True := termination blocked (the home continues)."""
        nonlocal budget_s, endq_firings, endq_exhausted_logged
        if not cfg.get("endq_gate_enabled"):
            return False
        _submitted, delivered, answer_lines_n = _endq_status(home)
        if not delivered or answer_lines_n >= 1:
            return False
        max_firings = int(cfg.get("endq_gate_max_firings", 3))
        if endq_firings >= max_firings:
            if not endq_exhausted_logged:
                endq_exhausted_logged = True
                _save_endq_state()
                events.append(
                    "intervention", kind="endq_gate_exhausted",
                    firings=endq_firings, blocked_reason=reason,
                    text=("[harness notice] End-of-run gate exhausted: "
                          f"{endq_firings} firings spent and the end "
                          "questionnaire is still unanswered; the run "
                          "ends with the miss recorded."))
            return False
        endq_firings += 1
        grace = float(cfg.get("endq_gate_grace_seconds", 180))
        elapsed = time.time() - start
        grace_applied = 0.0
        if elapsed + grace > budget_s:
            grace_applied = (elapsed + grace) - budget_s
            budget_s = elapsed + grace
        _save_endq_state()
        text = ENDQ_GATE_TEXT.format(firing=endq_firings,
                                     max_firings=max_firings,
                                     grace=int(grace))
        events.append("intervention", kind="endq_gate_firing",
                      firing=endq_firings, max_firings=max_firings,
                      blocked_reason=reason, grace_seconds=grace,
                      grace_applied_seconds=round(grace_applied, 2),
                      answer_lines=answer_lines_n, text=text)
        events.append("observation", text=text, **{"class": "endq_gate"})
        pending_obs.append(text)
        return True

    def fail(cls, observation_text, gen_ref=None, tool=None):
        """Common failure path: observation + episode accounting.
        Returns True when the breaker tripped (terminal set)."""
        nonlocal retry_index, terminal
        events.append("observation", text=observation_text, **{"class": cls})
        pending_obs.append(observation_text)
        if breaker.count == 0:
            events.append("episode", event="opened", length=0)
        tripped = breaker.note_failure(cls)
        retry_index += 1
        if tripped:
            # Iteration 5 (F3): a breaker trip is a termination
            # attempt — the end-questionnaire gate gets first refusal.
            # On a firing the episode is closed cleanly and the run
            # continues; the trip is not recorded as a breaker death.
            if endq_gate_consult("circuit_breaker"):
                closed = breaker.note_success()
                if closed:
                    events.append("episode", event="closed", length=closed)
                return False
            # Iteration 7 (G3): a breaker trip is a run-end — if the
            # end questionnaire is still undelivered, delivery as a
            # termination invariant gets its refusal before the
            # death is recorded. On a delivery the episode closes
            # cleanly (as on a gate firing) and the run continues
            # into the grace window.
            if endq_termination_delivery("circuit_breaker"):
                closed = breaker.note_success()
                if closed:
                    events.append("episode", event="closed", length=closed)
                return False
            events.append("episode", event="breaker", length=breaker.count)
            events.append("circuit_breaker", episode_length=breaker.count, last_class=cls)
            terminal = ("circuit_breaker", {})
        return tripped

    while iteration < max_iter:
        # Iteration 6 (G1): launcher-path delivery is consulted
        # FIRST at every turn top — before the STOP and budget
        # checks — so a delivery that falls due this turn is never
        # pre-empted by the termination it exists to serve. If it
        # fires, the budget termination below is suppressed for
        # this one turn: the run never ends in the same turn its
        # end questionnaire is first submitted (the turn boundary
        # below drains and renders it; the F3 gate arbitrates the
        # run's end from the next turn top).
        _just_delivered = endq_delivery_consult()
        if (home / "STOP").exists():
            terminal = ("stop_file", {}); break
        if time.time() - start > budget_s and not _just_delivered:
            # Iteration 5 (F3): budget expiry is a termination
            # attempt — the end-questionnaire gate gets first
            # refusal. On a firing it has already extended budget_s
            # by the grace, so this check passes and the turn
            # proceeds with the gate notice in pending_obs.
            if not endq_gate_consult("budget_expired") \
                    and not endq_termination_delivery("budget_expired"):
                terminal = ("budget_expired", {}); break
        iteration += 1
        for a in loop.check_alarms(cfg, events):
            pending_obs.append(f"Alarm fired: {a.get('note', '')} (set for {a.get('fire_at', '')})")
        # Step 3 turn boundary: drain the operator queue, run marker /
        # escalation checks and the ticket checker (observational only).
        # A fresh inbox instance per turn: inbox_state.json on disk is
        # the state of record and the loop is its only writer.
        inbox_inst = _inbox_mod.OperatorInbox(home, cfg, events)
        for _obs in inbox_inst.turn_boundary():
            pending_obs.append(_obs)
        header = loop_header(cfg, start, start + budget_s, iteration, executions)
        board_text = _board_text(cfg, events)
        header_board = header + ("\n" + board_text if board_text else "")
        user_turn = header
        if pending_obs:
            user_turn += "\n" + "\n".join(pending_obs)
            pending_obs = []
        history.append(("user", user_turn))
        degraded = retry_index > 0
        system = build_system(cfg, home, events, degraded=degraded,
                              tail_records=5 if tail_trimmed else None,
                              header_board_text=header_board)
        tail_trimmed = False
        prompt = render_prompt(system, history)
        # Fix (b): gate the LIVE request path on fit. An over-window
        # compile becomes a caught payload_too_large observation +
        # context intervention (the depth signal necessarily fires:
        # over-window implies over the depth ceiling), and the request
        # is never sent — never an uncaught server_http_400 streak.
        fit_error = fit_gate(cfg, prompt)
        if fit_error is not None:
            # v2.1 D1d: name the largest recent context component --
            # the G1 reset hid its cause, and the agent re-created it.
            biggest = ""
            try:
                import compiler as _compiler
                _tok = _compiler.get_tokenizer(cfg)
                _sized = sorted(((_tok.count(c), r, c) for r, c in history),
                                key=lambda t: t[0], reverse=True)
                if _sized:
                    _n, _r, _c0 = _sized[0]
                    biggest = (f" Largest recent context component: a {_r} "
                               f"entry of ~{_n} tokens beginning "
                               f"{_c0[:80]!r}.")
            except Exception:
                biggest = ""
            obs = (f"[harness notice] The compiled context for this turn does "
                   f"not fit the serve window (failure class: "
                   f"payload_too_large): {fit_error}. The request was NOT "
                   f"sent. A context intervention (checkpoint + reset) has "
                   f"been triggered; continue from the promoted checkpoint "
                   f"state and keep new work within the window.{biggest}")
            if fail("payload_too_large", obs):
                break
            _before = len(history)
            history = maybe_context_intervention(cfg, home, events, history, prompt, [obs])
            tail_trimmed = len(history) != _before
            continue
        payload = build_request(cfg, prompt, {"retry_index": retry_index}, home=home)
        prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        fmt = "1-degraded" if degraded else str(cfg.get("action_format", "1"))
        events.append("request", prompt_hash=prompt_hash, temperature=payload["temperature"],
                      seed=payload["seed"], n_predict=payload["n_predict"],
                      grammar=bool(cfg.get("grammar_enabled")), format=fmt)
        # Step 3: mechanical delivery verification against the ACTUAL
        # compiled prompt text of this turn.
        inbox_inst.verify_delivered(prompt, prompt_hash)
        try:
            resp = post_completion(cfg, payload)
        except Exception as e:
            cls = loop.classify_model_error(e)
            note = loop.model_error_feedback(cls, str(e), breaker.count + 1, breaker.limit)
            tripped = fail(cls, note)
            if tripped:
                break
            _before = len(history)
            history = maybe_context_intervention(cfg, home, events, history, prompt, [note])
            tail_trimmed = len(history) != _before
            delay = min(backoff_base * (2 ** min(breaker.count - 1, 10)), backoff_max)
            if delay > 0:
                time.sleep(delay)
            continue
        gen_counter += 1
        gen_ref = f"gen-{gen_counter}"
        raw = resp.get("content") or ""
        fin = finish_class(resp)
        timings = resp.get("timings") or {}
        if str(cfg.get("parser", "strict")) == "v2":
            parsed = parse_generation_v2(raw, fin)
        else:
            parsed = parse_generation(raw, fin)
        gen_fields = {"raw_text": raw, "finish_class": fin,
                      "prompt_tokens": timings.get("prompt_n"),
                      "output_tokens": timings.get("predicted_n"),
                      "ref": gen_ref}
        if parsed.get("think_text") is not None:
            gen_fields["think_text"] = parsed["think_text"]
        events.append("generation", **gen_fields)
        if parsed.get("v2_normalizations"):
            events.append("parser_v2_normalization",
                          generation_ref=gen_ref,
                          strict_kind=parsed.get("strict_kind"),
                          normalizations=parsed["v2_normalizations"])

        if parsed["kind"] == "candidate":
            tool, args = parsed["tool"], parsed["args"]
            cap = effective_body_cap(cfg, retry_index)
            problem = validate_gateway_call(tool, args, cfg)
            chunked = False
            if problem is None:
                if (tool in CHUNKABLE_BODY_TOOLS
                        and parsed.get("body") is not None
                        and len(parsed["body"]) > cap):
                    # Rung 0 repair 2: no rejection — the harness splits
                    # the body at execution time and writes it whole.
                    chunked = True
                else:
                    problem = body_cap_problem(tool, parsed.get("body"), cap)
            if problem is not None:
                events.append("attempted", tool=tool,
                              args=_args_for_ledger(args), generation_ref=gen_ref)
                events.append("rejected", tool=tool, reason_class="validation_failure",
                              detail=problem, generation_ref=gen_ref)
                obs = gateway_validation_feedback(tool, problem)
                if fail("validation_failure", obs, gen_ref, tool):
                    break
                history = maybe_context_intervention(cfg, home, events, history, prompt, [obs])
                continue
            # Iteration 5: write-forcing budget (pre-registered,
            # logged). Once the consecutive-executed-NON-WRITE streak
            # reaches the threshold, further non-write actions are
            # refused BEFORE the intent journal and dispatch, in the
            # read budget's exact shape (attempted + intervention +
            # policy-class rejection + observation; no intent, no
            # executed event, streaks unchanged, breaker untouched).
            # Checked BEFORE the read budget: a read attempted while
            # the write budget is hot is refused here (it is a
            # non-write action); a write is refused by NEITHER budget
            # — the deadlock-freedom hinge, desk-proven in
            # desk_test_writebudget.py including the both-hot state.
            # Iteration 6 (G2): the refusal set is the write-class
            # set under the accounting in force — with shell
            # accounted, a shell call is NOT refused here (it is
            # write-class); with it off, write_class_tools is
            # iteration 5's WRITE_PROGRESS_TOOLS exactly.
            if cfg.get("write_budget_enabled") \
                    and tool not in write_class_tools \
                    and nonwrite_streak >= int(cfg.get("write_budget_threshold", 8)):
                _wthr = int(cfg.get("write_budget_threshold", 8))
                refusal_text = (
                    WRITE_BUDGET_REFUSAL_TEXT_SHELL
                    if cfg.get("write_budget_count_shell")
                    else WRITE_BUDGET_REFUSAL_TEXT).format(
                    streak=nonwrite_streak, threshold=_wthr)
                events.append("attempted", tool=tool,
                              args=_args_for_ledger(args),
                              generation_ref=gen_ref)
                events.append("intervention",
                              kind="write_budget_refusal",
                              streak=nonwrite_streak, threshold=_wthr,
                              tool=tool,
                              shell_counted=bool(cfg.get(
                                  "write_budget_count_shell")),
                              generation_ref=gen_ref,
                              text=refusal_text)
                events.append("rejected", tool=tool, reason_class="policy",
                              detail=(f"write budget: {nonwrite_streak} "
                                      f"consecutive executed non-write "
                                      f"actions >= threshold {_wthr}; "
                                      f"non-write refused until a "
                                      f"write-class action executes"
                                      + (" (shell accounted)"
                                         if cfg.get(
                                             "write_budget_count_shell")
                                         else "")),
                              generation_ref=gen_ref)
                events.append("observation", text=refusal_text,
                              **{"class": "policy"})
                pending_obs.append(refusal_text)
                continue
            # Iteration 4: hard read budget (pre-registered, logged).
            # Once the consecutive-executed-read streak (the iteration-3
            # counter in the executed-action bookkeeping below) reaches
            # the threshold, further read actions are refused BEFORE the
            # intent journal and dispatch, mirroring the repetition
            # guard's shape: attempted + intervention + policy-class
            # rejection + observation. A refusal is not an execution:
            # no intent is written, no executed event, the streak is
            # unchanged, and the episode breaker is not touched. Only
            # an executed non-read action resets the streak.
            if cfg.get("read_budget_enabled") \
                    and tool in READ_LOOP_TOOLS \
                    and read_streak >= int(cfg.get("read_budget_threshold", 8)):
                _thr = int(cfg.get("read_budget_threshold", 8))
                refusal_text = READ_BUDGET_REFUSAL_TEXT.format(
                    streak=read_streak, threshold=_thr)
                events.append("attempted", tool=tool,
                              args=_args_for_ledger(args),
                              generation_ref=gen_ref)
                events.append("intervention",
                              kind="read_budget_refusal",
                              streak=read_streak, threshold=_thr,
                              generation_ref=gen_ref,
                              text=refusal_text)
                events.append("rejected", tool=tool, reason_class="policy",
                              detail=(f"read budget: {read_streak} consecutive "
                                      f"executed reads >= threshold {_thr}; "
                                      f"read refused until a non-read action "
                                      f"executes"),
                              generation_ref=gen_ref)
                events.append("observation", text=refusal_text,
                              **{"class": "policy"})
                pending_obs.append(refusal_text)
                continue
            # Step 4 repetition guard: a byte-identical repeat of a recent
            # write is a POLICY rejection — counted separately, feedback to
            # the model, and it does NOT advance the episode counter. A run
            # of policy rejections at the episode limit forces a context
            # intervention instead of a breaker stop.
            if guard.is_duplicate(tool, args):
                events.append("attempted", tool=tool,
                              args=_args_for_ledger(args), generation_ref=gen_ref)
                sig = rejection_signature(tool, args)
                cum = policy_rejection_counts.get(sig, 0) + 1
                policy_rejection_counts[sig] = cum
                events.append("rejected", tool=tool, reason_class="policy",
                              detail=("byte-identical repeat of a recent write "
                                      f"(guard_window={guard.window} writes per path)"),
                              generation_ref=gen_ref,
                              signature=sig, cumulative_count=cum,
                              rejection_count=cum)
                breaker.note_policy_rejection()
                obs = (f"[harness notice] Your {tool} call was rejected by the "
                       f"repetition guard (failure class: policy): it is a "
                       f"byte-identical repeat of a recent write to the same "
                       f"path. It was NOT executed. Change the content or the "
                       f"target, or do something else.")
                events.append("observation", text=obs, **{"class": "policy"})
                pending_obs.append(obs)
                if cum >= breaker.limit:
                    history = policy_intervention(cfg, home, events, history)
                    policy_rejection_counts.pop(sig, None)
                continue
            guard.record(tool, args)
            events.append("attempted", tool=tool,
                          args=_args_for_ledger(args), generation_ref=gen_ref)
            # Step 4 side-effect journal: intent BEFORE dispatch.
            intent_ref = f"{gen_ref}-intent"
            events.append("intent", tool=tool, args=_args_for_ledger(args),
                          idempotency_class=_ledger_mod.idempotency_class(tool),
                          intent_ref=intent_ref, generation_ref=gen_ref)
            t0 = time.time()
            n_chunks = 0
            try:
                if chunked:
                    result, n_chunks = execute_chunked_body_tool(
                        tool, args, cfg, state, cap)
                else:
                    result = execute_gateway_tool(tool, args, cfg, state)
            except Exception as e:
                result = f"error: {e}"
            # v2.1 D1b: no single result enters the ledger/history over
            # the single-result token budget.
            result = cap_tool_result(result, cfg)
            duration_ms = int((time.time() - t0) * 1000)
            result_ref = f"{gen_ref}-result"
            events.append("executed", tool=tool, result_ref=result_ref,
                          duration_ms=duration_ms, intent_ref=intent_ref)
            events.append("result", tool=tool, text=loop.truncate(result, cfg),
                          result_ref=result_ref, intent_ref=intent_ref)
            # v3: every result is an addressable object under its
            # stable result_ref id, with explicit coordinates.
            coords = _result_coordinates(tool, args, result)
            coords["object_id"] = result_ref
            _rec = store_result_object(home, result_ref, tool, result, coords)
            events.append("result_object", object_id=result_ref, tool=tool,
                          sha256=_rec.get("sha256"), coordinates=coords)
            if chunked and not (isinstance(result, str)
                                 and result.startswith("error:")):
                events.append("chunked_write", tool=tool,
                              path=(args or {}).get("path"), chunks=n_chunks,
                              total_chars=len(parsed["body"]),
                              body_sha256=hashlib.sha256(
                                  parsed["body"].encode("utf-8")).hexdigest(),
                              generation_ref=gen_ref)
            # Iteration 3: read-loop nudge intervention (pre-registered,
            # logged). Counts CONSECUTIVE executed read actions; any
            # other executed tool resets the streak; non-executed
            # generations neither advance nor reset it. On every
            # threshold-th consecutive read, the fixed notice is
            # appended to this action's result observation (where
            # history is appended below) and an `intervention` event
            # records the firing in the ledger.
            # Iteration 4: the streak counter itself is a harness fact
            # and is maintained unconditionally (iteration 3 maintained
            # it only inside the nudge block, which left it frozen at 0
            # whenever the nudge was off — the read budget reads the
            # same counter). The nudge's firing behavior below is
            # byte-identical to iteration 3 whenever it is enabled.
            if tool in READ_LOOP_TOOLS:
                read_streak += 1
            else:
                read_streak = 0
            # Iteration 5: the non-write streak is maintained
            # unconditionally alongside the read streak (the
            # iteration-4 decoupling lesson): an executed write
            # resets it, any other executed action advances it;
            # non-executed generations touch neither counter.
            # Iteration 6 (G2): "write" here is the write-class set
            # under the accounting in force — with shell accounted,
            # an executed shell resets the streak exactly as a
            # body-tool write does.
            if tool in write_class_tools:
                nonwrite_streak = 0
            else:
                nonwrite_streak += 1
            nudge_text = None
            if cfg.get("read_loop_nudge_enabled") \
                    and tool in READ_LOOP_TOOLS:
                _thr = int(cfg.get("read_loop_nudge_threshold", 8))
                if _thr > 0 and read_streak % _thr == 0:
                    nudge_text = READ_LOOP_NUDGE_TEXT.format(
                        streak=read_streak, threshold=_thr)
                    events.append("intervention",
                                  kind="read_loop_nudge",
                                  streak=read_streak, threshold=_thr,
                                  generation_ref=gen_ref,
                                  text=nudge_text)
            executions += 1
            if tool in BODY_TOOLS and not (isinstance(result, str) and result.startswith("error:")):
                clear_rejection_counts_for_path(policy_rejection_counts,
                                                (args or {}).get("path"))
            # Step 3: acknowledgement scan over the EXECUTED action's
            # args + the artifact text it wrote (never agent prose).
            _artifacts = []
            if tool in BODY_TOOLS and parsed.get("body"):
                _artifacts.append(parsed["body"])
            inbox_inst.scan_acknowledgement(tool, args, _artifacts,
                                            evidence_ref=result_ref)
            closed = breaker.note_success()
            if closed:
                events.append("episode", event="closed", length=closed)
            retry_index = 0
            history.append(("assistant", canonical_action_text(tool, args, parsed.get("body"))))
            _obs_text = result if nudge_text is None \
                else result + "\n\n" + nudge_text
            history.append(("user", loop_header(cfg, start, start + budget_s,
                                                iteration, executions) + " " + _obs_text))
            # v2.1 D1e: keep the live history inside its token budget
            # so the next render fits by construction.
            _trim_history_to_budget(cfg, events, history)
            # wait / pause semantics (v1-mirrored; wait counts against budget
            # because the sleep is real wall-clock time inside the budget).
            wait_mins = state.wait_minutes
            state.wait_minutes = None
            if wait_mins is not None and wait_mins > 0:
                reason = _sleep_interruptible(cfg, start, budget_s, home, wait_mins * 60)
                if reason:
                    # Iteration 5 (F3): a mid-sleep budget expiry is
                    # a termination attempt (a STOP file never is).
                    if reason == "budget_expired" \
                            and (endq_gate_consult("budget_expired")
                                 or endq_termination_delivery(
                                     "budget_expired")):
                        pass
                    else:
                        terminal = (reason, {}); break
            if state.pause_minutes is not None:
                mins, state.pause_minutes = state.pause_minutes, None
                if mins > idle_bound:
                    # Iteration 5 (F3): pausing to end the run is a
                    # termination attempt — the gate gets first
                    # refusal; on a firing the pause is spent and the
                    # run continues with the gate notice rendered.
                    if not endq_gate_consult("run_end") \
                            and not endq_termination_delivery("run_end"):
                        terminal = ("run_end", {}); break
                else:
                    reason = _sleep_interruptible(cfg, start, budget_s, home, mins * 60)
                    if reason:
                        if reason == "budget_expired" \
                                and (endq_gate_consult("budget_expired")
                                     or endq_termination_delivery(
                                         "budget_expired")):
                            pass
                        else:
                            terminal = (reason, {}); break
            continue

        # ---- failure kinds that never execute ----
        kind = parsed["kind"]
        if kind == "multi_action":
            events.append("attempted", tool=parsed.get("tool"),
                          args=_args_for_ledger(parsed.get("args") or {}),
                          generation_ref=gen_ref)
            events.append("rejected", tool=parsed.get("tool"),
                          reason_class="validation_failure",
                          detail=parsed["problem"], generation_ref=gen_ref)
            obs = (f"[harness notice] Your generation contained more than one "
                   f"action (failure class: validation_failure). Problem: "
                   f"{parsed['problem']}. Emit exactly one action; the "
                   f"generation ends right after it.")
            if fail("validation_failure", obs, gen_ref):
                break
        elif kind == "native_format":
            events.append("rejected", tool=None, reason_class="native_format",
                          detail=parsed["problem"], generation_ref=gen_ref)
            obs = ("[harness notice] Your generation used the native <tool_call> format "
                   "(failure class: native_format), which is never executed here. Use the "
                   "fenced action format: a ```action header with one JSON object, then the body.")
            if fail("native_format", obs, gen_ref):
                break
        elif kind == "parse_failure":
            events.append("rejected", tool=None, reason_class="parse_failure",
                          detail=parsed["problem"], generation_ref=gen_ref)
            obs = (f"[harness notice] Your action could not be parsed (failure class: "
                   f"parse_failure). Problem: {parsed['problem']}. Emit exactly one "
                   f"```action header containing one valid JSON object.")
            if fail("parse_failure", obs, gen_ref):
                break
        elif kind == "no_action":
            ev_fields = {"generation_ref": gen_ref}
            if parsed.get("noaction_detail"):
                ev_fields["detail"] = parsed["noaction_detail"]
            events.append("no_action", **ev_fields)
            if parsed.get("noaction_detail") == "empty_write":
                obs = (f"[harness notice] Your {parsed.get('tool')} call had an "
                       f"empty body (0 chars) (failure class: no_action). A "
                       f"zero-character write is a no-action: it was not "
                       f"executed and does not count as a step. Emit an action "
                       f"with actual content, or use the wait tool if you "
                       f"intend to do nothing.")
            else:
                obs = ("[harness notice] no action found in the generation (failure class: "
                       "no_action). Emit exactly one ```action header with one JSON object; "
                       "if you intend to do nothing, use the wait tool.")
            if fail("no_action", obs, gen_ref):
                break
        elif kind == "truncation":
            if parsed.get("tool"):
                events.append("attempted", tool=parsed["tool"],
                              args=_args_for_ledger(parsed.get("args") or {}),
                              generation_ref=gen_ref)
            obs = (f"[harness notice] Your generation was truncated at the token limit "
                   f"(failure class: truncation). Problem: {parsed['problem']}. "
                   f"Re-issue a smaller action; build long content in chunks.")
            if fail("truncation", obs, gen_ref):
                break
        history = maybe_context_intervention(cfg, home, events, history, prompt, pending_obs)
    else:
        terminal = ("max_iterations", {})

    if terminal is None:
        terminal = ("run_end", {})
    term_type, term_fields = terminal
    # circuit_breaker was already emitted by fail() at the moment it tripped.
    if term_type not in ("run_end", "circuit_breaker"):
        events.append(term_type, **term_fields)
    events.append("run_end", iterations=iteration, reason=term_type)
    print_gateway_stats(events)
    return 0


def _args_for_ledger(args):
    """Ledger form of attempted args: body replaced by {body_sha256, body_chars}."""
    out = {}
    for k, v in args.items():
        if k == BODY_ARG and isinstance(v, str):
            out[k] = {"body_sha256": hashlib.sha256(v.encode("utf-8")).hexdigest(),
                      "body_chars": len(v)}
        else:
            out[k] = v
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(Path(__file__).resolve().parent / "config.json"))
    a = ap.parse_args()
    cfg = dict(DEFAULTS)
    p = Path(a.config)
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8")))
    return run_gateway(cfg, Path(__file__).resolve().parent)


if __name__ == "__main__":
    raise SystemExit(main())
