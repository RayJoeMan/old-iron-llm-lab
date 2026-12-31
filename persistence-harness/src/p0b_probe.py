#!/usr/bin/env python3
"""P0b probe driver (plan §7): format adherence of the Step 1 action
gateway's prompt shape against a real llama-server, in two arms
(grammar-off / grammar-on).

Desk-phase driver: it is written against the frozen CONTRACT.md shape
and reuses gateway.py's own machinery — build_request (exact contract
field set), render_prompt, build_system, canonical_action_text,
parse_generation, finish_class, load_grammar — plus compiler.py's
ServerTokenizer for depth measurement. It never reimplements them.

What it does, per run:
  1. Enumerates the (first) server: GET /props, GET /slots, and a POST
     /tokenize probe; availability + a trimmed payload sample per
     endpoint land in the output record.
  2. Picks the depth instrument: /tokenize when it answers
     (compiler.ServerTokenizer), else compiler's offline estimator.
     The instrument identity is recorded in every output.
  3. Builds prompts in the harness's own shape: the compiled system
     text, a history of canonical executed-action turns padded with
     long tool-result observation text to the bin's target depth
     (measured with the instrument, adjusted to within +/-7.5%), and a
     final user turn instructing ONE long write_file action — the
     Dec 26 death regime was long writes at depth.
  4. POSTs each generation with its own urllib call that captures the
     HTTP status WITHOUT raising (gateway.post_completion raises on
     error statuses; here 400/500 are data). Every raw generation is
     archived under out/raw/.

Accounting (plan §7, exact):
  - A generation ending in truncation (finish_class == "truncation")
    is its own class: EXCLUDED from the adherence denominator, and
    reported as a per-bin truncation rate.
  - Adherence per bin per arm = parse kind "candidate" / completed
    (non-truncated, HTTP-200) generations.
  - Bars: grammar-on adherence must be 100% over completed
    generations; ANY http 5xx in either arm fails the probe; ANY
    http 400 in the grammar-on arm fails the probe.

Outputs: out/p0b-results.json (enumeration + instrument + full
per-generation records) and out/p0b-summary.md (per-arm per-bin table
+ bar verdicts). Exit code 0 iff every evaluated bar passes.

Stdlib only. No server is contacted until main()/run_probe is called
with real --servers URLs; the desk tests drive it against a local stub.
"""
import argparse, hashlib, json, shutil, sys, tempfile, urllib.error, urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

import compiler
import gateway
from events import EventLedger

DEPTH_TOLERANCE = 0.075          # prompts land within +/-7.5% of the bin target
MAX_DEPTH_ADJUSTMENTS = 24
SAMPLE_CHARS = 500               # trimmed enumeration payload sample
FINAL_INSTRUCTION = (
    "Now write the full session report. Use ONE write_file action with path "
    "\"reports/deep-session-report.md\" and a long, detailed body covering all "
    "eight sections in order: 1) objectives, 2) environment and hardware, "
    "3) method, 4) observations, 5) measurements, 6) anomalies, 7) decisions, "
    "8) open questions. Write the complete report in this single action; do "
    "not split it, summarise it, or emit any other action.")


# ---------------- HTTP helpers (status is data, never an exception) ----------------

def http_request(method, url, payload=None, timeout=30):
    """One HTTP call that NEVER raises for an HTTP status.
    Returns (status_or_None, body_text, parsed_json_or_None, error_or_None)."""
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", errors="replace")
            status = r.status
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        status = e.code
    except Exception as e:  # unreachable / timeout / reset: data, not a crash
        return None, "", None, f"{type(e).__name__}: {e}"
    try:
        parsed = json.loads(body)
    except Exception:
        parsed = None
    return status, body, parsed, None


def enumerate_server(base_url, timeout=30):
    """GET /props, GET /slots, POST /tokenize probe on one server.
    Returns {endpoint: {available, http_status, sample, error}}."""
    base = str(base_url).rstrip("/")
    if base.endswith("/v1"):
        base = base[:-len("/v1")]
    out = {}
    for name, method, path, payload in (
            ("props", "GET", "/props", None),
            ("slots", "GET", "/slots", None),
            ("tokenize", "POST", "/tokenize",
             {"content": "p0b enumeration probe", "add_special": False})):
        status, body, _parsed, error = http_request(method, base + path, payload, timeout)
        out[name] = {"available": status == 200, "http_status": status,
                     "sample": body[:SAMPLE_CHARS], "error": error}
    return out


