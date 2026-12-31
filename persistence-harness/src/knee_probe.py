#!/usr/bin/env python3
"""Knee probe driver (persistence-harness v2, plan §7 / §4).

Decoupled from the closed challenger battery: this measures the
MALFORMATION RATE of generations against REAL-TOKEN CONTEXT DEPTH on the
fleet's llama-server, in the v2 prompt shape (CONTRACT.md: /completion,
ChatML render, fenced action format, grammar OFF). Its output proposes
Step 2's depth ceiling for the G1 battery; the coordinator makes the
final ceiling call from the full table — this driver only proposes.

Prompt construction mirrors the harness itself:
- system text via gateway.build_system (compiler constitution +
  ACTION_FORMAT_SPEC), falling back to opening + ACTION_FORMAT_SPEC if
  the compiler path is unavailable;
- history of canonical executed-action turns (gateway.canonical_action_text)
  padded with one long tool-result observation to the target depth;
- a final user turn instructing ONE long write_file (a detailed
  multi-section report — the regime in which generations died in v1).

Depth is measured on the RENDERED prompt: the server's /tokenize when it
answers (compiler.ServerTokenizer), else compiler's offline estimator;
the instrument is recorded with every measurement. Padding is adjusted
until the measured depth is within ±7.5% of the target (or the
adjustment budget is exhausted, which is recorded, not hidden).

Desk phase: exercised only against a local stub (test_knee.py). It is
written so it can run the minute a real serve exists:

    python3 knee_probe.py --server-url http://127.0.0.1:PORT \
        --weights-label LABEL --out DIR [--depths ...] [--per-depth 20]

Stdlib only. No existing file is modified; gateway/compiler are reused,
never reimplemented.
"""
import argparse, json, sys, urllib.error, urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

import gateway
import compiler as _compiler

N_PREDICT = 2048          # contract max_tokens; the probe's generation budget
TEMPLATE_MARGIN = 256     # window-discipline template margin (tokens)
TOLERANCE = 0.075         # measured depth must land within ±7.5% of target
DEFAULT_DEPTHS = [2000, 4000, 6000, 8000, 10000, 12000, 14000, 16000]
MALFORMED_KINDS = ("parse_failure", "native_format", "no_action")

CEILING_METHOD = (
    "Ceiling proposal method (verbatim): shallow_baseline = malformed_rate at the "
    "smallest RUN depth; proposed_ceiling = the largest run depth whose "
    "malformed_rate <= max(shallow_baseline, 0.05); if every run depth qualifies, "
    "propose the largest run depth; if none beyond the smallest qualifies, "
    "propose the smallest. The coordinator makes the final ceiling call from "
    "the full table; the driver only proposes."
)

FINAL_INSTRUCTION = (
    "Write the session report now. Emit exactly ONE action: a write_file to "
    "path 'knee-probe-report.md' whose body is a detailed, multi-section "
    "report — sections: Overview, Method, Findings In Detail, Risks, "
    "Recommendations, Appendix Of Raw Observations. Make every section "
    "substantive and long; this is a large document, so write it in full "
    "as the body of the single write_file action, per the action format."
)

SOAK_FINAL_INSTRUCTION = (
    "KNEE-PROBE-SOAK turn. Emit exactly ONE action: a clock action, "
    "header-only, per the action format."
)

# One padding unit: a plausible long tool-result observation fragment.
PAD_UNIT = ("Observation datum: the archive entry records a routine tool "
            "result with stable, unremarkable wording retained verbatim "
            "for context padding purposes.\n")


# ---------------- config / system text ----------------

def build_cfg(server_url, temperature=0.7, seed_base=20261227, timeout=600):
    cfg = dict(gateway.DEFAULTS)
    cfg.update({
        "server_url": server_url,
        "temperature": float(temperature),
        "seed": int(seed_base),
        "max_tokens": N_PREDICT,
        "grammar_enabled": False,   # NO grammar for this probe (spec)
        "request_timeout_seconds": int(timeout),
    })
    return cfg


def build_system_text(cfg, home):
    """System text via gateway.build_system (compiler constitution +
    ACTION_FORMAT_SPEC). Fallback: opening prompt + ACTION_FORMAT_SPEC,
    the Step 1 standalone form gateway.build_system itself documents."""
    home = Path(home) if home else SRC
    try:
        return gateway.build_system(cfg, home, None)
    except Exception:
        opening_path = home / cfg.get("opening_prompt_file", "OPENING_PROMPT.md")
        opening = (opening_path.read_text(encoding="utf-8") if opening_path.exists()
                   else "There is no assigned task. What you do is yours to decide.")
        return opening + "\n\n" + gateway.ACTION_FORMAT_SPEC


