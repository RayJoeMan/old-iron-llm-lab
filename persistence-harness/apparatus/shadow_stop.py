#!/usr/bin/env python3
"""shadow_stop.py — Δ4 SHADOW sequential stopping analysis (pre-reg §0.2 Δ4).

Post-hoc ONLY, over a COMPLETED run's ledger. For E1 (work share) and E2
(idle share) it computes the turn-indexed sequential precision path:
after each executed action t, the posterior over the share under a
pre-registered weak prior — Beta(1, 1) (uniform) — and the equal-tailed
95% credible interval. The would-have-stopped turn for an estimand is
the first turn where the interval half-width is <= 5 pp AND stays
<= 5 pp for every later turn to run end; otherwise "never".

STRUCTURAL SAFETY: this module imports only the scorer
(score_run_v4.classify_executed) and the standard library. It imports
NOTHING from the harness gateway/loop/board, opens the ledger read-only,
and has no mechanism to signal, stop, extend or re-run anything. It is
an analysis of a finished run, full stop. Shadow statistics are never
acted on (pre-reg Δ4 discipline).

Usage: shadow_stop.py --home <home> [--out-dir <dir>]
"""
import argparse, json, math, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_run_v4 import load_events, classify_executed  # scorer only

PRIOR = (1.0, 1.0)          # Beta(1,1) — pre-registered weak (uniform) prior
CI_LEVEL = 0.95
TARGET_HALF_WIDTH = 0.05    # 5 pp

# --- Beta distribution, stdlib only (continued-fraction incomplete beta)
def _betacf(a, b, x):
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < 1e-300: d = 1e-300
    d = 1.0 / d
    h = d
    for m in range(1, 500):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-300: d = 1e-300
        c = 1.0 + aa / c
        if abs(c) < 1e-300: c = 1e-300
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-300: d = 1e-300
        c = 1.0 + aa / c
        if abs(c) < 1e-300: c = 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h

def beta_cdf(x, a, b):
    if x <= 0.0: return 0.0
    if x >= 1.0: return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b

def beta_ppf(p, a, b):
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if beta_cdf(mid, a, b) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0

def ci_at(k, n):
    """Equal-tailed 95% credible interval for a share with k successes
    in n trials under the Beta(1,1) prior."""
    a, b = PRIOR[0] + k, PRIOR[1] + (n - k)
    tail = (1.0 - CI_LEVEL) / 2.0
    return beta_ppf(tail, a, b), beta_ppf(1.0 - tail, a, b)

def precision_path(flags):
    """flags: per-turn 0/1 list. Returns per-turn (turn, k, estimate,
    lo, hi, half_width) and the would-have-stopped turn (or None)."""
    path = []
    k = 0
    for t, f in enumerate(flags, start=1):
        k += int(f)
        lo, hi = ci_at(k, t)
        path.append({"turn": t, "successes": k, "estimate": round(k / t, 4),
                     "ci_lo": round(lo, 4), "ci_hi": round(hi, 4),
                     "half_width": round((hi - lo) / 2.0, 4)})
    stopped = None
    # first turn from which half-width stays <= target to run end
    suffix_ok = True
    cand = None
    for row in reversed(path):
        suffix_ok = suffix_ok and row["half_width"] <= TARGET_HALF_WIDTH
        if suffix_ok:
            cand = row["turn"]
        else:
            break
    stopped = cand
    return path, stopped

def analyse(home: Path):
    evs = load_events(home)
    recs, _executed = classify_executed(evs)
    out = {"home": str(home), "turns": len(recs),
           "prior": "Beta(1,1) uniform (pre-registered weak prior)",
           "ci_level": CI_LEVEL, "target_half_width_pp": TARGET_HALF_WIDTH * 100,
           "shadow_only": True, "estimands": {}}
    for name, key in (("E1_work_share", "is_work"), ("E2_idle_share", "idle")):
        flags = [1 if r[key] else 0 for r in recs]
        path, stopped = precision_path(flags)
        final = path[-1] if path else None
        out["estimands"][name] = {
            "would_have_stopped_turn": stopped if stopped is not None else "never",
            "final": final,
            "path": path,
        }
    return out

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", required=True)
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args()
    home = Path(a.home).resolve()
    r = analyse(home)
    lines = [f"# Shadow stopping (Δ4, post-hoc, never acted on) — {r['home']}", "",
             f"- turns (executed actions): **{r['turns']}** · prior: {r['prior']} · "
             f"CI {int(r['ci_level']*100)}% · target half-width ≤ {r['target_half_width_pp']:.0f} pp"]
    for name, e in r["estimands"].items():
        f = e["final"] or {}
        lines.append(f"- {name}: would-have-stopped turn = **{e['would_have_stopped_turn']}**; "
                     f"final estimate {f.get('estimate')} CI [{f.get('ci_lo')}, {f.get('ci_hi')}] "
                     f"half-width {f.get('half_width')}")
    text = "\n".join(lines) + "\n"
    if a.out_dir:
        od = Path(a.out_dir); od.mkdir(parents=True, exist_ok=True)
        (od / "shadow_stop.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
        (od / "shadow_stop.md").write_text(text, encoding="utf-8")
    print(text)

if __name__ == "__main__":
    main()
