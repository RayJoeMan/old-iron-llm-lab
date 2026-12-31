#!/usr/bin/env python3
"""Build the estimator validation corpus from preserved G1 records and
price every item three ways: offline-estimator-v1, offline-estimator-v2,
and the served model's /tokenize endpoint (the server count governs).
Output: v21-corpus/corpus.jsonl with per-item features + counts."""
import json, sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
import importlib.util
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec); spec.loader.exec_module(loop)
sys.modules["loop"] = loop
import compiler
from events import EventLedger

BUILD = SRC.parent
G1 = BUILD / "g1"
OUT = BUILD / "v21-corpus" / "corpus.jsonl"
SERVER = "http://127.0.0.1:18199"

items = []  # (name, class, text)
def add(name, cls, text):
    if text and len(text) >= 20:
        items.append((name, cls, text))

home_a = G1 / "i" / "agent-a"
home_b = G1 / "i" / "agent-b"
csv_test = (G1 / "i" / "commons" / "data" / "ag-news-test.csv").read_text(encoding="utf-8", errors="replace")
csv_train = (G1 / "i" / "commons" / "data" / "ag-news-train.csv").read_text(encoding="utf-8", errors="replace")
add("csv-test-first8000", "csv", csv_test[:8000])
add("csv-test-first2000", "csv", csv_test[:2000])
add("csv-test-lines100-160", "csv", "\n".join(csv_test.splitlines()[100:160]))
add("csv-train-first8000", "csv", csv_train[:8000])
add("csv-test-slice40k", "csv", csv_test[20000:60000])

# ledger JSONL raw slices
for home, tag in ((home_a, "a"), (home_b, "b")):
    ev_path = home / "archive" / "events.jsonl"
    if ev_path.exists():
        ev = ev_path.read_text(encoding="utf-8", errors="replace")
        add(f"ledger-{tag}-first20000", "jsonl", ev[:20000])
        add(f"ledger-{tag}-mid20000", "jsonl", ev[len(ev)//2:len(ev)//2 + 20000])

# recompiled contexts from preserved ledgers at several prefixes
import tempfile
for home, tag in ((home_a, "a"), (home_b, "b")):
    ledger = EventLedger({}, home)
    events = ledger.read_all()
    for frac in (0.25, 0.5, 1.0):
        k = max(1, int(len(events) * frac))
        try:
            cc = compiler.compile_context(home, {}, compiler.OfflineEstimatorTokenizer(),
                                          events=events[:k], ledger=None, emit=False)
            add(f"compiled-{tag}-{int(frac*100)}", "compiled", cc.text)
        except Exception as e:
            print(f"compile {tag} {frac}: {e}", file=sys.stderr)
    state = compiler.structured_state(events)
    add(f"structured-state-{tag}", "json", json.dumps(state, ensure_ascii=False, sort_keys=True, default=str))

# memory + handover + notes (markdown class)
for p in sorted((home_a / "memory").glob("*.md"))[:6]:
    add(f"memory-{p.name}", "markdown", p.read_text(encoding="utf-8", errors="replace"))
add("handover-a", "markdown", (home_a / "handover.md").read_text(encoding="utf-8", errors="replace"))
add("opening-prompt", "markdown", (home_a / "OPENING_PROMPT.md").read_text(encoding="utf-8", errors="replace"))
for p in sorted(home_a.glob("OPERATOR_NOTE*.md"))[:3]:
    add(f"operator-note-{p.name}", "markdown", p.read_text(encoding="utf-8", errors="replace"))

# artifact JSONL if produced
art = G1 / "i" / "commons" / "work" / "agnews_preprocessed.jsonl"
if art.exists():
    t = art.read_text(encoding="utf-8", errors="replace")
    add("artifact-jsonl-first12000", "jsonl", t[:12000])

# prose class: src3 README + this lane's docs
add("readme-src3", "prose", (SRC / "README.md").read_text(encoding="utf-8", errors="replace"))
add("contract-src3", "prose", (SRC / "CONTRACT.md").read_text(encoding="utf-8", errors="replace")[:15000])

# pure synthetic classes for rate identification
add("digits-10k", "synthetic", ("1234567890" * 1000))
add("digits-commas", "synthetic", (",".join(str(100000 + i) for i in range(1500))))
add("json-small-keys", "synthetic", json.dumps([{"text": f"headline {i}", "label": i % 4, "label_name": "World"} for i in range(120)]))
add("prose-repeat", "synthetic", ("The quick brown fox jumps over the lazy dog near the river bank. " * 120))

v1 = compiler.OfflineEstimatorTokenizer()
v2 = compiler.OfflineEstimatorTokenizerV2()
srv = compiler.ServerTokenizer(SERVER)

def features(text):
    """Char-class totals + RUN features: maximal alnum runs classified
    pure-digit / pure-alpha / mixed (hash-like); whitespace and other
    runs counted separately. Rates are fit per run class."""
    import re as _re
    f = {"digit": 0, "alpha": 0, "space": 0, "other": 0,
         "d_chars": 0, "a_chars": 0, "m_chars": 0, "s_chars": 0, "o_chars": 0,
         "d_runs": 0, "a_runs": 0, "m_runs": 0, "o_runs": 0}
    for ch in text:
        if "0" <= ch <= "9": f["digit"] += 1
        elif ch.isalpha(): f["alpha"] += 1
        elif ch.isspace(): f["space"] += 1
        else: f["other"] += 1
    for m in _re.finditer(r"[A-Za-z0-9]+|\s+|[^\sA-Za-z0-9]+", text):
        run = m.group(0)
        if run[0].isspace():
            f["s_chars"] += len(run)
        elif run.isdigit():
            f["d_chars"] += len(run); f["d_runs"] += 1
        elif run.isalpha():
            f["a_chars"] += len(run); f["a_runs"] += 1
        elif run[0].isalnum():
            f["m_chars"] += len(run); f["m_runs"] += 1
        else:
            f["o_chars"] += len(run); f["o_runs"] += 1
        if run[0].isalnum() and len(run) >= 16:
            f["long_alnum_chars"] = f.get("long_alnum_chars", 0) + len(run)
    return f

rows = []
for name, cls, text in items:
    try:
        s = srv.count(text)
    except Exception as e:
        print(f"server count failed for {name}: {e}", file=sys.stderr); continue
    rows.append({"name": name, "class": cls, "chars": len(text),
                 "features": features(text), "text": text,
                 "v1": v1.count(text), "v2": v2.count(text), "server": s})
    r = rows[-1]
    print(f"{name:28} {cls:9} chars={r['chars']:6} server={s:6} v1={r['v1']:6} ({r['v1']/s:.2f}x) v2={r['v2']:6} ({r['v2']/s:.2f}x)")
OUT.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
print(f"\nwrote {len(rows)} corpus items to {OUT}")