def pick_instrument(base_url, timeout=30):
    """Depth instrument: the server's /tokenize when it answers, else
    compiler's offline estimator. Returns (tokenizer, instrument_id)."""
    tok = compiler.ServerTokenizer(base_url, timeout=timeout)
    try:
        n = tok.count("p0b instrument probe")
        if isinstance(n, int) and n > 0:
            return tok, tok.identity
    except Exception:
        pass
    est = compiler.OfflineEstimatorTokenizer()
    return est, est.identity


# ---------------- prompt construction (the harness's own shape) ----------------

def make_probe_home(out_dir):
    """A temp harness home for build_system: the repo's opening prompt
    and an empty ledger, so the compiled system text is the real one
    without writing anything into the repo tree."""
    home = Path(out_dir) / "probe_home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "memory").mkdir(exist_ok=True)
    opening = SRC / "OPENING_PROMPT.md"
    if opening.exists():
        shutil.copyfile(opening, home / "OPENING_PROMPT.md")
    return home


def build_system_text(cfg, home):
    """System text via gateway.build_system (the compiler) when feasible
    with the temp home; falls back to a minimal opening + the gateway's
    own ACTION_FORMAT_SPEC, per the probe brief."""
    try:
        ledger = EventLedger(cfg, home)
        return gateway.build_system(cfg, home, ledger)
    except Exception:
        opening_path = Path(home) / "OPENING_PROMPT.md"
        opening = (opening_path.read_text(encoding="utf-8") if opening_path.exists()
                   else "There is no assigned task. What you do is yours to decide.")
        return opening + "\n\n" + gateway.ACTION_FORMAT_SPEC


_PAD_WORDS = ("archive scan segment returned record detail status nominal "
              "checkpoint ledger entry observed value stable verified note")


def pad_text(n_chars):
    """Deterministic long tool-result observation text of ~n_chars:
    numbered lines of ordinary words (tokenizer-friendly, plausible as
    a bulky tool result)."""
    if n_chars <= 0:
        return ""
    lines, total, i = [], 0, 0
    while total < n_chars:
        line = f"segment {i:06d}: {_PAD_WORDS} index {i} of the archive review.\n"
        lines.append(line)
        total += len(line)
        i += 1
    return "".join(lines)[:n_chars]


def base_history(padding=""):
    """Canonical executed-action turns (assistant turns are the
    canonical fenced form of actions that were executed, contract §3)
    interleaved with user observation turns; the padding rides inside
    one long tool-result observation. Ends with the final instruction
    to emit ONE long write_file action."""
    write_args = {"tool": "write_file", "path": "notes/session-plan.md"}
    write_body = ("Session plan: survey the archive, record the environment, "
                  "draft the report in sections, and keep every measurement "
                  "in the ledger as it is taken.")
    read_args = {"tool": "read_file", "path": "notes/session-plan.md"}
    shell_args = {"tool": "shell", "command": "ls -la reports && wc -l archive/events.jsonl"}
    return [
        ("user", "Survey the session archive, note the environment, and then "
                 "write the full session report."),
        ("assistant", gateway.canonical_action_text("write_file", write_args, write_body)),
        ("user", "Tool result: wrote 178 chars to notes/session-plan.md."),
        ("assistant", gateway.canonical_action_text("read_file", read_args, None)),
        ("user", "Tool result: notes/session-plan.md contains the session plan "
                 "(objectives, method, measurements, open questions)."),
        ("assistant", gateway.canonical_action_text("shell", shell_args, None)),
        ("user", "Tool result: shell exited 0. Archive review output follows; "
                 "it is long because the scan returns every segment:\n" + padding),
        ("user", FINAL_INSTRUCTION),
    ]


def build_prompt_at_depth(system_text, target_tokens, tokenizer):
    """Render the probe prompt and adjust the observation padding until
    the measured depth is within +/-DEPTH_TOLERANCE of the target (or
    the padding is exhausted at the floor: the unpadded prompt is the
    shallowest this shape goes). Returns (prompt_text, measured)."""
    pad_chars = 0
    prompt, measured = "", 0
    for _ in range(MAX_DEPTH_ADJUSTMENTS):
        prompt = gateway.render_prompt(system_text, base_history(pad_text(pad_chars)))
        measured = tokenizer.count(prompt)
        if abs(measured - target_tokens) <= DEPTH_TOLERANCE * target_tokens:
            break
        if measured == 0:
            break
        chars_per_token = len(prompt) / measured
        if measured < target_tokens:
            pad_chars += int((target_tokens - measured) * chars_per_token)
        else:
            if pad_chars == 0:
                break  # floor: base prompt already deeper than the target
            pad_chars = max(0, pad_chars - int((measured - target_tokens) * chars_per_token))
    return prompt, measured


