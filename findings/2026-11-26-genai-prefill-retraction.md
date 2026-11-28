# RETRACTION — the GenAI warm-prefill advantage was a last-prompt cache hit; fresh-content prefill is llama.cpp-class (F-115)

- **Date:** 2026-11-26 (audit measured; retraction filed
  the same day)
- **Platform:** Mint — see `platforms/mint.md`; i7-6700HQ
  (AVX2), 32 GB; OpenVINO GenAI INT4 IR retained from the
  original measurement; llama.cpp CPU arms `-ngl 0`,
  prompt cache off
- **Source record:** Mint test chain item 7
  (`mint-test-chain-2026-11-25.md`), filed as a correction
  addendum to the follow-up report whose numbers it audits
  (`mint-followup-tests-2026-11-25.md`).

## What is being retracted

A follow-up measurement had reported OpenVINO GenAI warm
prefill at 450 tok/s (512 tokens) rising to 4,403 tok/s
(8,192) — 23× to 368× llama.cpp — implying ~35 TFLOPS on a
~0.4 TFLOPS-peak CPU. That arithmetic was challenged, and
this audit was run to answer one question: was the warm
time-to-first-token a prefix-cache hit on the identical
repeated prompt?

## The audit

Same instrument as the original (perf-metrics TTFT, greedy,
16 new tokens). Prompts are token slices of a frozen
89,913-token source; "fresh" slices use offsets disjoint
from the original ladder's prefixes and were never
previously run. Arms include jittered lengths, a
prefix-caching-DISABLED control, and a cache-dir cold
restart in a second process.

| Measurement | TTFT | implied prefill |
|---|---|---|
| GenAI warm prompt, 1st run (compile + prefill) | 128.7 s | 15.9 tok/s |
| GenAI same prompt, immediate repeat | **2.03 s** | 1,010 tok/s |
| GenAI **fresh** 2,048 ×5 — median | **112.7 s** | **18.2 tok/s** |
| GenAI jittered 1,913–2,093 ×5 — median | 109.3 s | ~18.2 tok/s |
| GenAI **fresh** 512 ×3 — median | 26.9 s | 19.0 tok/s |
| GenAI warm prompt again, after other prompts | 112.9 s | 18.1 tok/s |
| GenAI, prefix caching DISABLED: identical repeat | 113.4 s | 18.1 tok/s |
| GenAI cache-dir cold restart, process 2 | 124.9 s | 16.4 tok/s |
| llama.cpp **fresh** 2,048 ×3 — median | 118.1 s | 17.3 tok/s |
| llama.cpp **fresh** 512 ×2 — median | 26.2 s | 19.6 tok/s |

## Verdict

**The niche does not stand; the retraction kill fired.**
Fresh-content 2,048-token ratio vs the best llama.cpp arm:
**1.05×**, against a ≥3× bar. The mechanism is proven three
ways: (1) the identical prompt repeated immediately costs
2.03 s, but the same prompt after intervening prompts costs
the full 112.9 s — the stateful pipeline's cache holds the
last prompt only; (2) with prefix caching explicitly
disabled, the identical repeat costs 113.4 s — no hit at
all; (3) a cache-dir cold restart does not rescue the
second run (124.9 s). The ladder's "compile" times were the
true prefill (~16–23 tok/s class) and its "warm" times were
cache hits. **GenAI's real prefill on this CPU is
llama.cpp-class, ~18 tok/s.** The one genuine advantage
that survives: repeat-serving the *same* long prompt is
~2 s — a shape no fleet workload currently has. The
follow-on item that depended on the niche was cancelled by
the same kill.
