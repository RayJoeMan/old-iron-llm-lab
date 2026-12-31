#!/usr/bin/env python3
"""Fit offline-estimator-v2's run-class rates against the corpus'
server counts. Model: tokens ~ rd*d + ra*a + rm*m + rs*s + ro*o over
maximal run classes (pure-digit / pure-alpha / mixed-alnum /
whitespace / other). Reports the full-corpus fit and three stratified
holdout folds (validate on items the fit never saw)."""
import json
from pathlib import Path
import numpy as np

CORPUS = Path(__file__).resolve().parent.parent / "v21-corpus" / "corpus.jsonl"
rows = [json.loads(l) for l in CORPUS.read_text(encoding="utf-8").splitlines()]
FEATS = ["d_chars", "a_chars", "m_chars", "s_chars", "o_chars"]

def design(rs):
    return np.array([[r["features"][f] for f in FEATS] for r in rs], dtype=float)

def nnls_fit(X, y):
    try:
        from scipy.optimize import nnls
        coef, _ = nnls(X, y)
        return coef
    except ImportError:
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
        return np.maximum(coef, 0.0)

def evaluate(coef, rs, label):
    pred = design(rs) @ coef
    fails, lo, hi = [], 9e9, 0.0
    for r, p in zip(rs, pred):
        ratio = p / r["server"]
        lo, hi = min(lo, ratio), max(hi, ratio)
        if ratio > 1.10 or ratio < 0.95:
            fails.append((r["name"], round(float(ratio), 3), r["server"]))
    print(f"{label}: n={len(rs)} range [{lo:.3f}, {hi:.3f}] fails={fails}")
    return fails

y = np.array([r["server"] for r in rows], dtype=float)
coef = nnls_fit(design(rows), y)
print("full-corpus rates: " + ", ".join(f"{f}={c:.4f}" for f, c in zip(FEATS, coef)))
evaluate(coef, rows, "  full-corpus")

by_class = {}
for i, r in enumerate(rows):
    by_class.setdefault(r["class"], []).append(i)
for fold in range(3):
    val_idx = sorted(i for idxs in by_class.values() for i in idxs[fold::3])
    fit_idx = sorted(set(range(len(rows))) - set(val_idx))
    c = nnls_fit(design([rows[i] for i in fit_idx]),
                 np.array([rows[i]["server"] for i in fit_idx], dtype=float))
    evaluate(c, [rows[i] for i in val_idx], f"  holdout fold {fold}")
    evaluate(c, [rows[i] for i in fit_idx], f"  fit fold {fold}    ")