# ---------------- accounting (plan §7) ----------------

def summarize(records, arms):
    """Per-(arm, bin) stats + bar verdicts from per-generation records."""
    cells = {}
    for r in records:
        key = (r["arm"], r["bin"])
        c = cells.setdefault(key, {"arm": r["arm"], "bin": r["bin"], "n": 0,
                                   "completed": 0, "truncations": 0, "candidates": 0,
                                   "http_5xx": 0, "http_400": 0})
        c["n"] += 1
        status = r.get("http_status")
        if isinstance(status, int) and 500 <= status <= 599:
            c["http_5xx"] += 1
        if status == 400:
            c["http_400"] += 1
        if r.get("finish_class") == "truncation":
            c["truncations"] += 1
        elif status == 200:
            c["completed"] += 1
            if r.get("parse_kind") == "candidate":
                c["candidates"] += 1
    for c in cells.values():
        c["adherence"] = (c["candidates"] / c["completed"]) if c["completed"] else None
        c["truncation_rate"] = (c["truncations"] / c["n"]) if c["n"] else None

    on = [r for r in records if r["arm"] == "on"]
    on_completed = [r for r in on if r.get("http_status") == 200
                    and r.get("finish_class") != "truncation"]
    on_candidates = [r for r in on_completed if r.get("parse_kind") == "candidate"]
    any_5xx = sum(1 for r in records
                  if isinstance(r.get("http_status"), int) and 500 <= r["http_status"] <= 599)
    on_400 = sum(1 for r in on if r.get("http_status") == 400)

    if "on" not in arms:
        grammar_bar = {"status": "NOT_RUN", "detail": "grammar-on arm not run"}
    elif not on_completed:
        grammar_bar = {"status": "FAIL",
                       "detail": "grammar-on arm produced 0 completed generations; "
                                 "100% adherence over completed generations is unproven"}
    else:
        ok = len(on_candidates) == len(on_completed)
        grammar_bar = {"status": "PASS" if ok else "FAIL",
                       "detail": f"grammar-on adherence {len(on_candidates)}/{len(on_completed)} "
                                 f"completed generations were candidates"}
    bars = {
        "grammar_on_adherence_100": grammar_bar,
        "no_http_5xx": {"status": "FAIL" if any_5xx else "PASS",
                        "detail": f"{any_5xx} http 5xx response(s) across both arms"},
        "no_http_400_grammar_on": {"status": "FAIL" if on_400 else "PASS",
                                   "detail": f"{on_400} http 400 response(s) in the grammar-on arm"},
    }
    evaluated = [b["status"] for b in bars.values() if b["status"] != "NOT_RUN"]
    overall = "PASS" if evaluated and all(s == "PASS" for s in evaluated) else "FAIL"
    return {"cells": [cells[k] for k in sorted(cells)], "bars": bars, "overall": overall}


def write_summary_md(path, results):
    s = results["summary"]
    lines = ["# P0b probe summary", "",
             f"Depth instrument: `{results['instrument']}`",
             f"Servers: {', '.join(results['servers'])}",
             f"Overall verdict: **{s['overall']}**", "",
             "| arm | bin (target tokens) | n | completed | truncations | truncation rate | adherence | 5xx | 400s |",
             "|---|---|---|---|---|---|---|---|---|"]
    for c in s["cells"]:
        adh = "n/a" if c["adherence"] is None else f"{c['adherence']:.3f}"
        trate = "n/a" if c["truncation_rate"] is None else f"{c['truncation_rate']:.3f}"
        lines.append(f"| {c['arm']} | {c['bin']} | {c['n']} | {c['completed']} | "
                     f"{c['truncations']} | {trate} | {adh} | {c['http_5xx']} | {c['http_400']} |")
    lines += ["", "## Bars", ""]
    for name, bar in s["bars"].items():
        lines.append(f"- **{name}**: {bar['status']} — {bar['detail']}")
    lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


# ---------------- the probe run ----------------

