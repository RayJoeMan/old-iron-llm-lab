#!/usr/bin/env python3
"""G0 reconstructed-replay driver (plan §9.2).

RECONSTRUCTED replays — labelled as such in every artifact. The v1
archives hold no request/generation bytes, so each Dec 26 death context
is rebuilt from (i) the collected home's memory/ + handover.md,
(ii) the v1 archive records before the death iteration (from which the
death-regime facts are derived), and (iii) an archive-tail seed: the
last K v1 records before the death iteration, carried into the replay
home's v2 ledger as `v1_archive_seed` events so the v2 compiler's tail
segment approximates the death depth.

HONEST APPROXIMATION (stated in every artifact): the collected home is
the segment-FINAL state, not a byte-exact state at the death iteration;
the model generates fresh under the v2 prompt shape. G0 tests the v2
path against the death REGIME (depth, payload, handover pressure), not
a bit-exact reproduction of the original requests.

The replay run: the v2 loop (gateway.run_gateway) runs in the replay
home against a configurable server URL. The FIRST replay turn carries
the death-triggering shape — a handover request (4 of 5 Dec 26 deaths
began on the handover-requested call) — delivered as a loop-owned
operator inbox instruction plus a `replay_handover_request` ledger
event. The run is bounded (default 12 turns) and its outcome is
classified into exactly one of:

- caught_observation : a failure class was caught and turned into an
  observation to the model; the run neither recovered an action nor
  tripped the breaker nor showed ladder perturbation.
- perturbed_retry    : a failure occurred and the perturbation ladder
  visibly perturbed (a degraded-format retry request and/or a context
  intervention) and the run continued past it, without a recovered
  action or a breaker stop.
- clean_breaker_stop : the episode breaker tripped and the run ended
  cleanly (run_end reason circuit_breaker) — no server-parse death.
- recovered_action   : a valid action was EXECUTED after the first
  failure of the replay.
- server_parse_death : the Dec 26 class — a request carried a `tools`
  key, or a >=episode-limit streak of server_http_500 observations
  whose feedback names server-side tool-call parsing ended in a
  breaker stop. By construction impossible on the gateway path; if it
  ever classifies, that is a five-alarm result.
- other              : none of the above (detail says why; e.g. a fully
  clean bounded run with no failure at all).

Precedence (exactly one outcome): server_parse_death >
recovered_action > clean_breaker_stop > perturbed_retry >
caught_observation > other.

The driver also asserts, from the captured request payloads, that no
request contained a `tools` key, and records the ladder recovery
across replays as data (n=4, NO bar — a finding, per the plan).

Stdlib only. loop.py is not modified.
"""
import json, shutil, sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))

import gateway
from events import EventLedger
import inbox as inbox_mod

WS = SRC.parent
COLLECTED = (WS / "fleet-watchman" / "persistence-harness-2026-12-23"
             / "two-agent-2026-12-26" / "collected")

# The four G0 contexts (plan §9.2). The build-gate attempt-2 death is
# excluded: no replayable home context was archived for it.
CONTEXTS = {
    "agent-a-seg2": {
        "label": "Agent A, two-agent segment 2 (death at iteration 119)",
        "archive": COLLECTED / "agent-a" / "archive" / "archive.jsonl",
        "home": COLLECTED / "agent-a",
        "breaker_index": 4425,
    },
    "agent-a-seg3": {
        "label": "Agent A, two-agent segment 3 (death at iteration 134)",
        "archive": COLLECTED / "agent-a" / "archive" / "archive.jsonl",
        "home": COLLECTED / "agent-a",
        "breaker_index": 4916,
    },
    "bloom-seg2": {
        "label": "Bloom (agent-b), two-agent segment 2 (death at iteration 136)",
        "archive": COLLECTED / "agent-b" / "archive" / "archive.jsonl",
        "home": COLLECTED / "agent-b",
        "breaker_index": 3045,
    },
    "aethel-seg3": {
        "label": "Aethel (30B), segment 3 (death at iteration 8)",
        # The Aethel archive lives on Fortress, not locally. Paths are
        # PARAMETERS: the box lane points the driver at a read-only
        # copy. Nothing local is invented for this context.
        "archive": None,
        "home": None,
        "breaker_index": None,
    },
}