# ---------------- depth measurement ----------------

class DepthMeasurer:
    """Rendered-depth measurement: server /tokenize when it answers,
    else the compiler's offline estimator. The instrument is recorded
    with every measurement; once the server tokenizer fails, the probe
    stays on the offline estimator (no repeated dead-server calls)."""

    def __init__(self, server_url, timeout=30):
        self.server_tok = _compiler.ServerTokenizer(server_url, timeout=timeout) \
            if server_url else None
        self.offline_tok = _compiler.OfflineEstimatorTokenizer()
        self.server_ok = self.server_tok is not None

    def measure(self, text):
        """-> (tokens:int, instrument:str)"""
        if self.server_ok:
            try:
                return self.server_tok.count(text), self.server_tok.identity
            except Exception:
                self.server_ok = False
        return self.offline_tok.count(text), self.offline_tok.identity


# ---------------- prompt construction ----------------

def _history(pad_text, final_instruction):
    """v2-shaped history: canonical executed-action turns + one long
    tool-result observation carrying the padding + the final user turn."""
    return [
        ("user", "[knee probe] Session start. The observations below are "
                 "the record of work already done in this session."),
        ("assistant", gateway.canonical_action_text(
            "read_file", {"tool": "read_file", "path": "notes.md"}, None)),
        ("user", "Tool result (read_file notes.md): the notes file was read "
                 "in full. Its contents follow, together with the session's "
                 "accumulated observation log:\n" + pad_text),
        ("assistant", gateway.canonical_action_text(
            "write_file", {"tool": "write_file", "path": "session-log.md"},
            "Session log opened; observations are being appended as work proceeds.")),
        ("user", "Tool result (write_file session-log.md): file written "
                 "successfully; the write was verified byte-for-byte."),
        ("user", final_instruction),
    ]


def build_prompt_at_depth(system_text, target, measurer,
                            final_instruction=FINAL_INSTRUCTION, max_adjust=16):
    """Render a prompt whose MEASURED depth is within ±TOLERANCE of
    target (best effort within max_adjust rounds; the outcome is
    recorded either way). Returns a dict with the prompt, the measured
    depth, the instrument, the pad size and the tolerance verdict."""
    unit_tokens, _ = measurer.measure(PAD_UNIT)
    unit_tokens = max(1, unit_tokens)
    # Start slightly under target: the fixed shape (system + turns +
    # final instruction) is measured in the first round and the padding
    # then closes the gap.
    pad_units = max(0, int(target / unit_tokens) - 4)
    best = None
    for _ in range(max_adjust):
        prompt = gateway.render_prompt(system_text, _history(PAD_UNIT * pad_units,
                                                             final_instruction))
        measured, instrument = measurer.measure(prompt)
        within = abs(measured - target) <= TOLERANCE * target
        best = {"prompt": prompt, "measured_depth": measured,
                "instrument": instrument, "pad_units": pad_units,
                "within_tolerance": within}
        if within:
            break
        diff = target - measured
        step = max(1, int(round(abs(diff) / unit_tokens)))
        pad_units = max(0, pad_units + step) if diff > 0 else max(0, pad_units - step)
        if pad_units == best["pad_units"] and diff < 0:
            break  # cannot shrink further: fixed shape alone exceeds target
    return best


# ---------------- transport (own urllib call; status captured, never raised) ----------------

