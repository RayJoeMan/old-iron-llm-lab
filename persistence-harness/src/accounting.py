#!/usr/bin/env python3
"""v3 exact whole-render accounting (Phase 1 ACCT, BUDGET.md Phase 0).

Design (BUDGET.md sections 3-4, implemented not redesigned):
- One window (serve_window_tokens 16384), one reservation
  (max_tokens 2048), one render budget (14336) whose components sum
  exactly to it, with explicit framing and residual lines.
- Exact accounting: the FINAL rendered string is counted once via the
  served model's /tokenize endpoint; components are counted as offset
  slices of that same string, so component counts and the whole count
  come from one tokenizer over one string.
- Invariant: sum(components) + framing - whole = residual, with
  |residual| <= tolerance = 4 * n_boundaries + 16.
- Tokenizer modes: production (HTTP /tokenize), test (local stub server
  backed by src3's offline estimator v2), fallback (estimator v2 with
  the render budget derated to 12902, logged, never silent).
- Overflow is decoupled from checkpointing: slim in place in the order
  archive_tail -> tool_results -> live_history -> structured_state ->
  memory (constitution never slimmed); a checkpoint/intervention is
  the caller's last resort only when the ladder exhausts.

Stdlib only. No GPU, no serve required for desk tests.
"""
import hashlib, json, math, threading, urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------------------------------------------------------- budgets

COMPONENT_BUDGET_KEYS = {
    "constitution": "constitution_token_budget",
    "memory": "memory_token_budget",
    "structured_state": "structured_state_token_budget",
    "tool_results": "tool_results_token_budget",
    "archive_tail": "archive_tail_token_budget",
    "live_history": "live_history_token_budget",
    "loop_header_board": "loop_header_board_token_budget",
    "framing": "framing_token_budget",
}
RESIDUAL_KEY = "residual_token_budget"
ALL_COMPONENTS = list(COMPONENT_BUDGET_KEYS)  # 7 accounted lines

BUDGET_DEFAULTS = {
    "serve_window_tokens": 16384,
    "max_tokens": 2048,
    "render_budget_tokens": 14336,
    "constitution_token_budget": 1600,
    "memory_token_budget": 2000,
    "structured_state_token_budget": 2000,
    "tool_results_token_budget": 2000,
    "archive_tail_token_budget": 1000,
    "archive_tail_records": 50,
    "live_history_token_budget": 4500,
    "loop_header_board_token_budget": 448,
    "framing_token_budget": 128,
    "residual_token_budget": 660,
    "per_result_token_budget": 1500,
    "tokenizer": "server",
    "tokenizer_method": "server-tokenize",
    "tokenizer_fallback": "offline-estimator-v2",
    "tokenizer_tolerance_fraction": 0.10,
    "work_allowance_tokens": 4000,
    "restore_budget_fraction": 0.25,
}

DERATED_RENDER_BUDGET = 12902  # floor(14336 * 0.90), BUDGET.md section 4.5


class CompileError_(ValueError):
    """Build/compile-time accounting error (unbudgeted component,
    budget-stack mismatch, constitution over its hard cap)."""
    pass


# The public name used across the harness/tests.
AccountingError = CompileError_


def _estimator_v2():
    import compiler as _c
    return _c.OfflineEstimatorTokenizerV2()


def merged_budget_cfg(cfg):
    out = dict(BUDGET_DEFAULTS)
    if cfg:
        out.update(cfg)
    return out


def render_budget(cfg):
    cfg = merged_budget_cfg(cfg)
    return int(cfg["serve_window_tokens"]) - int(cfg["max_tokens"])


def validate_budget_stack(cfg, strict_sum=True):
    """Load-time invariant (BUDGET.md section 6): every component has a
    declared budget, the components + residual sum exactly to the
    render budget, and the render budget equals window - reservation.
    Returns the stack dict; raises AccountingError on any mismatch.
    strict_sum=False checks presence only (used per-render, where a
    caller may legitimately override a single sub-budget knob in a
    test/experiment cfg; the strict equality is the config-load gate)."""
    cfg = merged_budget_cfg(cfg)
    stack = {}
    for comp, key in COMPONENT_BUDGET_KEYS.items():
        if key not in cfg or cfg[key] is None:
            raise AccountingError(f"component {comp!r} has no declared budget (missing {key})")
        stack[comp] = int(cfg[key])
    if RESIDUAL_KEY not in cfg or cfg[RESIDUAL_KEY] is None:
        raise AccountingError(f"residual has no declared budget (missing {RESIDUAL_KEY})")
    stack["residual"] = int(cfg[RESIDUAL_KEY])
    if not strict_sum:
        return stack
    rb = int(cfg["render_budget_tokens"])
    expected_rb = render_budget(cfg)
    if rb != expected_rb:
        raise AccountingError(
            f"render_budget_tokens {rb} != serve_window_tokens - max_tokens = {expected_rb}")
    total = sum(stack.values())
    if total != rb:
        raise AccountingError(
            f"component budgets + residual = {total} != render budget {rb}: {stack}")
    return stack


