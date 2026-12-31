#!/usr/bin/env python3
"""Estimator validation: the SHIPPED offline-estimator-v2 (imported
from compiler.py) is re-priced against the corpus' recorded server
counts (build_v21_corpus.py priced every item's text with the served
model's /tokenize endpoint; corpus at ../v21-corpus/corpus.jsonl,
texts stored so this test needs no server).

Pre-registered bars (lane progress file, Dec 28, 2026, as amended
there the same day): items with server count >= 500 tokens -- the
range every fit-gate / budget decision operates in -- must land
within [0.95, 1.10] of the server count on EVERY item (the v1 failure
magnitude, 0.43x on the recorded arm (i)-B payload, must not recur).
Sub-500-token items: absolute error <= 25 tokens (token-boundary
noise dominates there; immaterial to any gate).

Run: python3 test_v21_estimator.py
"""
import json, sys, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
import importlib.util
spec = importlib.util.spec_from_file_location("loop", SRC / "loop.py")
loop = importlib.util.module_from_spec(spec); spec.loader.exec_module(loop)
sys.modules["loop"] = loop
import compiler

CORPUS = SRC.parent / "v21-corpus" / "corpus.jsonl"


class EstimatorCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [json.loads(l) for l in CORPUS.read_text(encoding="utf-8").splitlines()]
        cls.v2 = compiler.OfflineEstimatorTokenizerV2()

    def test_corpus_size(self):
        self.assertGreaterEqual(len(self.rows), 30)

    def test_gate_range_items_within_bars(self):
        bad = []
        for r in self.rows:
            if r["server"] < 500:
                continue
            ratio = self.v2.count(r["text"]) / r["server"]
            if ratio < 0.95 or ratio > 1.10:
                bad.append((r["name"], round(ratio, 3), r["server"]))
        self.assertEqual(bad, [])

    def test_small_items_absolute_error(self):
        worst = 0
        for r in self.rows:
            if r["server"] < 500:
                worst = max(worst, abs(self.v2.count(r["text"]) - r["server"]))
        print(f"sub-500-token items: worst absolute error {worst} tokens")
        self.assertLessEqual(worst, 25)

    def test_digit_dense_never_v1_class_undercount(self):
        for name in ("digits-10k", "digits-commas"):
            r = next(x for x in self.rows if x["name"] == name)
            self.assertGreaterEqual(self.v2.count(r["text"]) / r["server"], 0.95)


if __name__ == "__main__":
    unittest.main(verbosity=2)