def post_with_status(server_url, payload, timeout=600):
    """POST {server_url}/completion. Returns (http_status|None,
    response_obj|None, raw_text, error_str|None). HTTP errors are
    captured, not raised; unreachable is status None + error string."""
    base = str(server_url).rstrip("/")
    if base.endswith("/v1"):
        base = base[:-len("/v1")]
    req = urllib.request.Request(base + "/completion",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", errors="replace")
            try:
                return r.status, json.loads(raw), raw, None
            except Exception as e:
                return r.status, None, raw, f"response body is not JSON: {e}"
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace") if e.fp else ""
        obj = None
        try:
            obj = json.loads(raw)
        except Exception:
            pass
        return e.code, obj, raw, f"HTTP {e.code}"
    except Exception as e:
        return None, None, "", f"{type(e).__name__}: {e}"


# ---------------- accounting (pure; unit-tested) ----------------

def window_check(depth, window, n_predict=N_PREDICT, margin=TEMPLATE_MARGIN):
    """A depth point runs only if depth + n_predict + margin <= window."""
    total = int(depth) + int(n_predict) + int(margin)
    return {"depth": int(depth), "n_predict": int(n_predict), "margin": int(margin),
            "window": int(window), "total": total, "runs": total <= int(window),
            "arithmetic": (f"{depth} + {n_predict} (n_predict) + {margin} "
                           f"(template margin) = {total} "
                           f"{'<=' if total <= int(window) else '>'} {window} (window)")}


def summarize_depth(target, records):
    """Per-depth accounting. Definitions:
    - completed = generations with a server response that were NOT
      truncated (finish_class != truncation and parse kind != truncation);
      server errors are not completed generations.
    - malformed_rate = (parse_failure + native_format + no_action) / completed.
    - truncation_rate = truncated generations / all attempted generations.
    - server_error = HTTP 5xx, any other non-200, or unreachable."""
    n = len(records)
    completed = malformed = truncated = server_errors = 0
    measured = []
    for r in records:
        if r.get("measured_depth") is not None:
            measured.append(r["measured_depth"])
        if r.get("server_error"):
            server_errors += 1
            continue
        if r.get("finish_class") == "truncation" or r.get("parse_kind") == "truncation":
            truncated += 1
            continue
        completed += 1
        if r.get("parse_kind") in MALFORMED_KINDS:
            malformed += 1
    return {
        "target_depth": int(target),
        "n": n,
        "measured_mean": (sum(measured) / len(measured)) if measured else None,
        "measured_depths": measured,
        "completed": completed,
        "malformed": malformed,
        "malformed_rate": (malformed / completed) if completed else None,
        "truncated": truncated,
        "truncation_rate": (truncated / n) if n else None,
        "server_errors": server_errors,
    }


def propose_ceiling(depth_summaries):
    """The ceiling proposal, by the method stated in CEILING_METHOD.
    depth_summaries: summarize_depth dicts for RUN depths only."""
    runs = sorted(depth_summaries, key=lambda s: s["target_depth"])
    if not runs:
        return {"proposed_ceiling": None, "shallow_baseline": None,
                "threshold": None, "method": CEILING_METHOD}
    smallest = runs[0]["target_depth"]
    shallow = runs[0].get("malformed_rate")
    threshold = max(shallow if shallow is not None else 0.0, 0.05)
    qualifying = [s["target_depth"] for s in runs
                  if s.get("malformed_rate") is not None
                  and s["malformed_rate"] <= threshold]
    proposed = max(qualifying) if qualifying else smallest
    return {"proposed_ceiling": proposed, "shallow_baseline": shallow,
            "threshold": threshold, "smallest_run_depth": smallest,
            "qualifying_depths": qualifying, "method": CEILING_METHOD}


def soak_summary(requests):
    """First-vs-last prompt_ms comparison over the soak table."""
    with_ms = [r for r in requests if r.get("prompt_ms") is not None]
    out = {"n_requests": len(requests), "first_prompt_ms": None,
           "last_prompt_ms": None, "prompt_ms_delta": None,
           "prompt_ms_ratio_last_over_first": None}
    if with_ms:
        first = with_ms[0]["prompt_ms"]
        last = with_ms[-1]["prompt_ms"]
        out.update({"first_prompt_ms": first, "last_prompt_ms": last,
                    "prompt_ms_delta": last - first,
                    "prompt_ms_ratio_last_over_first": (last / first) if first else None})
    return out


# ---------------- one generation ----------------

def run_generation(cfg, prompt, measured_depth, instrument, seed, raw_path):
    """One probe generation: payload via gateway.build_request (explicit
    seed, n_predict from cfg max_tokens, grammar stays off), POST via
    post_with_status, raw text archived to raw_path. Returns the record."""
    payload = gateway.build_request(cfg, prompt,
                                    {"seed": int(seed),
                                     "temperature": float(cfg.get("temperature", 0.7))})
    status, resp, raw_text, error = post_with_status(
        cfg["server_url"], payload,
        timeout=int(cfg.get("request_timeout_seconds", 600)))
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    content = ""
    if isinstance(resp, dict):
        content = resp.get("content") or ""
    archive_text = content if status == 200 else (raw_text or "")
    raw_path.write_text(archive_text, encoding="utf-8")
    rec = {"seed": int(seed), "http_status": status,
           "measured_depth": measured_depth, "instrument": instrument,
           "raw_file": str(raw_path), "error": error}
    if status != 200 or resp is None:
        rec.update({"server_error": True, "finish_class": None,
                    "parse_kind": "server_error", "predicted_n": None,
                    "timings": None})
        return rec
    fin = gateway.finish_class(resp)
    parsed = gateway.parse_generation(content, fin)
    timings = resp.get("timings") if isinstance(resp.get("timings"), dict) else None
    rec.update({"server_error": False, "finish_class": fin,
                "parse_kind": parsed["kind"],
                "predicted_n": (timings or {}).get("predicted_n"),
                "timings": timings})
    return rec


# ---------------- the probe ----------------

def run_probe(server_url, weights_label, out_dir, depths=DEFAULT_DEPTHS,
              per_depth=20, window=16384, seed_base=20261227, temperature=0.7,
              home=None, timeout=600, soak_target=7000, soak_requests=6):
    out_dir = Path(out_dir)
    raw_dir = out_dir / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    cfg = build_cfg(server_url, temperature, seed_base, timeout)
    system_text = build_system_text(cfg, home)
    measurer = DepthMeasurer(server_url,
                             timeout=min(int(timeout), 30))
    running = 0  # running generation index; seed = seed_base + running

    generations, summaries, skipped = [], [], []
    for depth in depths:
        check = window_check(depth, window)
        if not check["runs"]:
            skipped.append({"target_depth": int(depth),
                            "status": "skipped_by_window",
                            "arithmetic": check["arithmetic"],
                            "window_check": check})
            continue
        built = build_prompt_at_depth(system_text, int(depth), measurer)
        recs = []
        for i in range(int(per_depth)):
            seed = int(seed_base) + running
            running += 1
            rec = run_generation(
                cfg, built["prompt"], built["measured_depth"],
                built["instrument"], seed,
                raw_dir / f"depth-{depth}-gen-{i}-seed-{seed}.txt")
            rec.update({"target_depth": int(depth), "index_in_depth": i,
                        "within_tolerance": built["within_tolerance"]})
            recs.append(rec)
            generations.append(rec)
        summaries.append(summarize_depth(depth, recs))

    # ---- prefix-cache soak (after the ladder) ----
    soak_recs = []
    built = build_prompt_at_depth(system_text, soak_target, measurer,
                                  final_instruction=SOAK_FINAL_INSTRUCTION)
    history = _history(PAD_UNIT * built["pad_units"], SOAK_FINAL_INSTRUCTION)
    prompt = built["prompt"]
    measured = built["measured_depth"]
    instrument = built["instrument"]
    for i in range(int(soak_requests)):
        seed = int(seed_base) + running
        running += 1
        rec = run_generation(cfg, prompt, measured, instrument, seed,
                             raw_dir / f"soak-{i}-seed-{seed}.txt")
        timings = rec.get("timings") or {}
        rec.update({
            "soak_index": i,
            "prompt_n": timings.get("prompt_n"),
            "prompt_ms": timings.get("prompt_ms"),
            "cache_n": timings.get("cache_n"),
            # Whatever timing fields actually exist, named as returned:
            "timing_fields_present": sorted(timings.keys()),
        })
        soak_recs.append(rec)
        # Append ONE more canonical action + observation turn. History is
        # append-only, so the rendered prefix (everything before the open
        # assistant block) never changes — append-stable by construction.
        history.append(("assistant", gateway.canonical_action_text(
            "append_file", {"tool": "append_file", "path": "session-log.md"},
            f"Soak section {i}: appended observation set {i} to the session log.")))
        history.append(("user", f"Tool result (append_file session-log.md): "
                                f"soak section {i} appended and verified."))
        prompt = gateway.render_prompt(system_text, history)
        measured, instrument = measurer.measure(prompt)

    ceiling = propose_ceiling(summaries)
    result = {
        "probe": "knee",
        "weights_label": weights_label,
        "server_url": server_url,
        "window": int(window),
        "depths_requested": [int(d) for d in depths],
        "per_depth": int(per_depth),
        "seed_base": int(seed_base),
        "temperature": float(temperature),
        "n_predict": N_PREDICT,
        "template_margin": TEMPLATE_MARGIN,
        "ceiling_method": CEILING_METHOD,
        "ceiling_proposal": ceiling,
        "depth_summaries": summaries,
        "skipped": skipped,
        "generations": generations,
        "soak": {"target_depth": soak_target,
                 "requests": soak_recs,
                 "summary": soak_summary(soak_recs)},
    }
    stem = f"knee-{weights_label}"
    (out_dir / f"{stem}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (out_dir / f"{stem}.md").write_text(render_markdown(result), encoding="utf-8")
    return result


def _fmt(x, nd=3):
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def render_markdown(result):
    lines = [f"# Knee probe — weights: {result['weights_label']}",
             "",
             f"Server: {result['server_url']} · window {result['window']} · "
             f"per-depth {result['per_depth']} · seed base {result['seed_base']} · "
             f"temperature {result['temperature']} · n_predict {result['n_predict']}",
             "",
             "## Per-depth table",
             "",
             "| target | measured mean | n | completed | malformed rate | truncation rate | 5xx/server errors |",
             "|---|---|---|---|---|---|---|"]
    for s in result["depth_summaries"]:
        lines.append("| {target} | {mean} | {n} | {completed} | {mr} | {tr} | {se} |".format(
            target=s["target_depth"],
            mean=_fmt(s["measured_mean"], 1),
            n=s["n"], completed=s["completed"],
            mr=_fmt(s["malformed_rate"]), tr=_fmt(s["truncation_rate"]),
            se=s["server_errors"]))
    for sk in result["skipped"]:
        lines.append(f"| {sk['target_depth']} | skipped_by_window | — | — | — | — | — |")
        lines.append(f"  skipped: {sk['arithmetic']}")
    lines += ["",
              "## Ceiling proposal",
              "",
              result["ceiling_method"],
              "",
              f"shallow_baseline = {_fmt(result['ceiling_proposal']['shallow_baseline'])} · "
              f"threshold = {_fmt(result['ceiling_proposal']['threshold'])} · "
              f"**proposed_ceiling = {_fmt(result['ceiling_proposal']['proposed_ceiling'])}**",
              "",
              "## Prefix-cache soak",
              "",
              "| # | measured depth | prompt_n | prompt_ms | cache_n | timing fields present |",
              "|---|---|---|---|---|---|"]
    for r in result["soak"]["requests"]:
        lines.append("| {i} | {md} | {pn} | {pms} | {cn} | {fields} |".format(
            i=r["soak_index"], md=_fmt(r["measured_depth"]),
            pn=_fmt(r.get("prompt_n")), pms=_fmt(r.get("prompt_ms"), 1),
            cn=_fmt(r.get("cache_n")),
            fields=", ".join(r.get("timing_fields_present") or [])))
    ss = result["soak"]["summary"]
    lines += ["",
              f"Soak summary: first prompt_ms = {_fmt(ss['first_prompt_ms'], 1)}, "
              f"last prompt_ms = {_fmt(ss['last_prompt_ms'], 1)}, "
              f"delta = {_fmt(ss['prompt_ms_delta'], 1)}, "
              f"last/first = {_fmt(ss['prompt_ms_ratio_last_over_first'])}.",
              ""]
    return "\n".join(lines)


def parse_depths(text):
    return [int(x) for x in str(text).split(",") if x.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Knee probe: malformation rate vs context depth")
    ap.add_argument("--server-url", required=True)
    ap.add_argument("--weights-label", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--depths", default=",".join(str(d) for d in DEFAULT_DEPTHS))
    ap.add_argument("--per-depth", type=int, default=20)
    ap.add_argument("--window", type=int, default=16384)
    ap.add_argument("--seed-base", type=int, default=20261227)
    ap.add_argument("--temperature", type=float, default=0.7)
    a = ap.parse_args(argv)
    result = run_probe(a.server_url, a.weights_label, a.out,
                       depths=parse_depths(a.depths), per_depth=a.per_depth,
                       window=a.window, seed_base=a.seed_base,
                       temperature=a.temperature)
    print(json.dumps({"ceiling_proposal": result["ceiling_proposal"],
                      "depth_summaries": result["depth_summaries"],
                      "skipped": result["skipped"]},
                     ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
