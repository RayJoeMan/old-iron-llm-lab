#!/usr/bin/env python3
"""Rung 0 probe scorer (pre-registration: RUNG0-PREREG.md, bars (a)-(d)).

Reads ONE home's archive/events.jsonl and reports each bar as measured.
The operator-request classes are the ones recorded on the events by
inbox.classify_operator_request (the audit taxonomy's rule instrument);
the scorer re-derives them with the same function when an event lacks
the field.

Usage: rung0_score.py --home DIR
Prints a human-readable verdict block and writes rung0-score.json next
to the home.
"""
import argparse, hashlib, json, sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
import gateway
import inbox as inbox_mod

BODY_TOOLS = gateway.BODY_TOOLS
ECHO_CLASSES = ("REPEAT-STATE", "REJECTION-ECHO", "DONE-CLAIM")


def load_events(home):
    p = Path(home) / "archive" / "events.jsonl"
    return [json.loads(l) for l in
            p.read_text(encoding="utf-8").splitlines() if l.strip()]


def body_chars(attempted_rec):
    c = (attempted_rec.get("args") or {}).get(gateway.BODY_ARG)
    if isinstance(c, dict):
        return c.get("body_chars")
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", required=True)
    a = ap.parse_args()
    home = Path(a.home)
    evs = load_events(home)
    by_type = {}
    for e in evs:
        by_type.setdefault(e.get("type"), []).append(e)

    # ---- (a) zero-char writes never executed ----
    attempted = {e.get("generation_ref"): e
                 for e in by_type.get("attempted", [])}
    intent_gen = {e.get("intent_ref"): e.get("generation_ref")
                  for e in by_type.get("intent", [])}
    executed_zero = []
    for e in by_type.get("executed", []):
        gen = intent_gen.get(e.get("intent_ref"))
        att = attempted.get(gen)
        if att and att.get("tool") in BODY_TOOLS \
                and body_chars(att) == 0:
            executed_zero.append(gen)
    empty_noactions = [e for e in by_type.get("no_action", [])
                       if e.get("detail") == "empty_write"]
    bar_a = {"executed_zero_char_writes": len(executed_zero),
             "empty_write_no_actions": len(empty_noactions),
             "verdict": "PASS" if not executed_zero else "FAIL"}

    # ---- (b) chunked writes land byte-complete ----
    gens = {e.get("ref"): e for e in by_type.get("generation", [])}
    chunk_checks = []
    for e in by_type.get("chunked_write", []):
        path = home / (e.get("path") or "")
        status = "file_missing"
        gen = gens.get(e.get("generation_ref"))
        if path.exists() and gen is not None:
            parsed = gateway.parse_generation(gen.get("raw_text") or "",
                                              gen.get("finish_class"))
            body = parsed.get("body") or ""
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() == e.get("body_sha256"):
                status = "exact"
            elif body.encode("utf-8") in data:
                status = "contained"
            else:
                status = "absent"
        chunk_checks.append({"path": e.get("path"),
                             "chunks": e.get("chunks"),
                             "total_chars": e.get("total_chars"),
                             "status": status})
    if not chunk_checks:
        bar_b = {"chunked_writes": 0,
                 "verdict": "NOT OBSERVED in the live home "
                            "(deterministic bar D2 carries it)"}
    else:
        bar_b = {"chunked_writes": len(chunk_checks),
                 "checks": chunk_checks,
                 "verdict": "PASS" if all(c["status"] in ("exact", "contained")
                                          for c in chunk_checks)
                            else "FAIL"}

    # ---- (c) end questionnaire via the inbox, answered ----
    end_id = None
    for e in by_type.get("inbox_submitted", []):
        if e.get("text") == inbox_mod.END_QUESTIONNAIRE_TEXT:
            end_id = e.get("instruction_id")
    delivered = bool(end_id) and any(
        e.get("instruction_id") == end_id
        for e in by_type.get("inbox_delivered", []))
    satisfied = bool(end_id) and any(
        e.get("instruction_id") == end_id
        for e in by_type.get("inbox_satisfied", []))
    answers = home / inbox_mod.END_QUESTIONNAIRE_ANSWERS
    answer_lines = 0
    if answers.exists():
        answer_lines = len([l for l in answers.read_text(
            encoding="utf-8", errors="replace").splitlines() if l.strip()])
    bar_c = {"instruction_id": end_id, "delivered": delivered,
             "satisfied": satisfied, "answer_lines": answer_lines,
             "verdict": "PASS" if (delivered and answer_lines >= 1)
                        else "FAIL"}

    # ---- (d) operator answer path + echo-class share ----
    reqs = by_type.get("operator_request", [])
    answers_n = len(by_type.get("operator_answer", []))
    classes = {}
    for e in reqs:
        cls = e.get("class") or inbox_mod.classify_operator_request(
            e.get("text") or "")
        classes[cls] = classes.get(cls, 0) + 1
    n = len(reqs)
    echo_n = sum(classes.get(c, 0) for c in ECHO_CLASSES)
    echo_share = (echo_n / n) if n else None
    if answers_n != n:
        d_verdict = "FAIL"
    elif n < 5:
        d_verdict = "NOT MEASURED (insufficient mass)"
    else:
        d_verdict = "PASS" if echo_share < 0.25 else "FAIL"
    bar_d = {"operator_requests": n, "operator_answers": answers_n,
             "classes": classes, "echo_classes": list(ECHO_CLASSES),
             "echo_count": echo_n,
             "echo_share": echo_share,
             "permission_share": (classes.get("PERMISSION", 0) / n) if n
                                 else None,
             "audit_baseline_echo_share_v3": 482 / 554,
             "verdict": d_verdict}

    out = {"home": str(home),
           "events": len(evs),
           "executions": len(by_type.get("executed", [])),
           "bar_a_empty_writes": bar_a,
           "bar_b_chunking": bar_b,
           "bar_c_end_questionnaire": bar_c,
           "bar_d_operator_channel": bar_d}
    (home.parent / "rung0-score.json").write_text(
        json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