def budget_for_component(cfg, component):
    stack = validate_budget_stack(cfg)
    if component not in stack:
        raise AccountingError(f"component {component!r} has no declared budget")
    return stack[component]


# ------------------------------------------------------------- tokenizers

class ServerTokenizeClient:
    """Production mode: HTTP /tokenize against the serve."""
    def __init__(self, base_url, timeout=10):
        self.base_url = str(base_url).rstrip("/")
        if self.base_url.endswith("/v1"):
            self.base_url = self.base_url[:-len("/v1")]
        self.timeout = timeout
        self.identity = f"server-tokenize:{self.base_url}"
        self._cache = {}

    def count(self, text):
        text = text or ""
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if h in self._cache:
            return self._cache[h]
        req = urllib.request.Request(
            self.base_url + "/tokenize",
            data=json.dumps({"content": text, "add_special": False}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        if isinstance(data.get("tokens"), list):
            n = len(data["tokens"])
        else:
            n = None
            for key in ("count", "n_tokens", "token_count"):
                if isinstance(data.get(key), int):
                    n = data[key]
                    break
            if n is None:
                raise ValueError(f"unrecognized /tokenize response shape: {sorted(data)}")
        self._cache[h] = n
        return n


class EstimatorTokenizer:
    """Offline estimator v2 (src3's), used by the test stub and fallback."""
    identity = "offline-estimator-v2"

    def __init__(self):
        self._impl = _estimator_v2()

    def count(self, text):
        return self._impl.count(text or "")


class StubTokenizerServer:
    """Test mode: a localhost stub /tokenize server backed by the
    offline estimator v2. Desk tests only; binds 127.0.0.1, port 0."""

    def __init__(self):
        est = EstimatorTokenizer()

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path != "/tokenize":
                    self.send_response(404); self.end_headers(); return
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
                n = est.count(body.get("content", ""))
                payload = json.dumps({"tokens": [0] * n, "count": n}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self._srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._srv.shutdown(); self._srv.server_close()


# Module-level fallback log: fit_gate has no ledger handle, so fallback
# uses are recorded here AND (when a ledger/sink is supplied) as ledger
# events. Never silent either way.
FALLBACK_LOG = []


class AccountingTokenizer:
    """Production client with logged, derated fallback.

    count() tries the server client first; on any exception it switches
    permanently to the estimator, records a `tokenizer_fallback` event
    (ledger if given, else the event_sink list / FALLBACK_LOG), and the
    effective render budget becomes DERATED_RENDER_BUDGET.
    """

    def __init__(self, cfg, ledger=None, event_sink=None):
        self.cfg = merged_budget_cfg(cfg)
        self.ledger = ledger
        self.event_sink = event_sink
        self.used_fallback = False
        self._server = None
        self._estimator = EstimatorTokenizer()
        method = str(self.cfg.get("tokenizer", "server"))
        if method.startswith("server"):
            url = self.cfg.get("server_url", "http://127.0.0.1:8080")
            self._server = ServerTokenizeClient(url)
            self.identity = self._server.identity
        elif method.startswith("offline-estimator-v2") or method == "estimator":
            self.identity = self._estimator.identity
        else:
            # v1 (or anything else) is banned by identity (BUDGET.md 4.5).
            raise AccountingError(f"banned/unknown tokenizer identity: {method!r}")
        self._cache = {}

    def effective_render_budget(self):
        if self.used_fallback:
            return DERATED_RENDER_BUDGET
        return int(self.cfg["render_budget_tokens"])

    def _log_fallback(self, error):
        ev = {"type": "tokenizer_fallback", "error": str(error),
              "fallback": "offline-estimator-v2",
              "derated_render_budget": DERATED_RENDER_BUDGET}
        FALLBACK_LOG.append(ev)
        if self.event_sink is not None:
            self.event_sink.append(ev)
        if self.ledger is not None:
            try:
                self.ledger.append("tokenizer_fallback", error=str(error),
                                   fallback="offline-estimator-v2",
                                   derated_render_budget=DERATED_RENDER_BUDGET)
            except Exception:
                pass

    def count(self, text):
        text = text or ""
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if h in self._cache:
            return self._cache[h]
        if self._server is not None and not self.used_fallback:
            try:
                n = self._server.count(text)
                self._cache[h] = n
                return n
            except Exception as e:
                self.used_fallback = True
                self.identity = self._estimator.identity + " (fallback)"
                self._log_fallback(e)
        n = self._estimator.count(text)
        self._cache[h] = n
        return n


def get_accounting_tokenizer(cfg, ledger=None, event_sink=None):
    return AccountingTokenizer(cfg, ledger=ledger, event_sink=event_sink)


# ------------------------------------------------------- segmented render

@dataclass
class Segment:
    component: str
    text: str
    pinned: bool = False       # memory: pinned facts are never slimmed
    kind: str = ""             # e.g. "pending" inside structured_state

    def __post_init__(self):
        if self.component not in ALL_COMPONENTS:
            raise AccountingError(
                f"unbudgeted component {self.component!r}: every rendered "
                f"component must have a declared budget (known: {ALL_COMPONENTS})")


@dataclass
class AccountingResult:
    whole_tokens: int
    components: dict
    framing_tokens: int
    residual: int
    tolerance: int
    n_boundaries: int
    render_budget: int
    tokenizer_identity: str

    def as_dict(self):
        return {"whole_tokens": self.whole_tokens, "components": dict(self.components),
                "framing": self.framing_tokens, "residual": self.residual,
                "tolerance": self.tolerance, "n_boundaries": self.n_boundaries,
                "render_budget": self.render_budget, "tokenizer": self.tokenizer_identity}


JOINER = "\n\n"


class SegmentedRender:
    """An ordered list of Segments joined by JOINER. The joiner and any
    explicit framing segments are the framing line, measured from their
    own literal substrings (never as whole - sum)."""

    def __init__(self, segments=None):
        self.segments = list(segments or [])

    def add(self, component, text, **kw):
        self.segments.append(Segment(component, text, **kw))
        return self

    def render(self):
        """Returns (final_string, slices) where slices is a list of
        (component, start, end) covering every segment, in order."""
        parts, slices, pos = [], [], 0
        for i, seg in enumerate(self.segments):
            if i:
                pos += len(JOINER)
            start = pos
            parts.append(seg.text)
            pos += len(seg.text)
            slices.append((seg.component, start, pos))
        return JOINER.join(parts), slices

    def account(self, tokenizer, cfg):
        cfg = merged_budget_cfg(cfg)
        validate_budget_stack(cfg, strict_sum=False)
        text, slices = self.render()
        whole = tokenizer.count(text)
        components = {c: 0 for c in ALL_COMPONENTS}
        # Component counts: tokenize the exact substrings of the final
        # string (one tokenizer, one string).
        covered = []
        for comp, s, e in slices:
            components[comp] += tokenizer.count(text[s:e])
            covered.append((s, e))
        # Framing: every substring of the final string NOT inside a
        # component slice (the joiners), counted from its own literals.
        framing = 0
        cursor = 0
        for s, e in covered:
            if s > cursor:
                framing += tokenizer.count(text[cursor:s])
            cursor = max(cursor, e)
        if cursor < len(text):
            framing += tokenizer.count(text[cursor:])
        residual = sum(components.values()) + framing - whole
        n_boundaries = max(0, len(slices) - 1) + len(slices)  # joins + slice edges
        tolerance = 4 * n_boundaries + 16
        result = AccountingResult(
            whole_tokens=whole, components=components, framing_tokens=framing,
            residual=residual, tolerance=tolerance, n_boundaries=n_boundaries,
            render_budget=int(cfg["render_budget_tokens"]),
            tokenizer_identity=getattr(tokenizer, "identity", "unknown"))
        return text, result

    def check_invariant(self, tokenizer, cfg):
        text, result = self.account(tokenizer, cfg)
        if abs(result.residual) > result.tolerance:
            raise AccountingError(
                f"accounting invariant violated: sum(components)+framing-whole "
                f"= {result.residual}, tolerance {result.tolerance} "
                f"(whole={result.whole_tokens}, components={result.components}, "
                f"framing={result.framing_tokens})")
        return text, result


# ---------------------------------------------------------------- slimming

SLIM_ORDER = ["archive_tail", "tool_results", "live_history",
              "structured_state", "memory"]  # constitution never slimmed


def _emit(sink, event_type, **fields):
    ev = {"type": event_type, **fields}
    if sink is None:
        return ev
    append = getattr(sink, "append", None)
    if append is None:
        return ev
    try:
        # Ledger objects take (type, **fields); plain lists take a dict.
        if isinstance(sink, list):
            sink.append(ev)
        else:
            sink.append(event_type, **fields)
    except TypeError:
        try:
            sink.append(ev)
        except Exception:
            pass
    return ev


def _drop_one(render, component):
    """Drop one droppable unit of `component`, in place. Returns the
    dropped Segment or None when nothing droppable remains."""
    segs = render.segments
    if component == "archive_tail":
        for i, s in enumerate(segs):
            if s.component == "archive_tail":
                return segs.pop(i)
        return None
    if component == "tool_results":
        for i, s in enumerate(segs):
            if s.component == "tool_results":
                return segs.pop(i)
        return None
    if component == "live_history":
        idx = [i for i, s in enumerate(segs) if s.component == "live_history"]
        # The newest action+result pair (last 2 live_history units) is
        # never dropped (BUDGET.md section 4.4 step 3).
        if len(idx) <= 2:
            return None
        return segs.pop(idx[0])
    if component == "structured_state":
        idx = [i for i, s in enumerate(segs) if s.component == "structured_state"]
        if not idx:
            return None
        # Pending-inbox units are dropped LAST within this step.
        non_pending = [i for i in idx if segs[i].kind != "pending"]
        return segs.pop(non_pending[0] if non_pending else idx[0])
    if component == "memory":
        # Drop newest unpinned units first; pinned never dropped.
        for i in range(len(segs) - 1, -1, -1):
            s = segs[i]
            if s.component == "memory" and not s.pinned:
                return segs.pop(i)
        return None
    return None


def slim_to_budget(render, tokenizer, cfg, event_sink=None, budget=None):
    """Slim IN PLACE, re-rendering and re-counting after each step,
    stopping as soon as the render fits. Emits one `render_slimmed`
    event per step that recovered tokens, naming the step and tokens
    recovered. Returns (fits, events, final_result). Checkpointing is
    NOT done here: fits=False means the ladder exhausted and the caller
    decides on intervention."""
    cfg = merged_budget_cfg(cfg)
    if budget is None:
        budget = (tokenizer.effective_render_budget()
                  if hasattr(tokenizer, "effective_render_budget")
                  else int(cfg["render_budget_tokens"]))
    events = []
    text, result = render.account(tokenizer, cfg)
    if result.whole_tokens <= budget:
        return True, events, result
    for step in SLIM_ORDER:
        recovered_start = result.whole_tokens
        while result.whole_tokens > budget:
            dropped = _drop_one(render, step)
            if dropped is None:
                break
            text, result = render.account(tokenizer, cfg)
        if result.whole_tokens < recovered_start:
            ev = _emit(event_sink, "render_slimmed", step=step,
                       tokens_recovered=recovered_start - result.whole_tokens,
                       whole_tokens=result.whole_tokens, budget=budget)
            events.append(ev)
        if result.whole_tokens <= budget:
            return True, events, result
    return result.whole_tokens <= budget, events, result


def slim_or_checkpoint(render, tokenizer, cfg, event_sink=None,
                       checkpoint_fn=None, budget=None):
    """Decoupled overflow handling: slim first; ONLY on ladder
    exhaustion invoke checkpoint_fn (the intervention). Returns
    (fits, slim_events, result, checkpoint_fired)."""
    fits, events, result = slim_to_budget(render, tokenizer, cfg,
                                          event_sink=event_sink, budget=budget)
    checkpoint_fired = False
    if not fits and checkpoint_fn is not None:
        checkpoint_fn()
        checkpoint_fired = True
        _emit(event_sink, "checkpoint_after_slim_exhaustion",
              whole_tokens=result.whole_tokens)
    return fits, events, result, checkpoint_fired
