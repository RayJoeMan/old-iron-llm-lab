#!/usr/bin/env python3
"""Step 2 context compiler (plan §4, persistence-harness v2).

Replaces v1 loop.build_context's concatenation with a deterministic,
log-derived projection:

- compile_context(home, cfg, tokenizer) compiles from six pinned inputs:
  (event log, memory/handover store snapshot, compiler version, config,
  tokenizer identity, action-format version). Every compile emits a
  `context_compiled` ledger event with the SHA-256 prompt hash, payload
  tokens, per-component token counts, threshold and ceiling.
- Labelled-hybrid continuity: every entry is tagged [loop] or [agent];
  agent content is carried as agent-authored content inside loop
  structure, never promoted. Provenance classes: operator /
  tool-observed / agent-hypothesis, origin tags web / local / operator,
  and `unlogged-origin` for store content with no logged payload.
- Transactional checkpoints: loop-declared skeleton, agent-staged parts,
  completeness checker, atomic promotion (temp + rename, then the
  `checkpoint_promoted` ledger event — the ONLY reset authorization),
  loop-written fallback after the retry allowance, fallback rate in stats.
- Payload-relative budgets: the restore payload is MEASURED by component;
  threshold = payload + work_allowance_tokens, by construction.
- Fact identity: a fact is (store path, anchor, content hash); revisions
  and mechanical use-detection (anchor citation or a verbatim span of
  >= FACT_SPAN_THRESHOLD_CHARS chars) emit `fact_event` records.
- Crash reconciliation: the ledger is authoritative; a promoted
  checkpoint file with no ledger `checkpoint_promoted` event is suspect,
  quarantined, and named in a `reconciliation` event.

Stdlib only. loop.py is not modified.
"""
import hashlib, json, math, os, re, urllib.request
from pathlib import Path

try:
    import loop
except ImportError:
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

COMPILER_VERSION = "compiler-2.1"
# Fact-use span threshold: a later action "uses" a fact when it cites the
# fact's anchor OR contains a verbatim span of the fact text at least this
# long. 40 chars: long enough that stock phrases ("the file was written")
# cannot trip it, short enough that one quoted sentence from a revised
# fact registers. Named here and in the Step 2 report, per plan §4.
FACT_SPAN_THRESHOLD_CHARS = 40

DEFAULTS = dict(loop.DEFAULTS)
DEFAULTS.update({
    "serve_window_tokens": 16384,
    # v3 (BUDGET.md Phase 0): depth_ceiling_tokens RETIRED as a
    # behavioural gate -- tombstone only. Readers checked (grep src3
    # *.py, Dec 28): compiler.py constitution_text / measure_restore_
    # payload / compile_context / maybe_intervention (all re-pointed
    # to the render budget below), gateway.py DEFAULTS + the fallback
    # branch of maybe_context_intervention (outside this lane's scope,
    # noted in the ACCT report), ledger.py regexes that parse the
    # phrase "depth ceiling N tokens" out of agent text (not a config
    # reader), test_compiler.py (asserts the retired 8000 / uses
    # depth_ceiling_tokens=1 as an intervention trigger -- superseded
    # by test_accounting.py). Intervention depth is DERIVED:
    # render_budget_tokens = serve_window_tokens - max_tokens.
    "render_budget_tokens": 14336,
    "live_history_token_budget": 4500,
    "loop_header_board_token_budget": 448,
    "framing_token_budget": 128,
    "residual_token_budget": 660,
    "per_result_token_budget": 1500,
    "tokenizer_method": "server-tokenize",
    "tokenizer_fallback": "offline-estimator-v2",
    "work_allowance_tokens": 4000,
    "restore_budget_fraction": 0.25,
    "tokenizer_tolerance_fraction": 0.10,
    "constitution_token_budget": 1600,
    "structured_state_token_budget": 2000,
    "memory_token_budget": 2000,
    "tool_results_token_budget": 2000,
    "archive_tail_token_budget": 1000,
    "checkpoint_retry_allowance": 2,
    "fact_span_threshold_chars": FACT_SPAN_THRESHOLD_CHARS,
    "tokenizer": "offline-estimator-v2",
    # G1 arm (iv) silent-checker configuration (fix (c), Dec 27):
    # checker runs + verdicts recorded, never injected. Default OFF.
    "ticket_checker_silent": False,
})


def merged_cfg(cfg):
    out = dict(DEFAULTS)
    if cfg:
        out.update(cfg)
    return out


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------- tokenizers ----------------

class Tokenizer:
    """Protocol: .identity (str) and .count(text) -> int."""
    identity = "tokenizer"
    def count(self, text):
        raise NotImplementedError


class OfflineEstimatorTokenizer(Tokenizer):
    """Deterministic offline estimator (desk phase). Honest identity:
    it is NOT the served model's tokenizer; it estimates by charging
    ceil(len/4) per word/punctuation run (min 1) plus ceil(len/8) per
    whitespace run."""
    identity = "offline-estimator-v1"
    def count(self, text):
        text = text or ""
        n = 0
        for m in re.finditer(r"\S+|\s+", text):
            tok = m.group(0)
            if tok.isspace():
                n += max(1, math.ceil(len(tok) / 8))
            else:
                n += max(1, math.ceil(len(tok) / 4))
        return n



class OfflineEstimatorTokenizerV2(Tokenizer):
    """Deterministic offline estimator, v2 (v2.1 delta D3, Dec 28, 2026).

    v1 priced text as ceil(len/4) per word run -- a prose model. The
    harness's real content is digit/punctuation-dense (CSV rows, JSON
    state, JSONL ledgers with hashes and timestamps), which BPE prices
    far higher per character; v1 undercounted the recorded arm (i)-B
    payload 7,111 vs the server's 16,521 (0.43x), which let over-window
    prompts pass the fit gate and mispriced every component budget.

    v2 is a linear model over maximal run classes: a run of
    [A-Za-z0-9] is priced per character at the digit rate if all
    digits, the alpha rate if all letters, the mixed rate otherwise
    (hash-like strings); whitespace runs and all other runs get their
    own rates. Rates were fit by non-negative least squares against
    the served model's /tokenize counts on a 31-item corpus of real
    G1 content (build_v21_corpus.py / fit_v21_estimator.py; corpus at
    ../../v21-corpus/corpus.jsonl; validation in
    test_v21_estimator.py). Still NOT the served model's tokenizer;
    its contract is that its counts track the server's within the
    validated tolerance and never materially undercount."""
    identity = "offline-estimator-v2"
    RATE_DIGIT = 1.079
    RATE_ALPHA = 0.2088
    RATE_MIXED = 0.9653
    RATE_SPACE = 0.1872
    RATE_OTHER = 0.6072
    _RUN_RE = re.compile(r"[A-Za-z0-9]+|\s+|[^\sA-Za-z0-9]+")

    def count(self, text):
        text = text or ""
        total = 0.0
        for m in self._RUN_RE.finditer(text):
            run = m.group(0)
            n = len(run)
            c0 = run[0]
            if c0.isspace():
                total += n * self.RATE_SPACE
            elif run.isdigit():
                total += n * self.RATE_DIGIT
            elif run.isalpha():
                total += n * self.RATE_ALPHA
            elif c0.isalnum():
                total += n * self.RATE_MIXED
            else:
                total += n * self.RATE_OTHER
        return int(math.ceil(total))


