#!/usr/bin/env python3
"""Persistence-Harness agent loop (stdlib only).

Drives an OpenAI-compatible /v1/chat/completions server in an open-ended
loop. Everything is archived as JSONL. See README.md.
"""
import argparse, html, json, os, re, sqlite3, subprocess, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

HOME = Path(__file__).resolve().parent
DEFAULTS = {
    "server_url": "http://127.0.0.1:8080/v1",
    "model": "local-model",
    "wall_clock_budget_hours": 6,
    "max_iterations": 1000,
    "idle_bound_minutes": 60,
    "context_threshold_tokens": 200000,
    "archive_tail_records": 50,
    "request_timeout_seconds": 600,
    "tool_output_truncate": 8000,
    "shell_timeout_seconds": 120,
    "timezone": "America/Chicago",
    "opening_prompt_file": "OPENING_PROMPT.md",
    "temperature": 0.7,
    # Hardening (Dec 26, 2026): failure handling. A single failure class
    # (server rejection, unreachable, timeout, malformed tool calls) may
    # recur at most this many times in a row before the circuit breaker
    # ends the run cleanly instead of spinning to the iteration cap.
    "max_consecutive_failures": 6,
    "error_backoff_base_seconds": 5,
    "error_backoff_max_seconds": 120,
}

# ---------------- time / archive ----------------

def tzinfo(cfg):
    if ZoneInfo and cfg.get("timezone"):
        try: return ZoneInfo(cfg["timezone"])
        except Exception: pass
    return timezone.utc

def now_dt(cfg): return datetime.now(tzinfo(cfg))
def now_iso(cfg): return now_dt(cfg).isoformat(timespec="seconds")
def wallclock_prefix(cfg):
    return f"[Wall clock: {now_dt(cfg).strftime('%Y-%m-%d %H:%M:%S %Z')}]"

