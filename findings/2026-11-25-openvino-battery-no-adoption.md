# OpenVINO on AVX2 laptop silicon: three legs, zero adoption-grade results (F-114)

- **Date:** 2026-11-25 (measured)
- **Platform:** Mint — see `platforms/mint.md`; ASUS ROG
  GL752VW, i7-6700HQ (AVX2, 4c/8t), 32 GB DDR4-2400,
  GTX 960M 2 GB; OpenVINO 2026.4.1 in a dedicated venv.
  Fortress untouched (OpenVINO floors at AVX2; the Fortress
  Xeons are AVX-only). All bars are same-day ratios against
  same-day baselines, by design.
- **Source record:** OpenVINO battery run report,
  2026-11-25 (`openvino-battery-2026-11-25.md`), under its
  frozen pre-registration; filed in the working program as
  Mint TUNING #306–#308. The embeddings leg is strengthened
  by the Mint test chain's real-corpus rematch (2026-11-25,
  `mint-followup-tests-2026-11-25.md`), cited below.

## Leg 1 — embeddings rematch, with the retrieval gate owed since Nov 18

Frozen 25-query retrieval set over the 200-text corpus
(rule-derived relevance; a structured discrimination
spot-check, not a natural-language benchmark — the
limitation is part of the record):

| Arm | Dim | Batch-32 (texts/s) | Recall@10 |
|---|---|---|---|
| Ollama nomic-embed-text (incumbent) | 768 | 27.91 | **0.692** |
| OpenVINO bge-base FP32 | 768 | 33.89 (1.21×) | 0.684 |
| OpenVINO bge-small FP32 | 384 | 127.02 (4.55×) | 0.598 |
| OpenVINO bge-small INT8 | 384 | 109.50 | 0.608 |
| OpenVINO bge-base INT8 | 768 | 28.62 | 0.684 |

The dimension-matched arm passes the quality clause (0.684
vs 0.692, within 2 points) and **fails the ≥3× throughput
clause decisively** (1.21×). The small arm fails both
clauses (4.55× vs the ≥5× bar; recall 9.4 points below the
incumbent). Both INT8 arms are *slower* than their FP32
twins. **No adoption recommendation.** The same-day
real-corpus rematch in the test chain lands all five arms
within 1.6 points of recall@10 (~0.53) with the challengers
at 0.30× and 1.00× of the incumbent's batch throughput
against ≥3× / ≥5× bars — the NOT ADOPT stands, strengthened.

## Leg 2 — OpenVINO GenAI small-LLM CPU decode

Frozen prompt pair, greedy, 256-token cap, medians of 3.
Decode tok/s (drafting / judge), qwen3:4b: llama.cpp CPU
6.52 / 6.09 · Ollama (default hybrid placement) 6.47 / 6.16
· GenAI FP16 2.46 / 2.43 · GenAI INT4 **3.81 / 3.78**. The
best GenAI arm is **0.58× llama.cpp** against a ≥1.5× bar —
**FAIL by a wide margin.** GenAI's prompt path is ~20×
llama.cpp-pure-CPU (filed as an observation; the frozen bar
is a decode bar — and see F-115 for what a later audit did
to warm-prefill claims in this family). The llama-3.2 arm
closes as **not measurable**: its GenAI export stops after
exactly 1 token on both frozen prompts in both precisions,
a long-prompt pathology in the export/tokenizer path,
documented with controls. Thread scaling saturates at the
4 physical cores; a 10-minute soak shows no thermal
degradation (3.85 → 3.82 tok/s).

## Leg 3 — YOLO CPU export

Fleet YOLO11n, 60 frozen production frames, agreement vs
the torch-CPU oracle (same class, IoU ≥ 0.5; 559 oracle
detections): OpenVINO FP32 84.94 ms/img (**1.29×**),
agreement recall 0.9213 / precision 1.0000; FP16 1.26×,
same agreement; INT8 62.99 ms/img (1.73×) with agreement
collapsed to 0.6082 / 0.6489 — below the 95% smoke kill
line. The bar (≥2× at ≥98% agreement): **no arm qualifies.**
Footnote: the 960M already in the box runs the same model
at 19.0 ms/img — 3.3× faster than the best CPU arm.

## Verdict

**NOT ADOPTED — 0-for-3.** No leg produced an
adoption-grade result under its pre-registered bar, and
nothing was promoted or switched in production. On this
AVX2 laptop silicon, OpenVINO's embedding speed does not
survive its quality gate, its GenAI decode is slower than
the fleet's llama.cpp path, and its YOLO INT8 export path
damages the quantized model. The incumbent lanes stay.