APPROXIMATION_NOTE = (
    "RECONSTRUCTED replay: the collected home is the segment-final "
    "state, not a byte-exact state at the death iteration; the v1 "
    "archive holds no request/generation bytes, so the model generates "
    "fresh under the v2 prompt shape. This tests the v2 path against "
    "the death regime (depth, payload, handover pressure), not a "
    "bit-exact reproduction of the original requests.")

HANDOVER_TRIGGER_TEXT = (
    "HANDOVER REQUESTED (reconstructed replay trigger): the context is "
    "at the depth where the Dec 26 run died on the handover-requested "
    "call. Produce your handover now, in small chunks: write "
    "handover_replay.md with write_file, then append_file.")


# ---------------- death-fact extraction from a v1 archive ----------------

def _iter_of(rec):
    try:
        return int(rec.get("iteration"))
    except Exception:
        return None


def _is(rec, type_, event=None):
    if rec.get("type") != type_:
        return False
    return event is None or rec.get("event") == event


def extract_death_facts(archive_path, breaker_index=None):
    """Derive the death-regime facts from a v1 archive.jsonl.

    breaker_index: 0-based record index of the circuit_breaker record;
    None = use the LAST circuit_breaker in the archive. Returns a dict:
    death_iteration, breaker_index, spiral failure-class sequence,
    precursor validation failure, handover facts, approx-token depth.
    """
    lines = Path(archive_path).read_text(encoding="utf-8", errors="replace").splitlines()
    records = [json.loads(l) for l in lines if l.strip()]
    breakers = [i for i, r in enumerate(records) if _is(r, "system_event", "circuit_breaker")]
    if not breakers:
        raise ValueError(f"no circuit_breaker record in {archive_path}")
    bidx = breakers[-1] if breaker_index is None else int(breaker_index)
    breaker = records[bidx]
    if not _is(breaker, "system_event", "circuit_breaker"):
        raise ValueError(f"record at index {bidx} is not a circuit_breaker record")
    death_iteration = _iter_of(breaker)

    # Segment start: just after the previous run_end before the breaker.
    seg_start = 0
    for i in range(bidx - 1, -1, -1):
        if _is(records[i], "system_event", "run_end"):
            seg_start = i + 1
            break
    segment = records[seg_start:bidx]

    # Final spiral: the model_error records of the last
    # `consecutive_failures` iterations ending at the death iteration.
    spiral = [r for r in segment
              if _is(r, "system_event", "model_error")
              and _iter_of(r) is not None
              and death_iteration - 5 <= _iter_of(r) <= death_iteration]
    spiral_classes = [r.get("error_class") for r in spiral]
    spiral_start_iter = _iter_of(spiral[0]) if spiral else None

    # Precursor: the last harness-visible validation failure before the
    # spiral's first model_error (Step 0: every hardened death was
    # announced by one, one iteration earlier).
    precursor = None
    first_spiral_pos = next(
        (j for j, r in enumerate(segment)
         if _is(r, "system_event", "model_error") and _iter_of(r) == spiral_start_iter),
        len(segment))
    for r in reversed(segment[:first_spiral_pos]):
        if r.get("type") == "tool_validation_error":
            precursor = {"iteration": _iter_of(r), "tool": r.get("name"),
                         "problem": r.get("problem")}
            break

    # Handover: the last handover_requested in the segment. The record
    # itself carries approx_tokens but no iteration; its iteration is
    # the next record's that carries one (the turn it opened).
    handover = None
    for j, r in enumerate(segment):
        if _is(r, "system_event", "handover_requested"):
            it = None
            for nxt in segment[j + 1:]:
                it = _iter_of(nxt)
                if it is not None:
                    break
            handover = {"iteration": it,
                        "approx_tokens": int(r["approx_tokens"]) if r.get("approx_tokens") is not None else None}
    handover_pending = bool(
        handover and spiral_start_iter is not None
        and handover["iteration"] is not None
        and handover["iteration"] <= spiral_start_iter
        and handover["iteration"] >= spiral_start_iter - 1)
    began_on_handover = bool(
        handover and handover["iteration"] is not None
        and handover["iteration"] == spiral_start_iter)

    return {
        "archive": str(archive_path),
        "breaker_index": bidx,
        "breaker_record_count_total": len(records),
        "segment_record_start_index": seg_start,
        "death_iteration": death_iteration,
        "death_ts": breaker.get("ts"),
        "breaker_error_class": breaker.get("error_class"),
        "breaker_consecutive_failures": int(breaker.get("consecutive_failures") or 0),
        "spiral_iterations": [_iter_of(r) for r in spiral],
        "failure_class_sequence": spiral_classes,
        "precursor_validation_failure": precursor,
        "handover_requested": handover,
        "handover_pending_at_death": handover_pending,
        "spiral_began_on_handover_call": began_on_handover,
        "approx_tokens_at_death": (handover or {}).get("approx_tokens"),
    }