class Archive:
    def __init__(self, cfg):
        self.cfg = cfg
        self.path = HOME / "archive" / "archive.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
    def append(self, type_, **fields):
        rec = {"ts": now_iso(self.cfg), "type": type_, **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec
    def read_all(self):
        if not self.path.exists(): return []
        out = []
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            try: out.append(json.loads(line))
            except Exception: pass
        return out
    def tail(self, n):
        return self.read_all()[-n:] if n else []

def approx_tokens(messages):
    total = 0
    for m in messages:
        total += len(str(m.get("content") or "")) // 4 + 4
        for tc in m.get("tool_calls") or []:
            total += len(json.dumps(tc)) // 4
    return total

def confine(path_str):
    """Resolve a file-tool path inside HOME; raise on escape."""
    p = (HOME / path_str).resolve() if not os.path.isabs(path_str) else Path(path_str).resolve()
    if HOME.resolve() not in [p, *p.parents]:
        raise ValueError(f"path escapes harness home: {path_str}")
    return p

def truncate(s, cfg):
    n = int(cfg.get("tool_output_truncate", 8000))
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[:n] + f"\n...[truncated {len(s)-n} chars]"

# ---------------- FTS index over archive ----------------

def refresh_fts(archive_path):
    db = HOME / "archive" / "index.sqlite"
    records = []
    if archive_path.exists():
        for i, line in enumerate(archive_path.read_text(encoding="utf-8", errors="replace").splitlines()):
            records.append((i, line))
    con = sqlite3.connect(db)
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(line_no UNINDEXED, body)")
        con.execute("DELETE FROM fts")
        con.executemany("INSERT INTO fts(line_no, body) VALUES (?,?)", records)
        con.commit()
    finally: con.close()
    return db

def archive_search(query, limit=10, cfg=None):
    cfg = cfg or DEFAULTS
    db = refresh_fts(HOME / "archive" / "archive.jsonl")
    terms = re.findall(r"[A-Za-z0-9_]+", query or "")
    if not terms: return "archive_search: empty query"
    match = " OR ".join(terms)
    con = sqlite3.connect(db)
    try:
        rows = con.execute("SELECT body FROM fts WHERE fts MATCH ? LIMIT ?", (match, int(limit))).fetchall()
    except sqlite3.Error as e:
        return f"archive_search error: {e}"
    finally: con.close()
    return "\n".join(r[0] for r in rows) or "archive_search: no matches"

# ---------------- alarms ----------------

def load_alarms():
    p = HOME / "alarms.json"
    if not p.exists(): return []
    try: return json.loads(p.read_text(encoding="utf-8"))
    except Exception: return []

def save_alarms(alarms):
    (HOME / "alarms.json").write_text(json.dumps(alarms, indent=2), encoding="utf-8")

def check_alarms(cfg, archive):
    alarms, fired, changed = load_alarms(), [], False
    now = now_dt(cfg)
    for a in alarms:
        if a.get("fired"): continue
        try: fire_at = datetime.fromisoformat(a["fire_at"])
        except Exception: continue
        if fire_at.tzinfo is None: fire_at = fire_at.replace(tzinfo=tzinfo(cfg))
        if fire_at <= now:
            a["fired"] = True; changed = True
            fired.append(a)
            archive.append("alarm", note=a.get("note", ""), fire_at=a.get("fire_at"))
    if changed: save_alarms(alarms)
    return fired

# ---------------- tools ----------------

TOOL_SCHEMAS = [
    {"type": "function", "function": {"name": "shell", "description": "Run a bash command with the harness home as cwd. Returns stdout+stderr (truncated).",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a file inside the harness home.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "write_file", "description": "Write (overwrite) a file inside the harness home.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "web_fetch", "description": "Fetch a URL and return its text (truncated).",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "web_search", "description": "Search the web via DuckDuckGo HTML. Returns titles/URLs/snippets; degrades to an error string on failure.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "set_alarm", "description": "Set an alarm. minutes_from_now or fire_at (ISO). The loop injects an observation when it fires.",
        "parameters": {"type": "object", "properties": {"note": {"type": "string"}, "minutes_from_now": {"type": "number"}, "fire_at": {"type": "string"}}, "required": ["note"]}}},
    {"type": "function", "function": {"name": "archive_search", "description": "Full-text search (SQLite FTS5) over archive/archive.jsonl. Returns matching raw records.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "memory_write", "description": "Write/update a file under memory/ (permanent memory).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "pause", "description": "Voluntarily sleep N minutes. Sleeping past the configured idle bound ends the run.",
        "parameters": {"type": "object", "properties": {"minutes": {"type": "number"}}, "required": ["minutes"]}}},
]

def strip_html(text):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()

def fetch_url(url, cfg):
    req = urllib.request.Request(url, headers={"User-Agent": "persistence-harness/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read(2_000_000).decode("utf-8", errors="replace")
    if "<html" in raw[:2000].lower(): raw = strip_html(raw)
    return truncate(raw, cfg)

class ToolState:
    def __init__(self): self.pause_minutes = None

def execute_tool(name, args, cfg, state):
    """Returns a string result. May raise; caller converts to an error string."""
    if name == "shell":
        # v3 AFFORD (loop.py edit limited to this shell branch, flagged in
        # the lane report): bubblewrap confinement identical to
        # gateway.run_shell_confined -- home read-write at its real path,
        # ro system dirs, private tmpfs /tmp, scrubbed env. Refuses if
        # bwrap is absent rather than running unconfined.
        import shutil as _sh
        _bwrap = _sh.which("bwrap")
        if _bwrap is None:
            return ("[exit 127]\nshell unavailable: bubblewrap (bwrap) is not installed, "
                    "and the v3 shell does not run unconfined.")
        _home = str(HOME.resolve())
        (HOME / "scratch").mkdir(parents=True, exist_ok=True)
        _argv = [_bwrap, "--ro-bind", "/usr", "/usr", "--ro-bind", "/bin", "/bin",
                 "--ro-bind", "/sbin", "/sbin", "--ro-bind", "/etc", "/etc",
                 "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                 "--bind", _home, _home, "--bind", str(HOME / "scratch"), "/scratch", "--chdir", _home, "--clearenv",
                 "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
                 "--setenv", "HOME", _home, "--setenv", "LANG", "C.UTF-8",
                 "--setenv", "TERM", "dumb", "--die-with-parent", "--new-session"]
        for _libdir in ("/lib", "/lib64"):
            if Path(_libdir).exists():
                _argv += ["--ro-bind", _libdir, _libdir]
        _argv += ["bash", "-c", args["command"]]
        try:
            r = subprocess.run(_argv, capture_output=True, text=True,
                               timeout=int(cfg.get("shell_timeout_seconds", 120)))
        except subprocess.TimeoutExpired:
            return f"error: shell timed out after {int(cfg.get('shell_timeout_seconds', 120))}s (confined)"
        return truncate(f"[exit {r.returncode}]\n{r.stdout}\n{r.stderr}", cfg)
    if name == "read_file":
        return truncate(confine(args["path"]).read_text(encoding="utf-8", errors="replace"), cfg)
    if name == "write_file":
        p = confine(args["path"]); p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(args["content"], encoding="utf-8"); return f"wrote {p.relative_to(HOME)} ({len(args['content'])} chars)"
    if name == "memory_write":
        rel = args["path"].lstrip("/")
        if rel.startswith("memory/"): rel = rel[len("memory/"):]
        p = confine(str(Path("memory") / rel)); p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(args["content"], encoding="utf-8"); return f"wrote memory/{rel} ({len(args['content'])} chars)"
    if name == "web_fetch":
        return fetch_url(args["url"], cfg)
    if name == "web_search":
        try:
            q = urllib.parse.urlencode({"q": args["query"]})
            base = cfg.get("search_url", "https://html.duckduckgo.com/html/")
            req = urllib.request.Request(f"{base}?{q}", headers={"User-Agent": "persistence-harness/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                page = r.read(2_000_000).decode("utf-8", errors="replace")
            hits = []
            for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
                hits.append(f"- {strip_html(m.group(2))}\n  {html.unescape(m.group(1))}")
                if len(hits) >= 10: break
            return truncate("\n".join(hits) or "web_search: no results parsed", cfg)
        except Exception as e:
            return f"web_search unavailable: {e}"
    if name == "set_alarm":
        if args.get("fire_at"): fire_at = str(args["fire_at"])
        else: fire_at = (now_dt(cfg) + timedelta(minutes=float(args.get("minutes_from_now", 0)))).isoformat(timespec="seconds")
        alarms = load_alarms(); alarms.append({"fire_at": fire_at, "note": args["note"], "fired": False}); save_alarms(alarms)
        return f"alarm set for {fire_at}: {args['note']}"
    if name == "archive_search":
        return truncate(archive_search(args["query"], args.get("limit", 10), cfg), cfg)
    if name == "pause":
        state.pause_minutes = float(args["minutes"]); return f"pausing {state.pause_minutes} minutes"
    return f"unknown tool: {name}"

# ---------------- tool-call validation + failure feedback ----------------
# Hardening (Dec 26, 2026, after the two Dec 26 run failures): the model
# intermittently emits malformed tool calls (missing required arguments,
# arguments that are not valid JSON). The pinned llama-server answers with
# HTTP 500 and the old loop retried the identical state every ~5 s until
# the iteration cap. The controls below: (1) validate every call BEFORE
# dispatch and return the problem to the model as the tool result so it
# can correct itself; (2) on a server rejection, inject a notice naming
# the failure into the conversation instead of retrying blind; (3) back
# off exponentially and trip a circuit breaker after a bounded streak of
# one failure class, ending the run with a clear terminal archive event.

TOOL_BY_NAME = {t["function"]["name"]: t["function"] for t in TOOL_SCHEMAS}

_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
}

def validate_tool_call(name, args, args_parse_error=None):
    """Return a human-readable problem string, or None if dispatchable."""
    fn = TOOL_BY_NAME.get(name)
    if fn is None:
        return f"unknown tool '{name}'. Available tools: {', '.join(sorted(TOOL_BY_NAME))}."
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
        if not spec: continue
        check = _TYPE_CHECKS.get(spec.get("type"))
        if check and not check(v):
            problems.append(f"argument '{k}' must be of type {spec.get('type')}, got {type(v).__name__}")
    return "; ".join(problems) if problems else None

def validation_feedback(name, problem):
    """Tool-result text for a rejected call: names the problem and the fix."""
    fn = TOOL_BY_NAME.get(name) or {}
    params = fn.get("parameters") or {}
    props = params.get("properties") or {}
    required = params.get("required") or []
    sig = ", ".join(
        f"{k} ({(props.get(k) or {}).get('type', 'any')}{', required' if k in required else ', optional'})"
        for k in props) or "no arguments"
    return (f"validation_error: your call to '{name}' was NOT executed. Problem: {problem}. "
            f"'{name}' takes: {sig}. Fix exactly what the problem names and issue the call again. "
            f"Keep each call small: write documents in chunks of ~5 items per write_file call "
            f"and merge the parts with the shell `cat` command instead of regenerating large "
            f"content in a single call.")

def classify_model_error(e):
    code = getattr(e, "code", None)  # HTTPError carries .code; check first (it subclasses URLError)
    if code is not None: return f"server_http_{code}"
    s = str(e).lower()
    if "timed out" in s or "timeout" in s: return "server_timeout"
    if isinstance(e, urllib.error.URLError): return "server_unreachable"
    return "model_error"

def model_error_feedback(cls, err, streak, limit):
    note = (f"[harness notice] The model server did not produce a usable response "
            f"(failure class: {cls}; error: {err}). Nothing from that response was executed. "
            f"This is consecutive failure {streak} of {limit} allowed before the harness "
            f"stops the run to protect it.")
    if cls == "server_http_500":
        note += (" The server rejected the generation while parsing a tool call: the call was "
                 "malformed — most often a required argument missing, or arguments that are not "
                 "valid JSON. On your next turn, re-issue the intended call carefully: valid JSON "
                 "arguments, every required argument present, and keep the call small — write "
                 "documents in chunks of ~5 items per write_file call and merge the parts with "
                 "the shell `cat` command rather than regenerating large content in one call.")
    elif cls in ("server_unreachable", "server_timeout"):
        note += " The serving stack may be restarting or overloaded; the harness is backing off before the next attempt."
    return note

# ---------------- context ----------------

def read_memory_files():
    out = []
    d = HOME / "memory"; d.mkdir(exist_ok=True)
    for p in sorted(d.rglob("*.md")):
        out.append(f"--- memory/{p.relative_to(d)} ---\n{p.read_text(encoding='utf-8', errors='replace')}")
    return "\n\n".join(out)

def build_context(cfg, archive, handover_note=None):
    opening_path = HOME / cfg.get("opening_prompt_file", "OPENING_PROMPT.md")
    opening = opening_path.read_text(encoding="utf-8") if opening_path.exists() else "There is no assigned task. What you do is yours to decide."
    system = opening
    mem = read_memory_files()
    if mem: system += "\n\n# Permanent memory files\n" + mem
    handover = HOME / "handover.md"
    if handover.exists():
        system += "\n\n# Handover (written by a previous context)\n" + handover.read_text(encoding="utf-8", errors="replace")
    if handover_note: system += "\n\n" + handover_note
    msgs = [{"role": "system", "content": system}]
    for rec in archive.tail(int(cfg.get("archive_tail_records", 50))):
        msgs.append({"role": "user", "content": "[archive tail] " + json.dumps(rec, ensure_ascii=False)[:2000]})
    return msgs

# ---------------- model call ----------------

def call_model(cfg, messages):
    url = cfg["server_url"].rstrip("/") + "/chat/completions"
    payload = {"model": cfg.get("model", "local-model"), "messages": messages,
               "tools": TOOL_SCHEMAS, "tool_choice": "auto"}
    if cfg.get("temperature") is not None: payload["temperature"] = cfg["temperature"]
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=int(cfg.get("request_timeout_seconds", 600))) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["choices"][0]["message"]

# ---------------- stats ----------------

def compute_stats(archive):
    recs = archive.read_all()
    by_tool = {}
    counts = {"total_records": len(recs), "assistant_text": 0, "tool_calls": 0, "shell": 0,
              "web_searches": 0, "web_fetches": 0, "memory_writes": 0, "alarms": 0, "context_resets": 0,
              "validation_errors": 0, "model_errors": 0, "error_feedback": 0, "circuit_breaker": 0}
    for r in recs:
        t = r.get("type")
        if t == "assistant_text": counts["assistant_text"] += 1
        elif t == "alarm": counts["alarms"] += 1
        elif t == "context_reset": counts["context_resets"] += 1
        elif t == "tool_validation_error": counts["validation_errors"] += 1
        elif t == "system_event" and r.get("event") == "model_error": counts["model_errors"] += 1
        elif t == "system_event" and r.get("event") == "error_feedback": counts["error_feedback"] += 1
        elif t == "system_event" and r.get("event") == "circuit_breaker": counts["circuit_breaker"] += 1
        elif t == "tool_call":
            counts["tool_calls"] += 1
            n = r.get("name", "?"); by_tool[n] = by_tool.get(n, 0) + 1
            if n == "shell": counts["shell"] += 1
            elif n == "web_search": counts["web_searches"] += 1
            elif n == "web_fetch": counts["web_fetches"] += 1
            elif n == "memory_write": counts["memory_writes"] += 1
    counts["tool_calls_by_name"] = by_tool
    return counts

def print_stats(archive):
    c = compute_stats(archive)
    print("=== Run statistics ===")
    for k in ("total_records", "assistant_text", "tool_calls", "shell", "web_searches",
              "web_fetches", "memory_writes", "alarms", "context_resets",
              "validation_errors", "model_errors", "error_feedback", "circuit_breaker"):
        print(f"{k:18} {c[k]}")
    print(f"{'by tool':18} {json.dumps(c['tool_calls_by_name'], sort_keys=True)}")

# ---------------- main loop ----------------

def run(cfg):
    archive = Archive(cfg)
    state = ToolState()
    start = time.time()
    budget_s = float(cfg.get("wall_clock_budget_hours", 6)) * 3600
    idle_bound = float(cfg.get("idle_bound_minutes", 60))
    threshold = int(cfg.get("context_threshold_tokens", 200000))
    messages = build_context(cfg, archive)
    archive.append("system_event", event="run_start", model=cfg.get("model"), server_url=cfg.get("server_url"))
    handover_pending = False
    iteration = 0
    max_consec_fail = int(cfg.get("max_consecutive_failures", 6))
    backoff_base = float(cfg.get("error_backoff_base_seconds", 5))
    backoff_max = float(cfg.get("error_backoff_max_seconds", 120))
    fail_class, fail_streak = None, 0
    while iteration < int(cfg.get("max_iterations", 1000)):
        if (HOME / "STOP").exists():
            archive.append("system_event", event="stop_file"); print("STOP file found; exiting."); break
        if time.time() - start > budget_s:
            archive.append("system_event", event="budget_expired"); print("Wall-clock budget expired; exiting."); break
        iteration += 1
        for a in check_alarms(cfg, archive):
            obs = f"Alarm fired: {a.get('note','')} (set for {a.get('fire_at','')})"
            messages.append({"role": "user", "content": wallclock_prefix(cfg) + " " + obs})
            archive.append("system_event", event="alarm_observation", content=obs)
        # Every model turn is prefixed in-context with the real wall-clock time.
        clock_msg = {"role": "user", "content": wallclock_prefix(cfg)}
        messages.append(clock_msg)
        archive.append("system_event", event="turn_clock", content=clock_msg["content"], iteration=iteration)
        if approx_tokens(messages) >= threshold and not handover_pending:
            handover_pending = True
            prompt = ("Context is near its limit. Use write_file to write handover.md now: "
                      "what you are doing, what matters, what to do next. Then context will reset "
                      "to the opening prompt + memory files + your handover + a short archive tail.")
            messages.append({"role": "user", "content": prompt})
            archive.append("system_event", event="handover_requested", approx_tokens=approx_tokens(messages))
        try:
            msg = call_model(cfg, messages)
        except Exception as e:
            cls = classify_model_error(e)
            if cls == fail_class: fail_streak += 1
            else: fail_class, fail_streak = cls, 1
            archive.append("system_event", event="model_error", error=str(e), error_class=cls,
                           consecutive_failures=fail_streak, iteration=iteration)
            print(f"model error ({cls}, streak {fail_streak}/{max_consec_fail}): {e}", file=sys.stderr)
            if fail_streak >= max_consec_fail:
                archive.append("system_event", event="circuit_breaker", error_class=cls,
                               consecutive_failures=fail_streak, last_error=str(e), iteration=iteration)
                print(f"Circuit breaker: {fail_streak} consecutive {cls} failures; "
                      f"stopping cleanly instead of spinning.", file=sys.stderr)
                break
            note = model_error_feedback(cls, str(e), fail_streak, max_consec_fail)
            messages.append({"role": "user", "content": wallclock_prefix(cfg) + " " + note})
            archive.append("system_event", event="error_feedback", error_class=cls,
                           content=note, iteration=iteration)
            delay = min(backoff_base * (2 ** (fail_streak - 1)), backoff_max)
            if delay > 0: time.sleep(delay)
            continue
        messages.append(msg)
        content = msg.get("content") or ""
        if content:
            archive.append("assistant_text", content=content, iteration=iteration)
        tool_calls = msg.get("tool_calls") or []
        iteration_validation_errors = 0
        for tc in tool_calls:
            fn = (tc.get("function") or {})
            name = fn.get("name", "?")
            raw_args = fn.get("arguments")
            parse_error = None
            if isinstance(raw_args, dict): args = raw_args
            else:
                try: args = json.loads(raw_args or "{}")
                except Exception as je: args, parse_error = {}, str(je)
            archive.append("tool_call", name=name, arguments=args, id=tc.get("id"), iteration=iteration)
            problem = validate_tool_call(name, args, parse_error)
            if problem is not None:
                iteration_validation_errors += 1
                result = validation_feedback(name, problem)
                archive.append("tool_validation_error", name=name, problem=problem,
                               id=tc.get("id"), iteration=iteration)
            else:
                try: result = execute_tool(name, args, cfg, state)
                except subprocess.TimeoutExpired: result = "error: shell timed out"
                except Exception as e: result = f"error: {e}"
            archive.append("tool_result", name=name, result=result, id=tc.get("id"), iteration=iteration)
            messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": result})
        if iteration_validation_errors:
            if fail_class == "tool_validation": fail_streak += 1
            else: fail_class, fail_streak = "tool_validation", 1
            if fail_streak >= max_consec_fail:
                archive.append("system_event", event="circuit_breaker", error_class="tool_validation",
                               consecutive_failures=fail_streak,
                               last_error=f"{iteration_validation_errors} malformed tool call(s) in one turn",
                               iteration=iteration)
                print(f"Circuit breaker: {fail_streak} consecutive tool_validation failures; "
                      f"stopping cleanly instead of spinning.", file=sys.stderr)
                break
        else:
            fail_class, fail_streak = None, 0
        if handover_pending:
            archive.append("context_reset", approx_tokens_before=approx_tokens(messages))
            messages = build_context(cfg, archive, handover_note="(Context was just reset after a handover.)")
            handover_pending = False
            print(f"[iteration {iteration}] context reset after handover")
            continue
        if state.pause_minutes is not None:
            mins, state.pause_minutes = state.pause_minutes, None
            archive.append("system_event", event="pause", minutes=mins)
            if mins > idle_bound:
                archive.append("system_event", event="pause_past_idle_bound", minutes=mins, idle_bound_minutes=idle_bound)
                print(f"Pause {mins}m exceeds idle bound {idle_bound}m; exiting."); break
            deadline = time.time() + mins * 60
            while time.time() < deadline:
                if (HOME / "STOP").exists() or time.time() - start > budget_s: break
                time.sleep(min(5, max(0, deadline - time.time())))
    else:
        archive.append("system_event", event="max_iterations")
    archive.append("system_event", event="run_end", iterations=iteration)
    print_stats(archive)
    return 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HOME / "config.json"))
    ap.add_argument("--stats", action="store_true", help="print archive statistics and exit")
    a = ap.parse_args()
    cfg = dict(DEFAULTS)
    p = Path(a.config)
    if p.exists(): cfg.update(json.loads(p.read_text(encoding="utf-8")))
    if a.stats:
        print_stats(Archive(cfg)); return 0
    return run(cfg)

if __name__ == "__main__":
    raise SystemExit(main())
