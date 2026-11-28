# On a warm server the MoE expert cache only hurts: no cache is the fastest point on all three models (F-107)

- **Date:** 2026-11-27 (measured)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  fingerprint in force at measurement: 2× Xeon E5-2660 v2
  (AVX-only), 128 GB DDR3-1333, bench card RTX 4000 @41:00.0
  (sm_75, **8192 MiB**), driver 580.178.04, llama.cpp build
  2c192444c (`llama-server`), governor schedutil,
  numa_balancing=1, THP madvise
- **Source record:** Post-burn battery T11, 2026-11-26 →
  2026-11-27 (`T11-result.md`). No sealed predictions exist for
  this leg — T3's calibration FAIL removed their object; the
  leg ran as a plain curve, as filed.

## Question

F-39 (R10, old build, llama-bench-style eval) found the MoE
expert cache to be the dominant one-card lever: decode rising
monotonically from 4.65 (no cache) to 17.71 tok/s at 4096 MiB.
Does that curve reproduce when the measurement basis is the
production one — warm `llama-server` client requests?

## Method

Three models (Qwen3-30B-A3B Q4_K_M; Qwen3.6-35B-A3B
UD-Q4_K_XL; Qwen3-Coder-Next Q4_K_M), each on a fresh server
per visit, caches dropped per visit, ABBA grid
[0, 1024, 2048, 4096, 4096, 2048, 1024, 0] MiB of
`--moe-cache-mib` under `--cpu-moe`, 3 reps × 2 prompts per
visit (256 output tokens, greedy, seed 42, client wall-clock
decode), medians of n=6 per cell. Conditional 8192 MiB visits
fired on all three models. Every visit's server log was
grepped for the upstream #32803 silent-cache-disable line, so
a "cache off" artifact cannot masquerade as a measurement.

## Measured result

Median decode tok/s (long prompt; short prompt in the source):

| Model | cache 0 | 1024 | 2048 | 4096 | 8192 |
|---|---|---|---|---|---|
| 30B-A3B Q4_K_M | **18.63** | 2.25 (0.12×) | 4.69 (0.25×) | 9.65 (0.52×) | allocation fails (rc=1) |
| 35B-A3B UD-Q4_K_XL | **23.36** | 5.01 (0.21×) | 6.68 (0.29×) | 10.23 (0.44×) | allocation fails (rc=1) |
| Coder-Next Q4_K_M | **19.44** | 2.68 (0.14×) | 4.75 (0.24×) | 6.66 (0.34×) | allocation fails (rc=1) |

- **The 1 GiB cliff is real on all three models** — and it is
  not the #32803 silent disable: zero disable lines in any
  visit's log. The cache was on; the cliff is genuine
  small-cache thrash.
- **Recovery is monotone** in cache size on all three models
  and both prompts — the above-cliff half of F-39's shape
  reproduces.
- **F-39's headline does not reproduce on this basis:** the
  no-cache point is the fastest point on all three models —
  1.93× / 2.28× / 2.92× the 4096 point on the long prompt.
  The 4096 recovery fraction falls with model size
  (0.52 / 0.44 / 0.34), consistent with a fixed 4 GiB cache
  covering a shrinking share of a growing expert working set.
- **8192 MiB is infeasible on all three models** (server exit
  rc=1 at allocation, ×3) — F-44's cache ceiling replicates
  on this build; 4096 is the largest feasible cache.
- Cross-check: T12's ncmoe48 arm (the same all-experts-on-CPU
  shape as cache 0) opened at 20.07 / 19.17 tok/s on the same
  model and card within the hour — within ~3% of this leg's
  cache-0 anchor (19.59 / 18.63). Two independent runners
  agree.
- Rider (expert-miss stall share at the recommended size):
  0.0% — the pre-registered ≥40% gate for a follow-on
  expert-pinning study does **not** open.

## Verdict

**F-39's "cache is the lever" guidance is method-bound.** It
measured cold bench eval on the old build; on the warm-serving
basis the fleet actually runs, the cache never pays at any
feasible size. Production guidance from this leg: warm MoE
seats run `--cpu-moe` with **no expert cache**; if a cache is
ever configured, never 1024 (the cliff) and never above 4096
(infeasible). Any future citation of F-39's 17.71 tok/s must
carry its method beside this curve.