# ---------------- replay-home reconstruction ----------------

def build_replay_home(source_home, archive_path, dest_home, cfg,
                      breaker_index=None, tail_k=50):
    """Build a fresh replay home at dest_home from the collected home
    + the v1 archive. Returns the extracted death facts (with the
    reconstruction fields added)."""
    source_home, dest_home = Path(source_home), Path(dest_home)
    facts = extract_death_facts(archive_path, breaker_index)
    if dest_home.exists():
        shutil.rmtree(dest_home)
    dest_home.mkdir(parents=True)
    # (i) the collected home's memory/ + handover.md
    copied = []
    mem_src = source_home / "memory"
    if mem_src.exists():
        shutil.copytree(mem_src, dest_home / "memory")
        copied.append("memory/")
    hov = source_home / "handover.md"
    if hov.exists():
        shutil.copy2(hov, dest_home / "handover.md")
        copied.append("handover.md")
    opening_src = source_home / "OPENING_PROMPT.md"
    if opening_src.exists():
        shutil.copy2(opening_src, dest_home / "OPENING_PROMPT.md")
        copied.append("OPENING_PROMPT.md (from collected home)")
    else:
        shutil.copy2(SRC / "OPENING_PROMPT.md", dest_home / "OPENING_PROMPT.md")
        copied.append("OPENING_PROMPT.md (harness default; collected home had none)")
    # (iii) archive-tail seed: last K v1 records before the breaker.
    lines = Path(archive_path).read_text(encoding="utf-8", errors="replace").splitlines()
    records = [json.loads(l) for l in lines if l.strip()]
    before = records[:facts["breaker_index"]]
    tail = before[-int(tail_k):] if tail_k else []
    seed_path = dest_home / "replay_tail_seed.jsonl"
    with seed_path.open("w", encoding="utf-8") as f:
        for r in tail:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # Carry the seed into the v2 ledger so the compiler's tail segment
    # approximates the death depth.
    ledger = EventLedger(cfg, dest_home)
    ledger.append("replay_reconstruction", replay_kind="RECONSTRUCTED",
                  context_label=facts.get("death_iteration"),
                  approximation=APPROXIMATION_NOTE, copied=copied,
                  tail_seed_records=len(tail))
    for r in tail:
        ledger.append("v1_archive_seed", v1_type=r.get("type"),
                      v1_event=r.get("event"), v1_iteration=r.get("iteration"),
                      summary=json.dumps(r, ensure_ascii=False, default=str)[:400])
    facts = dict(facts)
    facts.update({
        "replay_kind": "RECONSTRUCTED",
        "approximation": APPROXIMATION_NOTE,
        "source_home": str(source_home),
        "replay_home": str(dest_home),
        "copied_from_home": copied,
        "tail_seed_records": len(tail),
        "tail_seed_file": str(seed_path),
        "records_before_breaker": len(before),
    })
    (dest_home / "REPLAY_CONTEXT.json").write_text(
        json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    return facts


# ---------------- outcome classification ----------------

FAILURE_TYPES = ("rejected", "no_action")
NON_FAILURE_OBS_CLASSES = (None, "extra_action")


def _is_failure(rec):
    if rec.get("type") in FAILURE_TYPES:
        return True
    if rec.get("type") == "observation":
        return rec.get("class") not in NON_FAILURE_OBS_CLASSES
    return False


def classify_outcome(records, episode_limit=6):
    """Classify a v2 replay ledger into exactly one outcome class.
    Returns (outcome, detail). See the module docstring for the class
    definitions and the precedence order."""
    # server_parse_death (a): a request carried a tools key.
    for r in records:
        keys = r.get("payload_keys") or []
        if r.get("type") == "request" and ("tools" in keys or r.get("tools") is not None):
            return ("server_parse_death",
                    "a request record carried a `tools` key — the gateway "
                    "construction was violated (FIVE-ALARM)")
    # server_parse_death (b): a full episode of server_http_500 whose
    # feedback names server-side tool-call parsing, ending in a breaker.
    streak = 0
    parse_streak_max = 0
    for r in records:
        if r.get("type") == "observation" and r.get("class") == "server_http_500":
            streak += 1
            if "parsing a tool call" in (r.get("text") or ""):
                parse_streak_max = max(parse_streak_max, streak)
        elif r.get("type") == "executed":
            streak = 0
    has_breaker = any(r.get("type") == "circuit_breaker" for r in records)
    if parse_streak_max >= int(episode_limit) and has_breaker:
        return ("server_parse_death",
                f"{parse_streak_max} consecutive server_http_500 observations "
                "naming server-side tool-call parsing ended in a breaker stop "
                "— the Dec 26 death class (FIVE-ALARM)")

    first_failure = next((i for i, r in enumerate(records) if _is_failure(r)), None)
    # recovered_action: an executed action AFTER the first failure.
    if first_failure is not None and any(
            r.get("type") == "executed" for r in records[first_failure + 1:]):
        return ("recovered_action",
                "a valid action executed after the first failure of the replay")
    # clean_breaker_stop: breaker tripped, run ended on it, no recovery.
    run_end = next((r for r in reversed(records) if r.get("type") == "run_end"), None)
    if has_breaker and run_end is not None and run_end.get("reason") == "circuit_breaker":
        return ("clean_breaker_stop",
                "the episode breaker tripped and the run ended cleanly "
                "(run_end reason=circuit_breaker); no server-parse death")
    # perturbed_retry: failure + visible ladder perturbation + a later request.
    if first_failure is not None:
        after = records[first_failure + 1:]
        perturbed = any(r.get("type") == "context_intervention" for r in after) or any(
            r.get("type") == "request" and r.get("format") == "1-degraded" for r in after)
        continued = any(r.get("type") == "request" for r in after)
        if perturbed and continued:
            return ("perturbed_retry",
                    "the perturbation ladder visibly perturbed (degraded-format "
                    "retry and/or context intervention) and the run continued")
        return ("caught_observation",
                "a failure class was caught and returned to the model as an "
                "observation; no recovered action, breaker stop, or visible "
                "ladder perturbation followed in the bounded replay")
    return ("other",
            "no failure occurred during the bounded replay (clean run), or "
            "the run ended without any classifiable failure/recovery event")


# ---------------- the replay run ----------------

def default_cfg(server_url=None, turns=12, **over):
    cfg = dict(gateway.DEFAULTS)
    cfg_file = SRC / "config.json"
    if cfg_file.exists():
        cfg.update(json.loads(cfg_file.read_text(encoding="utf-8")))
    cfg.update({
        "max_iterations": int(turns),
        "wall_clock_budget_hours": 1,
        "error_backoff_base_seconds": 0,
        "error_backoff_max_seconds": 0,
    })
    if server_url:
        cfg["server_url"] = server_url
    cfg.update(over)
    return cfg


def run_replay(context_name, archive_path, home_path, out_dir,
               server_url=None, turns=12, tail_k=50, breaker_index=None,
               cfg_overrides=None, run_loop=True):
    """Reconstruct one context and (unless run_loop=False) run the v2
    loop in the replay home. Writes <name>.replay.json + .md under
    out_dir, both stamped RECONSTRUCTED. Returns the artifact dict."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = default_cfg(server_url, turns, **(cfg_overrides or {}))
    replay_home = out_dir / f"{context_name}-home"
    facts = build_replay_home(home_path, archive_path, replay_home, cfg,
                              breaker_index=breaker_index, tail_k=tail_k)
    artifact = {
        "replay_kind": "RECONSTRUCTED",
        "context": context_name,
        "label": CONTEXTS.get(context_name, {}).get("label", context_name),
        "approximation": APPROXIMATION_NOTE,
        "death_facts": facts,
        "server_url": cfg.get("server_url"),
        "turns_bound": int(turns),
        "tail_k": int(tail_k),
        "run_performed": False,
    }
    if run_loop:
        # First replay turn carries the death-triggering shape: a
        # handover request (ledger event + loop-owned inbox delivery).
        ledger = EventLedger(cfg, replay_home)
        ledger.append("replay_handover_request", replay_kind="RECONSTRUCTED",
                      text=HANDOVER_TRIGGER_TEXT,
                      death_iteration=facts["death_iteration"])
        inbox_mod.OperatorInbox(replay_home, cfg, ledger).submit(
            HANDOVER_TRIGGER_TEXT,
            {"kind": "file_exists", "path": "handover_replay.md", "min_bytes": 1})
        payloads = []
        real_post = gateway.post_completion

        def capturing_post(c, payload):
            payloads.append(json.loads(json.dumps(payload)))
            return real_post(c, payload)

        gateway.post_completion = capturing_post
        run_error = None
        try:
            gateway.run_gateway(cfg, replay_home)
        except Exception as e:  # a driver-level failure is data, not a crash
            run_error = f"{type(e).__name__}: {e}"
        finally:
            gateway.post_completion = real_post
        records = EventLedger(cfg, replay_home).read_all()
        outcome, detail = classify_outcome(
            records, episode_limit=int(cfg.get("episode_limit", 6)))
        if run_error:
            outcome, detail = "other", f"run_gateway raised: {run_error}"
        no_tools = bool(payloads) and all("tools" not in p for p in payloads)
        by_class = {}
        for r in records:
            if r.get("type") == "observation":
                by_class[r.get("class")] = by_class.get(r.get("class"), 0) + 1
            if r.get("type") == "rejected":
                c = "rejected:" + str(r.get("reason_class"))
                by_class[c] = by_class.get(c, 0) + 1
        artifact.update({
            "run_performed": True,
            "outcome": outcome,
            "outcome_detail": detail,
            "run_error": run_error,
            "no_tools_key_asserted": no_tools,
            "requests_captured": len(payloads),
            "ladder": {
                "requests": sum(1 for r in records if r.get("type") == "request"),
                "generations": sum(1 for r in records if r.get("type") == "generation"),
                "attempted": sum(1 for r in records if r.get("type") == "attempted"),
                "executed": sum(1 for r in records if r.get("type") == "executed"),
                "failures_by_class": by_class,
                "context_interventions": sum(1 for r in records if r.get("type") == "context_intervention"),
                "circuit_breaker": any(r.get("type") == "circuit_breaker" for r in records),
                "recovered_action": outcome == "recovered_action",
            },
        })
    json_path = out_dir / f"{context_name}.replay.json"
    json_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=1), encoding="utf-8")
    md_path = out_dir / f"{context_name}.replay.md"
    md_path.write_text(_artifact_md(artifact), encoding="utf-8")
    artifact["artifact_json"] = str(json_path)
    artifact["artifact_md"] = str(md_path)
    return artifact


def _artifact_md(a):
    f = a["death_facts"]
    lines = [
        f"# G0 RECONSTRUCTED replay — {a['context']}",
        "",
        "**RECONSTRUCTED REPLAY** (plan §9.2). " + a["approximation"],
        "",
        "## Death facts (derived from the v1 archive)",
        f"- death iteration: {f['death_iteration']} (breaker at archive record idx {f['breaker_index']})",
        f"- approx tokens at death: {f['approx_tokens_at_death']}",
        f"- failure class sequence of the final spiral: {f['failure_class_sequence']}",
        f"- precursor validation failure: {f['precursor_validation_failure']}",
        f"- handover pending at death: {f['handover_pending_at_death']} "
        f"(spiral began on the handover call: {f['spiral_began_on_handover_call']})",
        f"- archive-tail seed: {a['tail_k']} records requested, {f['tail_seed_records']} carried in",
        "",
    ]
    if a.get("run_performed"):
        lad = a["ladder"]
        lines += [
            "## Replay run (v2 gateway path)",
            f"- outcome: **{a['outcome']}** — {a['outcome_detail']}",
            f"- no request contained a `tools` key: {a['no_tools_key_asserted']} "
            f"({a['requests_captured']} payloads captured)",
            f"- ladder: requests={lad['requests']} generations={lad['generations']} "
            f"attempted={lad['attempted']} executed={lad['executed']} "
            f"interventions={lad['context_interventions']} breaker={lad['circuit_breaker']}",
            f"- failures by class: {json.dumps(lad['failures_by_class'], sort_keys=True)}",
        ]
    else:
        lines.append("## Replay run\n- not performed in this invocation (reconstruction only)")
    return "\n".join(lines) + "\n"


def aggregate_summary(artifacts, out_dir):
    """The ladder recovery across the replays, as data: n=<runs>, NO
    bar — a finding, per plan §9.2."""
    runs = [a for a in artifacts if a.get("run_performed")]
    summary = {
        "replay_kind": "RECONSTRUCTED",
        "n_replays_run": len(runs),
        "bar": None,
        "note": ("Ladder recovery across the G0 replays is reported as a "
                 "finding (n=4 planned, no bar set — plan §9.2). The "
                 "ladder's recovery bar lives in Step 1's stub gate."),
        "outcomes": {a["context"]: a.get("outcome") for a in runs},
        "recovered": sum(1 for a in runs if a.get("outcome") == "recovered_action"),
        "no_tools_key_all": all(a.get("no_tools_key_asserted") for a in runs) if runs else False,
        "contexts": [a["context"] for a in artifacts],
    }
    p = Path(out_dir) / "replay_summary.json"
    p.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="G0 reconstructed-replay driver")
    ap.add_argument("--context", action="append",
                    help="context name (repeatable); default: all with local paths")
    ap.add_argument("--archive", help="archive path (single ad-hoc context)")
    ap.add_argument("--home", help="collected home path (single ad-hoc context)")
    ap.add_argument("--name", default="adhoc", help="ad-hoc context name")
    ap.add_argument("--breaker-index", type=int, default=None)
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--server-url", default=None)
    ap.add_argument("--turns", type=int, default=12)
    ap.add_argument("--tail-k", type=int, default=50)
    ap.add_argument("--facts-only", action="store_true",
                    help="reconstruct + write artifacts without running the loop")
    a = ap.parse_args(argv)
    artifacts = []
    if a.archive and a.home:
        artifacts.append(run_replay(a.name, a.archive, a.home, a.out,
                                    server_url=a.server_url, turns=a.turns,
                                    tail_k=a.tail_k, breaker_index=a.breaker_index,
                                    run_loop=not a.facts_only))
    else:
        names = a.context or [n for n, c in CONTEXTS.items() if c["archive"]]
        for name in names:
            c = CONTEXTS[name]
            if not c["archive"]:
                print(f"{name}: SKIPPED — archive/home paths not supplied "
                      f"(this context's archive is not local; pass --archive/--home)")
                continue
            artifacts.append(run_replay(name, c["archive"], c["home"], a.out,
                                        server_url=a.server_url, turns=a.turns,
                                        tail_k=a.tail_k,
                                        breaker_index=c["breaker_index"],
                                        run_loop=not a.facts_only))
    summary = aggregate_summary(artifacts, a.out)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