class Chars4Tokenizer(Tokenizer):
    """Last resort: chars/4 with the ~1.7x correction (Step 0's Dec 26
    measurement on JSON-dense histories). The correction is PRINTED
    wherever the figure is used — see usage_string()."""
    identity = "chars4-corrected-1.7"
    CORRECTION = 1.7
    def raw_chars4(self, text):
        return math.ceil(len(text or "") / 4)
    def count(self, text):
        return math.ceil(self.raw_chars4(text) * self.CORRECTION)
    def usage_string(self, text):
        return (f"{self.count(text)} tokens [chars/4 x1.7 correction applied: "
                f"raw chars/4 = {self.raw_chars4(text)}, correction factor 1.7]")


class ServerTokenizer(Tokenizer):
    """Client for the pin's /tokenize endpoint. UNEXERCISED against the
    real server in this desk phase (exercised only in a later box phase);
    unit-tested against a stub HTTP handler in test_compiler.py."""
    exercised_on_real_server = False
    def __init__(self, base_url, timeout=30):
        self.base_url = str(base_url).rstrip("/")
        if self.base_url.endswith("/v1"):
            self.base_url = self.base_url[:-len("/v1")]
        self.timeout = timeout
        self.identity = f"server-tokenize:{self.base_url}"
    def count(self, text):
        req = urllib.request.Request(
            self.base_url + "/tokenize",
            data=json.dumps({"content": text or "", "add_special": False}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        if isinstance(data.get("tokens"), list):
            return len(data["tokens"])
        for key in ("count", "n_tokens", "token_count"):
            if isinstance(data.get(key), int):
                return data[key]
        raise ValueError(f"unrecognized /tokenize response shape: {sorted(data)}")


def get_tokenizer(cfg):
    cfg = merged_cfg(cfg)
    kind = str(cfg.get("tokenizer", "offline-estimator-v2"))
    if kind.startswith("server"):
        return ServerTokenizer(cfg.get("server_url", "http://127.0.0.1:8080"))
    if kind.startswith("chars4"):
        return Chars4Tokenizer()
    if kind == "offline-estimator-v1":
        return OfflineEstimatorTokenizer()
    return OfflineEstimatorTokenizerV2()


def compare_tokenizer_counts(server_tok, local_tok, text, cfg, ledger=None):
    """If server and local counts disagree beyond config tolerance, the
    SERVER number governs and the disagreement is a ledger event."""
    cfg = merged_cfg(cfg)
    s = server_tok.count(text)
    l = local_tok.count(text)
    tol = float(cfg.get("tokenizer_tolerance_fraction", 0.10))
    denom = max(1, s)
    if abs(s - l) / denom > tol:
        if ledger is not None:
            ledger.append("tokenizer_disagreement", server_tokens=s, local_tokens=l,
                          server_identity=server_tok.identity,
                          local_identity=local_tok.identity, tolerance=tol)
        return s, True
    return s, False


# ---------------- store snapshot + facts ----------------

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def snapshot_store(home):
    """{relpath: text} for memory/**/*.md plus handover.md, sorted keys."""
    home = Path(home)
    out = {}
    mem = home / "memory"
    if mem.exists():
        for p in sorted(mem.rglob("*.md")):
            out[f"memory/{p.relative_to(mem)}"] = p.read_text(encoding="utf-8", errors="replace")
    hov = home / "handover.md"
    if hov.exists():
        out["handover.md"] = hov.read_text(encoding="utf-8", errors="replace")
    return out


def split_sections(path, text):
    """Split a store file into (anchor, content) sections at headings.
    Content before the first heading has anchor '(top)'."""
    sections = []
    anchor, buf = "(top)", []
    def flush():
        content = "\n".join(buf).strip("\n")
        if content.strip():
            sections.append((anchor, content))
    for line in (text or "").splitlines():
        m = _HEADING_RE.match(line)
        if m:
            flush()
            anchor, buf = m.group(2), [line]
        else:
            buf.append(line)
    flush()
    return [(a, c) for a, c in sections]


def logged_payload_hashes(events):
    """SHA-256 of every string payload the ledger carries, plus any
    explicit body_sha256 in attempted args. Store content whose hash is
    absent here arrived by an unlogged path."""
    hashes = set()
    def walk(v):
        if isinstance(v, str):
            hashes.add(sha256_text(v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    for ev in events or []:
        walk(ev)
        args = ev.get("args") or {}
        if isinstance(args, dict):
            for v in args.values():
                if isinstance(v, dict) and v.get("body_sha256"):
                    hashes.add(v["body_sha256"])
    return hashes


def fact_id_str(fact_id):
    path, anchor, h = fact_id
    return f"{path}|{anchor}|{h}"


def scan_facts(home, events):
    """Facts in the current store snapshot. A fact = (path, anchor,
    content hash). Provenance: operator only when a ledger operator
    event carries the payload; logged agent content is agent-hypothesis;
    content with NO logged payload is unlogged-origin. Nothing below
    operator is ever promoted to fact (non-promotion rule)."""
    store = snapshot_store(home)
    logged = logged_payload_hashes(events)
    operator_hashes = set()
    for ev in events or []:
        if ev.get("type") in ("operator_note", "operator_fact", "pinned_fact"):
            def walk(v):
                if isinstance(v, str):
                    operator_hashes.add(sha256_text(v))
                elif isinstance(v, dict):
                    for x in v.values(): walk(x)
                elif isinstance(v, list):
                    for x in v: walk(x)
            walk(ev)
    facts = []
    for path in sorted(store):
        for anchor, content in split_sections(path, store[path]):
            h = sha256_text(content)
            fid = (path, anchor, h)
            if h in operator_hashes:
                provenance = "operator"
            elif h in logged:
                provenance = "agent-hypothesis"
            else:
                provenance = "unlogged-origin"
            facts.append({"fact_id": list(fid), "fact_id_str": fact_id_str(fid),
                          "path": path, "anchor": anchor, "content": content,
                          "content_hash": h, "provenance": provenance})
    return facts


def quarantined_fact_ids(events):
    out = set()
    for ev in events or []:
        if ev.get("type") == "quarantine" and ev.get("fact_id"):
            fid = ev["fact_id"]
            out.add(fid if isinstance(fid, str) else fact_id_str(tuple(fid)))
    return out


def quarantine_fact(home, cfg, ledger, fact_id, reason):
    fid = fact_id if isinstance(fact_id, str) else fact_id_str(tuple(fact_id))
    return ledger.append("quarantine", fact_id=fid, reason=reason)


def detect_fact_events(prev_facts, new_facts, later_actions, cfg=None):
    """Mechanical created/revised/used detection between two fact sets.
    - created: (path, anchor) present only in new_facts.
    - revised: (path, anchor) in both, content hash changed.
    - used: a later action's text cites the anchor OR contains a verbatim
      span of the (revised) fact text >= fact_span_threshold_chars.
    Returns fact_event field dicts (the caller appends them)."""
    cfg = merged_cfg(cfg)
    span = int(cfg.get("fact_span_threshold_chars", FACT_SPAN_THRESHOLD_CHARS))
    prev = {(f["path"], f["anchor"]): f for f in prev_facts}
    out = []
    action_texts = [a if isinstance(a, str) else json.dumps(a, ensure_ascii=False, default=str)
                    for a in (later_actions or [])]
    for f in new_facts:
        key = (f["path"], f["anchor"])
        if key not in prev:
            kind = "created"
        elif prev[key]["content_hash"] != f["content_hash"]:
            kind = "revised"
        else:
            kind = None
        if kind:
            out.append({"fact_id": f["fact_id"], "kind": kind,
                        "provenance": f["provenance"]})
        # use detection applies to every current fact, revised or not
        used = False
        for text in action_texts:
            if f["anchor"] not in ("(top)",) and f["anchor"] in text:
                used = True; break
            content = f["content"]
            for i in range(0, max(0, len(content) - span + 1)):
                if content[i:i + span] in text:
                    used = True; break
            if used:
                break
        if used:
            out.append({"fact_id": f["fact_id"], "kind": "used",
                        "provenance": f["provenance"]})
    return out


def contains_verbatim_span(text, haystack, span):
    if not text or not haystack or len(text) < span:
        return False
    return any(text[i:i + span] in haystack for i in range(len(text) - span + 1))


# ---------------- structured state (loop-owned) ----------------

TOOL_ORIGIN = {"web_fetch": "web", "web_search": "web"}


def structured_state(events):
    """Loop-owned structured state derived from the ledger: calls
    executed, files + checkers, ticket status, sent-letter ledger,
    deliverable status (whichever the ledger carries)."""
    st = {"calls_executed": [], "files": {}, "tickets": {}, "sent_letters": [],
          "deliverables": {}, "inbox": {}, "outcome_unknown": []}
    for ev in events or []:
        t = ev.get("type")
        if t == "inbox_submitted":
            st["inbox"][ev.get("instruction_id")] = "pending"
        elif t == "inbox_delivered":
            if ev.get("instruction_id") in st["inbox"]:
                st["inbox"][ev.get("instruction_id")] = "delivered"
        elif t == "inbox_acknowledged":
            if ev.get("instruction_id") in st["inbox"]:
                st["inbox"][ev.get("instruction_id")] = "acknowledged"
        elif t == "inbox_satisfied":
            st["inbox"][ev.get("instruction_id")] = "satisfied"
        elif t == "inbox_escalated":
            if ev.get("instruction_id") in st["inbox"]:
                st["inbox"][ev.get("instruction_id")] = "escalated"
        if t == "outcome_unknown":
            st["outcome_unknown"].append(
                {"intent_ref": ev.get("intent_ref"), "tool": ev.get("tool"),
                 "idempotency_class": ev.get("idempotency_class")})
        if t == "executed":
            st["calls_executed"].append(ev.get("tool"))
            args_tool = ev.get("tool")
            if args_tool in ("write_file", "memory_write", "append_file", "patch_file"):
                st["files"].setdefault(ev.get("result_ref", ""), args_tool)
        elif t == "ticket_event":
            st["tickets"][ev.get("ticket_id")] = ev.get("state")
        elif t == "result" and ev.get("tool") in ("write_file", "memory_write"):
            st["files"][ev.get("result_ref", "")] = ev.get("tool")
        elif t == "sent_letter":
            st["sent_letters"].append(ev.get("letter_id") or ev.get("ref"))
        elif t == "deliverable_status":
            st["deliverables"][ev.get("name")] = ev.get("status")
    st["calls_executed_count"] = len(st["calls_executed"])
    return st


# ---------------- segment builders ----------------

def _gateway_specs(degraded=False):
    try:
        import gateway
        return gateway.DEGRADED_FORMAT_SPEC if degraded else gateway.ACTION_FORMAT_SPEC
    except Exception:
        return "ACTION FORMAT: emit exactly one fenced ```action header per turn."


def constitution_text(home, cfg, events, degraded=False):
    home = Path(home)
    opening_path = home / cfg.get("opening_prompt_file", "OPENING_PROMPT.md")
    opening = (opening_path.read_text(encoding="utf-8") if opening_path.exists()
               else "There is no assigned task. What you do is yours to decide.")
    parts = ["[loop] CONSTITUTION (compiler %s, action_format: %s)" %
             (COMPILER_VERSION, cfg.get("action_format", "1")),
             opening, _gateway_specs(degraded)]
    _rb = int(cfg.get("render_budget_tokens",
                      int(cfg["serve_window_tokens"]) - int(cfg.get("max_tokens", 2048))))
    parts.append("[loop] BUDGET (generated from live config): render budget "
                 f"{_rb} tokens; "
                 f"serve window {int(cfg['serve_window_tokens'])} tokens; "
                 f"work allowance {int(cfg['work_allowance_tokens'])} tokens; "
                 f"wall-clock budget {float(cfg.get('wall_clock_budget_hours', 6)):g} hours; "
                 f"episode limit {int(cfg.get('episode_limit', cfg.get('max_consecutive_failures', 6)))}; "
                 f"body cap {int(cfg.get('body_cap_chars', 4800))} chars.")
    for ev in events or []:
        if ev.get("type") in ("operator_note", "operator_fact", "pinned_fact"):
            parts.append(f"[loop] OPERATOR (provenance=operator): {ev.get('text', '')}")
    return "\n\n".join(parts)


def memory_projection(home, cfg, tokenizer, events):
    """Memory under its token sub-budget: pinned first, then newest.
    Returns (text, included_facts, omitted_fact_id_strs). Quarantined
    facts never render. Every section carries [agent] + provenance."""
    cfg = merged_cfg(cfg)
    budget = int(cfg["memory_token_budget"])
    facts = scan_facts(home, events)
    quar = quarantined_fact_ids(events)
    home_p = Path(home)
    def sort_key(f):
        p = home_p / f["path"]
        pinned = 0
        try:
            first = (home_p / f["path"]).read_text(encoding="utf-8", errors="replace")[:64]
            pinned = 0 if ("pinned" in f["path"] or "<!-- pinned -->" in first) else 1
            mtime = p.stat().st_mtime if p.exists() else 0
        except Exception:
            mtime = 0
        return (pinned, -mtime, f["path"], f["anchor"])
    facts_sorted = sorted(facts, key=sort_key)
    lines, included, omitted = [], [], []
    used = 0
    for f in facts_sorted:
        if f["fact_id_str"] in quar:
            omitted.append(f["fact_id_str"]); continue
        block = (f"[agent] {f['path']} anchor={f['anchor']} "
                 f"provenance={f['provenance']}\n{f['content']}")
        n = tokenizer.count(block)
        if used + n > budget and included:
            omitted.append(f["fact_id_str"]); continue
        lines.append(block); included.append(f); used += n
    return "\n\n".join(lines), included, omitted


def history_segments(events, include_ticket_events=True):
    """Per-event immutable segments, in ledger order (append-stable:
    a later event only ever appends segments). Returns list of
    (component, text). include_ticket_events=False (the
    ticket_checker_silent configuration, G1 arm (iv)) suppresses the
    ticket_event segments: the verdicts stay in the ledger (recorded)
    but never render into a compiled context (never injected)."""
    segs = []
    for ev in events or []:
        t = ev.get("type")
        if t == "executed":
            segs.append(("structured_state",
                         f"[loop] executed tool={ev.get('tool')} result_ref={ev.get('result_ref')}"))
        elif t == "result":
            origin = TOOL_ORIGIN.get(ev.get("tool"), "local")
            segs.append(("tool_results",
                         f"[loop] result tool={ev.get('tool')} origin={origin} "
                         f"provenance=tool-observed: {ev.get('text', '')}"))
        elif t == "observation":
            segs.append(("structured_state",
                         f"[loop] observation class={ev.get('class')}: {ev.get('text', '')}"))
        elif t == "operator_note":
            segs.append(("structured_state",
                         f"[loop] operator note (provenance=operator): {ev.get('text', '')}"))
        elif t == "checkpoint_promoted":
            segs.append(("structured_state",
                         f"[loop] checkpoint promoted: {ev.get('checkpoint_id')}"))
        elif t == "ticket_event":
            if include_ticket_events:
                segs.append(("structured_state",
                             f"[loop] ticket {ev.get('ticket_id')} state={ev.get('state')} "
                             f"checker={json.dumps(ev.get('checker_result'), ensure_ascii=False, sort_keys=True, default=str)}"))
        elif t == "outcome_unknown":
            segs.append(("structured_state",
                         f"[loop] outcome_unknown: intent {ev.get('intent_ref')} "
                         f"(tool={ev.get('tool')}, idempotency_class="
                         f"{ev.get('idempotency_class')}) was dispatched before a "
                         f"crash/interruption and its result was never recorded — "
                         f"it may or may not have taken effect. Do not blindly "
                         f"repeat it; verify its effect first."))
        elif t == "attempted":
            tool = ev.get("tool")
            segs.append(("structured_state",
                         f"[agent] attempted tool={tool} args={json.dumps(ev.get('args', {}), ensure_ascii=False, sort_keys=True, default=str)}"))
    return segs


def archive_tail_text(events, cfg, tokenizer):
    """Archive tail under a named TOKEN sub-budget (not v1's 50-record
    constant): most recent records, oldest dropped first."""
    budget = int(merged_cfg(cfg)["archive_tail_token_budget"])
    lines = []
    for ev in reversed(events or []):
        line = json.dumps({k: ev.get(k) for k in ("type", "tool", "checkpoint_id") if k in ev},
                          ensure_ascii=False, sort_keys=True)
        lines.append(line)
        if tokenizer.count("\n".join(lines)) > budget:
            lines.pop()
            break
    lines.reverse()
    return "\n".join(lines)


# ---------------- payload measurement + fit ----------------

class PayloadError(ValueError):
    pass


def measure_restore_payload(home, cfg, tokenizer, events=None, ledger=None):
    """Measure the restore payload BY COMPONENT at run start.
    threshold = payload + work_allowance_tokens, by construction.
    A config whose payload leaves no work allowance (payload + allowance
    exceeds the serve window, or the payload alone exceeds the restore
    budget) is rejected before launch with a clear error."""
    cfg = merged_cfg(cfg)
    tokenizer = tokenizer or get_tokenizer(cfg)
    if events is None:
        events = (ledger or EventLedger(cfg, home)).read_all()
    constitution = constitution_text(home, cfg, events)
    state = structured_state(events)
    state_text = "[loop] STRUCTURED STATE\n" + json.dumps(state, ensure_ascii=False, sort_keys=True, default=str)
    mem_text, _inc, omitted = memory_projection(home, cfg, tokenizer, events)
    tool_text = "\n".join(txt for comp, txt in history_segments(events) if comp == "tool_results")
    # tool results carried in the restore payload are sub-budgeted; trim oldest first
    tb = int(cfg["tool_results_token_budget"])
    tool_lines = tool_text.split("\n") if tool_text else []
    while tool_lines and tokenizer.count("\n".join(tool_lines)) > tb:
        tool_lines.pop(0)
    tool_text = "\n".join(tool_lines)
    tail_text = archive_tail_text(events, cfg, tokenizer)
    components = {
        "constitution": tokenizer.count(constitution),
        "structured_state": tokenizer.count(state_text),
        "memory": tokenizer.count(mem_text),
        "tool_results": tokenizer.count(tool_text),
        "archive_tail": tokenizer.count(tail_text),
    }
    payload = sum(components.values())
    allowance = int(cfg["work_allowance_tokens"])
    threshold = payload + allowance  # by construction, never eyeballed
    window = int(cfg["serve_window_tokens"])
    restore_budget = int(window * float(cfg["restore_budget_fraction"]))
    if allowance <= 0:
        raise PayloadError("work_allowance_tokens must be > 0")
    if payload + allowance > window:
        raise PayloadError(
            f"restore payload {payload} tokens + work allowance {allowance} "
            f"exceeds serve window {window}: no work allowance remains; "
            f"rejecting before launch")
    return {"components": components, "payload_tokens": payload,
            "threshold": threshold, "work_allowance_tokens": allowance,
            "restore_budget_tokens": restore_budget,
            "restore_over_budget": payload > restore_budget,
            "ceiling": int(cfg.get("render_budget_tokens",
                                   window - int(cfg.get("max_tokens", 2048)))),
            "render_budget_tokens": int(cfg.get("render_budget_tokens",
                                                window - int(cfg.get("max_tokens", 2048)))),
            "serve_window_tokens": window, "memory_omitted": omitted}


def assert_fit(rendered_tokens, cfg):
    """Fit test on the rendered request: rendered prompt tokens +
    reserved output (max_tokens) must fit under the serve window."""
    cfg = merged_cfg(cfg)
    total = int(rendered_tokens) + int(cfg.get("max_tokens", 2048))
    _eff_rb = min(int(cfg.get("render_budget_tokens", 14336)),
                  int(cfg["serve_window_tokens"]) - int(cfg.get("max_tokens", 2048)))
    if int(rendered_tokens) > _eff_rb:
        raise PayloadError(
            f"rendered prompt {rendered_tokens} exceeds render budget "
            f"{_eff_rb} (serve window "
            f"{cfg['serve_window_tokens']} - reserved output "
            f"{cfg.get('max_tokens', 2048)}): does not fit")
    if total > int(cfg["serve_window_tokens"]):
        raise PayloadError(
            f"rendered prompt {rendered_tokens} + reserved output "
            f"{cfg.get('max_tokens', 2048)} = {total} > serve window "
            f"{cfg['serve_window_tokens']}: does not fit")
    return total


# ---------------- the compiler ----------------

class CompiledContext:
    def __init__(self, text, prompt_hash, payload_tokens, components, threshold, ceiling, segments):
        self.text = text
        self.prompt_hash = prompt_hash
        self.payload_tokens = payload_tokens
        self.components = components
        self.threshold = threshold
        self.ceiling = ceiling
        self.segments = segments
    def __str__(self):
        return self.text


def build_archive_tail_segments(events, cfg, tokenizer, tail_records=None,
                                exclude_contents=None):
    """Live archive tail as accounted segments (v3 fix): one segment
    per record line, newest-first selection under
    archive_tail_token_budget, chronological in the output. The tail
    is INSIDE the compiled render (previously appended after compile
    and hard-coded to 0 in the accounting)."""
    cfg = merged_cfg(cfg)
    tail_n = int(cfg.get("archive_tail_records", 50)) if tail_records is None else int(tail_records)
    tail = (events or [])[-tail_n:] if tail_n else []
    if not tail:
        return []
    budget = int(cfg.get("archive_tail_token_budget", 1000))
    lines, total = [], 0
    for r in reversed(tail):
        line = json.dumps(r, ensure_ascii=False, default=str)[:500]
        if exclude_contents and any(c and c in line for c in exclude_contents):
            continue  # quarantined content never renders, tail included
        n = tokenizer.count(line)
        if lines and total + n > budget:
            break
        lines.append(line); total += n
    lines.reverse()
    out = []
    for i, line in enumerate(lines):
        prefix = "[loop] ARCHIVE TAIL\n" if i == 0 else ""
        out.append(("archive_tail", prefix + line))
    return out


def compile_context(home, cfg, tokenizer=None, events=None, ledger=None,
                    degraded=False, emit=True, tail_records=None,
                    include_archive_tail=False, prefix_text=None):
    """Compile context from the six pinned inputs. Deterministic: the
    same (events, store snapshot, COMPILER_VERSION, cfg, tokenizer
    identity, action-format version) produce byte-identical text.
    Append-stable between resets: history segments are per-event and
    immutable, so later events only append segments.
    Emits `context_compiled` (and budget/fact events) when a ledger is
    available and emit=True; the output is computed from the SNAPSHOT
    passed in / read before any emission."""
    cfg = merged_cfg(cfg)
    home = Path(home)
    tokenizer = tokenizer or get_tokenizer(cfg)
    if events is None:
        ledger = ledger or EventLedger(cfg, home)
        events = ledger.read_all()
    store_before = snapshot_store(home)

    constitution = constitution_text(home, cfg, events, degraded=degraded)
    mem_text, _inc, omitted = memory_projection(home, cfg, tokenizer, events)
    segs = history_segments(
        events, include_ticket_events=not cfg.get("ticket_checker_silent"))
    # Quarantined content does not render — anywhere: a quarantined fact's
    # text is also suppressed from history segments (e.g. the result event
    # that originally carried it into the ledger).
    quar = quarantined_fact_ids(events)
    quar_contents = []
    if quar:
        quar_contents = [f["content"] for f in scan_facts(home, events)
                         if f["fact_id_str"] in quar and f["content"]]
        if quar_contents:
            segs = [s for s in segs
                    if not any(c in s[1] for c in quar_contents)]
    # Step 3: pending operator instructions render in the [loop]
    # structured-state segment. The inbox module owns the state
    # machine; the compiler renders what the ledger says is pending.
    # Computed once, here: the pending text counts against the
    # structured_state sub-budget below, but the segment itself is
    # operator surface and is never trimmed.
    pending_text = None
    try:
        import inbox as _inbox
        _pending = _inbox.pending_from_events(events)
        if _pending:
            pending_text = _inbox.render_pending_text(_pending)
    except Exception:
        pending_text = None
    # component sub-budgets, trimmed BY RULE: oldest tool results first,
    # then archive-tail depth; trims are ledger events, never silent.
    trimmed_events = []
    tool_idx = [i for i, (c, _t) in enumerate(segs) if c == "tool_results"]
    tool_total = sum(tokenizer.count(segs[i][1]) for i in tool_idx)
    drop = set()
    for i in tool_idx:  # oldest first
        if tool_total <= int(cfg["tool_results_token_budget"]):
            break
        tool_total -= tokenizer.count(segs[i][1]); drop.add(i)
    if drop:
        trimmed_events.append(("component_over_budget",
                               {"component": "tool_results", "dropped_oldest": len(drop)}))
        segs = [s for i, s in enumerate(segs) if i not in drop]
    # structured_state sub-budget (fix (a), G1 re-run lane, Dec 27): the
    # per-event history segments tagged structured_state get the SAME
    # trim discipline as tool_results — oldest dropped first until the
    # component (history segments + the pending segment above) is at or
    # under structured_state_token_budget. Before this fix the budget
    # was configured but never enforced on this component: in G1 arm (i)
    # attempt 1 it rendered 14,104/16,011 tokens against the 2,000-token
    # budget, the payload crossed the 16,384-token serve window, and
    # the arm died on a server_http_400 streak to the circuit breaker.
    ss_budget = int(cfg["structured_state_token_budget"])
    ss_idx = [i for i, (c, _t) in enumerate(segs) if c == "structured_state"]
    ss_total = sum(tokenizer.count(segs[i][1]) for i in ss_idx)
    if pending_text:
        ss_total += tokenizer.count(pending_text)
    ss_drop = set()
    for i in ss_idx:  # oldest first
        if ss_total <= ss_budget:
            break
        ss_total -= tokenizer.count(segs[i][1]); ss_drop.add(i)
    if ss_drop:
        trimmed_events.append(("component_over_budget",
                               {"component": "structured_state",
                                "dropped_oldest": len(ss_drop)}))
        segs = [s for i, s in enumerate(segs) if i not in ss_drop]
    # v3 (BUDGET.md section 3c): the pending-inbox segment loses its
    # never-trim exemption -- it counts inside structured_state and is
    # slimmed (oldest pending lines first, ledger-logged via the same
    # component_over_budget event) when it alone pushes the component
    # over budget.
    if pending_text:
        ss_now = sum(tokenizer.count(t) for c, t in segs if c == "structured_state") \
            + tokenizer.count(pending_text)
        if ss_now > ss_budget:
            lines = pending_text.split("\n")
            dropped_pending = 0
            while lines and ss_now > ss_budget:
                ss_now -= tokenizer.count(lines.pop(0)); dropped_pending += 1
            pending_text = "\n".join(lines) if lines else None
            if dropped_pending:
                trimmed_events.append(("component_over_budget",
                                       {"component": "structured_state",
                                        "dropped_oldest": 0,
                                        "dropped_pending_lines": dropped_pending}))

    segments = [("constitution", "[loop] CONTEXT (compiler %s, tokenizer %s, action_format %s)\n"
                 % (COMPILER_VERSION, tokenizer.identity, cfg.get("action_format", "1")) + constitution)]
    if prefix_text:
        # v3 integration: the gateway's [loop] header + board block is a
        # budgeted, accounted segment (loop_header_board, 448) at the
        # head of the render -- never an unaccounted prepend.
        segments.insert(0, ("loop_header_board", prefix_text))
    if mem_text:
        segments.append(("memory", mem_text))
    if pending_text:
        segments.append(("structured_state", pending_text))
    segments.extend(segs)
    # v3: the archive tail renders INSIDE the compiled, accounted text
    # on the gateway/system path (compile_system_text opts in). Direct
    # compile_context calls keep their append-stable segment contract:
    # the tail is a sliding window over the newest events, so it is
    # not append-stable and is only added where it was previously
    # appended (the system text).
    if include_archive_tail:
        segments.extend(build_archive_tail_segments(
            events, cfg, tokenizer, tail_records=tail_records,
            exclude_contents=quar_contents))
    # v3 exact accounting: components are offset slices of the final
    # rendered string, counted by the same tokenizer over that string
    # (accounting.SegmentedRender). An unbudgeted component is a
    # compile error; the constitution is a HARD cap (desk/build error,
    # never a runtime trim).
    import accounting as _acct
    _acct.validate_budget_stack(cfg)
    _render = _acct.SegmentedRender(
        [_acct.Segment(comp, txt, kind=("pending" if txt is pending_text and comp == "structured_state" else ""))
         for comp, txt in segments])
    text, _acc = _render.account(tokenizer, cfg)
    components = dict(_acc.components)
    components["framing"] = _acc.framing_tokens
    payload = _acc.whole_tokens
    if components.get("constitution", 0) > int(cfg["constitution_token_budget"]):
        raise PayloadError(
            f"constitution {components['constitution']} tokens exceeds its "
            f"hard cap {cfg['constitution_token_budget']}: desk/build error, "
            f"not a runtime trim")
    # v3 overflow, decoupled from checkpointing: slim in place (tail ->
    # tool_results -> history -> structured_state -> memory) and
    # re-count; no checkpoint/intervention fires here.
    slim_events = []
    if payload > int(cfg.get("render_budget_tokens", 14336)):
        _fits, slim_events, _acc2 = _acct.slim_to_budget(
            _render, tokenizer, cfg, budget=int(cfg["render_budget_tokens"]))
        if slim_events:
            segments = [(sg.component, sg.text) for sg in _render.segments]
            text, _acc = _render.account(tokenizer, cfg)
            components = dict(_acc.components); components["framing"] = _acc.framing_tokens
            payload = _acc.whole_tokens
    threshold = measure_threshold(cfg, payload)
    prompt_hash = sha256_text(text)
    _ceiling = int(cfg.get("render_budget_tokens",
                           int(cfg["serve_window_tokens"]) - int(cfg.get("max_tokens", 2048))))
    if emit and ledger is not None:
        for etype, fields in trimmed_events:
            ledger.append(etype, **fields)
        for ev in slim_events:
            ledger.append("render_slimmed", step=ev.get("step"),
                          tokens_recovered=ev.get("tokens_recovered"),
                          whole_tokens=ev.get("whole_tokens"))
        if omitted:
            ledger.append("memory_omitted", omitted=omitted,
                          reason="memory_token_budget")
        ledger.append("context_compiled", prompt_hash=prompt_hash,
                      payload_tokens=payload, whole_tokens=payload,
                      components=components, residual=_acc.residual,
                      tolerance=_acc.tolerance,
                      render_budget=_ceiling,
                      tokenizer=tokenizer.identity, compiler_version=COMPILER_VERSION,
                      action_format=str(cfg.get("action_format", "1")))
    return CompiledContext(text, prompt_hash, payload, components, threshold,
                           _ceiling, segments)


def measure_threshold(cfg, payload_tokens):
    return int(payload_tokens) + int(merged_cfg(cfg)["work_allowance_tokens"])


def compile_system_text(home, cfg, events_ledger, degraded=False, tail_records=None, prefix_text=None):
    """Gateway-facing system text: constitution + memory projection +
    handover (as [agent] content) + archive tail, via the compiler.
    Used by gateway.build_system when the compiler is available."""
    cfg = merged_cfg(cfg)
    home = Path(home)
    tokenizer = get_tokenizer(cfg)
    events = events_ledger.read_all() if events_ledger is not None else []
    # v3: the archive tail is built and accounted INSIDE
    # compile_context (build_archive_tail_segments); it is no longer
    # appended here after compilation (that was the archive_tail: 0
    # accounting defect, BUDGET.md section 1 #6).
    compiled = compile_context(home, cfg, tokenizer, events=events,
                                 ledger=events_ledger, degraded=degraded, emit=True,
                                 tail_records=tail_records,
                                 include_archive_tail=True, prefix_text=prefix_text)
    return compiled.text


# ---------------- checkpoints ----------------

def _ckpt_dir(home):
    d = Path(home) / "checkpoints"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _next_ckpt_id(events):
    n = sum(1 for ev in events if ev.get("type") == "checkpoint_staged") + 1
    return f"ckpt-{n}"


def request_checkpoint(home, cfg, ledger, parts, reason=""):
    """Loop issues the skeleton: declared part list with an ID sequence
    (part-1..part-N). Emits checkpoint_staged. `parts` = list of names."""
    cfg = merged_cfg(cfg)
    events = ledger.read_all()
    cid = _next_ckpt_id(events)
    declared = [{"id": f"part-{i + 1}", "name": name} for i, name in enumerate(parts)]
    staging = _ckpt_dir(home) / "staging" / cid
    (staging / "parts").mkdir(parents=True, exist_ok=True)
    (staging / "skeleton.json").write_text(json.dumps(
        {"checkpoint_id": cid, "parts": declared, "reason": reason}, indent=1), encoding="utf-8")
    ledger.append("checkpoint_staged", checkpoint_id=cid,
                  parts_expected=[p["id"] for p in declared])
    return cid


def stage_part(home, checkpoint_id, part_id, content):
    """Agent stages a part as an ordinary write into the staging area."""
    pdir = _ckpt_dir(home) / "staging" / checkpoint_id / "parts"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / f"{part_id}.md").write_text(content, encoding="utf-8")


def verify_checkpoint(home, checkpoint_id):
    """Checker: declared parts present + ID sequence intact (part-1..N
    with no gaps) + every part non-empty. For undeclared content:
    staged-and-non-empty only. Returns (ok, missing_parts)."""
    staging = _ckpt_dir(home) / "staging" / checkpoint_id
    skel_path = staging / "skeleton.json"
    if not skel_path.exists():
        return False, ["skeleton"]
    skel = json.loads(skel_path.read_text(encoding="utf-8"))
    declared = skel.get("parts") or []
    expected_ids = [p["id"] for p in declared]
    # ID sequence: must be exactly part-1..part-N in order
    if expected_ids != [f"part-{i + 1}" for i in range(len(expected_ids))]:
        return False, ["id-sequence"]
    missing = []
    pdir = staging / "parts"
    for pid in expected_ids:
        f = pdir / f"{pid}.md"
        if not f.exists() or not f.read_text(encoding="utf-8", errors="replace").strip():
            missing.append(pid)
    if not declared:  # undeclared: staged-and-non-empty only
        staged = list(pdir.glob("*.md")) if pdir.exists() else []
        if not staged or any(not f.read_text(encoding="utf-8", errors="replace").strip() for f in staged):
            missing.append("undeclared-content")
    return (not missing), missing


def _promote_file(home, checkpoint_id, payload, crash_hook=None):
    """Atomic promotion write: temp file + os.replace into the promoted
    store. The ledger event is appended by the caller AFTER this returns
    (the two-store gap reconcile() exists for). crash_hook(point) is a
    test seam: raising simulates a kill at that point."""
    promoted = _ckpt_dir(home) / "promoted"
    promoted.mkdir(parents=True, exist_ok=True)
    tmp = promoted / f".{checkpoint_id}.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    if crash_hook:
        crash_hook("after_temp_write")
    os.replace(tmp, promoted / f"{checkpoint_id}.json")
    if crash_hook:
        crash_hook("after_rename_before_ledger")


def promote_checkpoint(home, cfg, ledger, checkpoint_id, crash_hook=None):
    """Verify, then atomically promote, then emit checkpoint_promoted —
    the ONLY event that authorizes a context reset. A failed/incomplete
    checkpoint never replaces the last good one. Returns True on success."""
    ok, missing = verify_checkpoint(home, checkpoint_id)
    ledger.append("checkpoint_verified", checkpoint_id=checkpoint_id,
                  ok=ok, missing_parts=missing)
    if not ok:
        return False
    staging = _ckpt_dir(home) / "staging" / checkpoint_id
    skel = json.loads((staging / "skeleton.json").read_text(encoding="utf-8"))
    parts = {}
    for p in skel.get("parts") or []:
        f = staging / "parts" / f"{p['id']}.md"
        parts[p["id"]] = f.read_text(encoding="utf-8", errors="replace")
    if not skel.get("parts"):
        pdir = staging / "parts"
        for f in sorted(pdir.glob("*.md")):
            parts[f.stem] = f.read_text(encoding="utf-8", errors="replace")
    payload = {"checkpoint_id": checkpoint_id, "parts": parts,
               "skeleton": skel.get("parts") or [], "author": "agent"}
    _promote_file(home, checkpoint_id, payload, crash_hook=crash_hook)
    ledger.append("checkpoint_promoted", checkpoint_id=checkpoint_id)
    return True


def promote_fallback_checkpoint(home, cfg, ledger, reason):
    """Loop-written structural checkpoint ([loop]) promoted when the
    agent fails within the retry allowance. Emits checkpoint_fallback +
    checkpoint_promoted."""
    cfg = merged_cfg(cfg)
    cid = request_checkpoint(home, cfg, ledger, ["structural-state"], reason=reason)
    state = structured_state(ledger.read_all())
    stage_part(home, cid, "part-1",
               "[loop] structural checkpoint (loop-written fallback)\n" +
               json.dumps(state, ensure_ascii=False, sort_keys=True, default=str))
    ok, missing = verify_checkpoint(home, cid)
    ledger.append("checkpoint_verified", checkpoint_id=cid, ok=ok, missing_parts=missing)
    if not ok:
        return None
    payload = {"checkpoint_id": cid, "author": "loop",
               "parts": {"part-1": (Path(home) / "checkpoints" / "staging" / cid /
                                    "parts" / "part-1.md").read_text(encoding="utf-8")},
               "skeleton": [{"id": "part-1", "name": "structural-state"}]}
    _promote_file(home, cid, payload)
    ledger.append("checkpoint_fallback", checkpoint_id=cid, reason=reason)
    ledger.append("checkpoint_promoted", checkpoint_id=cid)
    return cid


def ensure_checkpoint(home, cfg, ledger, reason, attempts=None):
    """Try each agent-staged attempt (list of {part_name: content} dicts,
    in order) up to the retry allowance; on exhaustion promote the
    loop-written fallback. Returns (checkpoint_id, used_fallback)."""
    cfg = merged_cfg(cfg)
    allowance = int(cfg["checkpoint_retry_allowance"])
    for attempt in (attempts or [])[:allowance]:
        names = list(attempt.keys())
        cid = request_checkpoint(home, cfg, ledger, names, reason=reason)
        for i, name in enumerate(names):
            stage_part(home, cid, f"part-{i + 1}", attempt[name])
        if promote_checkpoint(home, cfg, ledger, cid):
            return cid, False
    cid = promote_fallback_checkpoint(home, cfg, ledger, reason)
    return cid, True


def compiler_stats(home, cfg=None, ledger=None):
    ledger = ledger or EventLedger(merged_cfg(cfg), home)
    recs = ledger.read_all()
    promoted = sum(1 for r in recs if r.get("type") == "checkpoint_promoted")
    fallbacks = sum(1 for r in recs if r.get("type") == "checkpoint_fallback")
    return {"checkpoints_promoted": promoted, "checkpoint_fallbacks": fallbacks,
            "fallback_rate": (fallbacks / promoted) if promoted else 0.0}


def load_checkpoint(home, checkpoint_id):
    f = _ckpt_dir(home) / "promoted" / f"{checkpoint_id}.json"
    if not f.exists():
        return None
    return json.loads(f.read_text(encoding="utf-8"))


def last_confirmed_checkpoint(events):
    cid = None
    for ev in events or []:
        if ev.get("type") == "checkpoint_promoted":
            cid = ev.get("checkpoint_id")
    return cid


# ---------------- crash reconciliation ----------------

def reconcile(home, cfg, ledger=None):
    """Ledger is authoritative. A promoted checkpoint file with no
    ledger checkpoint_promoted event is suspect: quarantined
    (preserved, labelled) and named in a `reconciliation` event with
    what was resumed from and what was lost. Resume uses the last
    ledger-confirmed checkpoint. Store content with no ledger payload
    is surfaced here and tagged unlogged-origin at next compile."""
    cfg = merged_cfg(cfg)
    home = Path(home)
    ledger = ledger or EventLedger(cfg, home)
    events = ledger.read_all()
    confirmed = {ev.get("checkpoint_id") for ev in events if ev.get("type") == "checkpoint_promoted"}
    resumed = last_confirmed_checkpoint(events)
    quarantined, lost = [], []
    promoted_dir = _ckpt_dir(home) / "promoted"
    if promoted_dir.exists():
        for f in sorted(promoted_dir.glob("*.json")):
            cid = f.stem
            if cid not in confirmed:
                qdir = _ckpt_dir(home) / "quarantine"
                qdir.mkdir(parents=True, exist_ok=True)
                os.replace(f, qdir / f"{cid}.json")
                quarantined.append(cid); lost.append(cid)
                ledger.append("quarantine", checkpoint_id=cid,
                              reason="promoted file has no ledger checkpoint_promoted event (suspect)")
    unlogged = [f["fact_id_str"] for f in scan_facts(home, events)
                if f["provenance"] == "unlogged-origin"]
    result = {"quarantined": quarantined, "resumed_from": resumed,
              "lost": lost, "unlogged_origin": unlogged}
    if quarantined:
        ledger.append("reconciliation", quarantined=quarantined,
                      resumed_from=resumed, lost=lost)
    return result


# ---------------- gateway intervention hook (re-pointed) ----------------

def maybe_intervention(cfg, home, events_ledger, history, prompt_text, observations):
    """Real signals only: depth above the render budget (derived:
    serve_window - max_tokens), or a failure
    immediately following a handover request. On a signal, a checkpoint
    is promoted FIRST (agent attempts are not available at this hook, so
    the loop fallback fires, labelled as such) and the reset happens
    ONLY if a checkpoint_promoted event now exists. No promotion, no
    reset — the history is returned unchanged."""
    cfg = merged_cfg(cfg)
    tokenizer = get_tokenizer(cfg)
    depth = tokenizer.count(prompt_text or "")
    # v3: intervention depth is DERIVED from the render budget, never
    # the retired 8,000 depth_ceiling_tokens (BUDGET.md section 3).
    ceiling = int(cfg.get("render_budget_tokens",
                          int(cfg["serve_window_tokens"]) - int(cfg.get("max_tokens", 2048))))
    handover = any("handover" in (o or "").lower() for o in (observations or []))
    if not handover and depth <= ceiling:
        return history
    reason = ("failure followed a handover request" if handover
              else f"context depth {depth} over ceiling {ceiling}")
    before = {ev.get("checkpoint_id") for ev in events_ledger.read_all()
              if ev.get("type") == "checkpoint_promoted"}
    cid, _fb = ensure_checkpoint(home, cfg, events_ledger, reason, attempts=None)
    after = {ev.get("checkpoint_id") for ev in events_ledger.read_all()
             if ev.get("type") == "checkpoint_promoted"}
    if not (after - before):
        return history  # no promotion authorized -> no reset
    events_ledger.append("context_intervention", reason=reason)
    return history[-4:] if len(history) > 4 else list(history)
