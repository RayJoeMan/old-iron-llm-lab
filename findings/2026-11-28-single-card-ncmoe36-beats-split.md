# One card with `--n-cpu-moe 36` beats the only loadable dual-card 30B split — the split is not a production shape on 2× 8 GiB (F-108)

- **Date:** 2026-11-28 (gate decided; sweep measured
  2026-11-27)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  2× Xeon E5-2660 v2 (AVX-only), 128 GB DDR3-1333, RTX 4000
  cards of **8192 MiB** (sm_75), driver 580.178.04, llama.cpp
  build 2c192444c, governor schedutil, numa_balancing=1,
  THP madvise
- **Source record:** Post-burn battery T12 (sweep + replay,
  `T12-result.md`) judged at the T16 split-reference session
  (`T16-result.md`, gate addendum filed in T12).

## Question

For the 30B MoE on one 8 GiB card, how many expert layers
should stay on the GPU (`--n-cpu-moe N`) — and does the best
single-card shape hold up against a dual-card layer split
under a pre-registered gate (decode ≥0.85× the split at both
prompt lengths, 8K prefill ≥0.80×)?

## Method

Sweep on one RTX 4000 (Qwen3-30B-A3B Q4_K_M, 256 output
tokens, ABBA grid, medians of 2 visits × 3 reps), then a
24-item drafting replay of the two feasible arms. The gate
was decided in a separate session (T16) against same-day
split references: 5 interleaved reps per arm, `-sm layer`,
`-t 4` (the F-37 launch shape), prompts of 513 and 8,193
tokens, timings-based rates — reported under both the
same-session pairing and the sweep's original numbers,
because CPU-MoE rates are thread-bound (see below).

## Measured result

**Sweep (single card):**

| arm | decode short | decode 8K-filled | prefill 8K | status |
|---|---|---|---|---|
| ncmoe48 (= `--cpu-moe`) | 20.08 | 19.00 | 157.9 | measured |
| **ncmoe36** | **24.20** | **23.01** | **203.2** | measured — best |
| ncmoe24 / 12 / 0 | — | — | — | allocation fails (rc=1) |

Feasibility is the first finding: on an 8192 MiB card only
ncmoe ≥36 fits the 30B — 24 layers of experts on the GPU
(~9.3 GB) already exceeds the card beside the dense weights
and KV. The sweep's lower half is not slow, it is impossible
on this card class. Replay: ncmoe36 validated 24/24 at
**25.8 items/h** vs ncmoe48's 19.9 (1.30× workload gain —
larger than the 1.21× token-level gain, because prefill
share amplifies it).

**The gate (T16):** the pure layer split of the 30B does not
load on this build and these cards — `llama_model_load`
fails with "unable to allocate CUDA0 buffer" (17.3 GiB model
across 16.2 GiB of VRAM). The only dual-card 30B arrangement
this hardware admits is layer + cpu-moe (decode 10.90 short /
10.75 fill8k, 8K prefill 109.2). Against it:

| pairing | short dec | fill8k dec | fill8k prefill | verdict |
|---|---|---|---|---|
| same-session re-check | 1.31× | 1.21× | 2.24× | **PASS** |
| sweep's original numbers | 2.22× | 2.14× | 1.86× | **PASS** |

Bars were 0.85× / 0.85× / 0.80×. The session's control
carries one recorded marginal breach (the 30B fallback arm's
short-decode spread, 9.2% vs an 8% bar); the gate margins
exceed that spread by an order of magnitude, and the
worst-case rep pairing still passes at ~1.19×.

**Thread sensitivity (material):** every CPU-MoE number in
the gate session was taken at `-t 4` and reads roughly half
of the production-thread-configuration numbers (ncmoe48:
10.9 vs 20.08 tok/s). CPU-expert decode is thread-bound;
cross-session comparisons must control thread count or use
same-session pairings — the gate did both.

## Verdict

**GATE PASS — ncmoe36 is the production shape for the 30B on
this hardware.** The single card is not merely within
tolerance of the split; it beats the only loadable split
arrangement outright, because the split pays cross-card
synchronization for CPU-resident experts while gaining
nothing. The dual-card 30B split is not a production shape
on 2× 8192 MiB cards. (What this does to F-38's published
split figure is filed as a provenance correction, F-113.)