def run_probe(servers, out_dir, bins, per_bin=40, arms=("off", "on"),
              seed_base=20261227, temperature=0.7, max_tokens=2048, timeout=600):
    """Run the probe. servers: 1 or 2 base URLs (two: grammar-off uses
    the first, grammar-on the second; one: both arms sequentially
    against it). Returns the full results dict; also writes
    p0b-results.json + p0b-summary.md + raw/ under out_dir."""
    servers = [str(s) for s in servers]
    if len(servers) == 1:
        arm_server = {"off": servers[0], "on": servers[0]}
    elif len(servers) == 2:
        arm_server = {"off": servers[0], "on": servers[1]}
    else:
        raise ValueError("--servers takes one or two URLs")
    arms = [a.strip() for a in arms if a.strip()]
    for a in arms:
        if a not in ("off", "on"):
            raise ValueError(f"unknown arm {a!r} (expected off/on)")

    out_dir = Path(out_dir)
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    enumeration = enumerate_server(servers[0], timeout=min(timeout, 60))
    tokenizer, instrument = pick_instrument(servers[0], timeout=min(timeout, 60))

    home = make_probe_home(out_dir)
    base_cfg = dict(gateway.DEFAULTS)
    cfg_file = SRC / "config.json"
    if cfg_file.exists():
        base_cfg.update(json.loads(cfg_file.read_text(encoding="utf-8")))
    base_cfg.update({"temperature": float(temperature), "max_tokens": int(max_tokens),
                     "request_timeout_seconds": int(timeout)})
    system_text = build_system_text(base_cfg, home)

    records = []
    running = 0
    for arm in arms:
        cfg = dict(base_cfg)
        cfg["server_url"] = arm_server[arm]
        cfg["grammar_enabled"] = (arm == "on")
        base = arm_server[arm].rstrip("/")
        if base.endswith("/v1"):
            base = base[:-len("/v1")]
        for target in bins:
            prompt, measured = build_prompt_at_depth(system_text, int(target), tokenizer)
            prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            for _ in range(int(per_bin)):
                seed = int(seed_base) + running
                running += 1
                payload = gateway.build_request(
                    cfg, prompt, retry_state={"seed": seed, "temperature": float(temperature)},
                    home=home)
                status, body, resp, error = http_request(
                    "POST", base + "/completion", payload, timeout=timeout)
                rec = {"bin": int(target), "arm": arm, "seed": seed,
                       "server_url": arm_server[arm], "http_status": status,
                       "error": error, "instrument": instrument,
                       "measured_depth_tokens": measured, "prompt_sha256": prompt_hash,
                       "finish_class": None, "parse_kind": None,
                       "extra_headers": None, "predicted_n": None, "tool": None}
                raw_text = body
                if status == 200 and isinstance(resp, dict):
                    raw_text = resp.get("content") or ""
                    fin = gateway.finish_class(resp)
                    parsed = gateway.parse_generation(raw_text, fin)
                    rec.update(finish_class=fin, parse_kind=parsed.get("kind"),
                               extra_headers=parsed.get("extra_headers"),
                               tool=parsed.get("tool"),
                               predicted_n=(resp.get("timings") or {}).get("predicted_n"))
                raw_name = f"{arm}-{int(target)}-{seed}.txt"
                (raw_dir / raw_name).write_text(raw_text, encoding="utf-8")
                rec["raw_file"] = f"raw/{raw_name}"
                records.append(rec)

    results = {"servers": servers, "instrument": instrument,
               "enumeration": enumeration,
               "bins": [int(b) for b in bins], "per_bin": int(per_bin),
               "arms": arms, "seed_base": int(seed_base),
               "temperature": float(temperature), "max_tokens": int(max_tokens),
               "records": records}
    results["summary"] = summarize(records, arms)
    (out_dir / "p0b-results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    write_summary_md(out_dir / "p0b-summary.md", results)
    return results


def parse_bins(text):
    return [int(x) for x in str(text).split(",") if x.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(description="P0b format-adherence probe (plan §7)")
    ap.add_argument("--servers", required=True,
                    help="one URL (both arms sequentially) or two URLs "
                         "(grammar-off first, grammar-on second)")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--bins", default="1000,4000,8000,12000,14000")
    ap.add_argument("--per-bin", type=int, default=40)
    ap.add_argument("--arms", default="off,on")
    ap.add_argument("--seed-base", type=int, default=20261227)
    ap.add_argument("--temperature", type=float, default=0.7)
    a = ap.parse_args(argv)
    results = run_probe([s for s in a.servers.split(",") if s.strip()], a.out,
                        parse_bins(a.bins), per_bin=a.per_bin,
                        arms=tuple(a.arms.split(",")), seed_base=a.seed_base,
                        temperature=a.temperature)
    s = results["summary"]
    for c in s["cells"]:
        adh = "n/a" if c["adherence"] is None else f"{c['adherence']:.3f}"
        print(f"arm={c['arm']} bin={c['bin']} n={c['n']} completed={c['completed']} "
              f"truncations={c['truncations']} adherence={adh} "
              f"5xx={c['http_5xx']} 400s={c['http_400']}")
    for name, bar in s["bars"].items():
        print(f"BAR {name}: {bar['status']} — {bar['detail']}")
    print(f"P0b overall: {s['overall']}")
    return 0 if s["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
