# CPU routing for the VERIFY workload fails — and the same model on a bench RTX runs the workload 4.7× faster than the deployed seat (F-109)

- **Date:** 2026-11-28 (measured 2026-11-27 → 2026-11-28)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  2× Xeon E5-2660 v2 (AVX-only), 128 GB DDR3-1333, four
  **8192 MiB** GPUs (M4000 sm_52 = deployed VERIFY seat;
  RTX 4000 sm_75 ×3), driver 580.178.04, llama.cpp build
  2c192444c + Ollama, governor schedutil, numa_balancing=1,
  THP madvise
- **Source record:** Post-burn battery T14 (`T14-result.md`).
  One registered clause ("zero newly false-accepted
  criticals") is **unscorable as registered** — the VERIFY
  freeze carries no gold labels; validation throughout is the
  mechanical first-line verdict check, compounded by the
  think-budget effect filed as F-112.

## Question

Should VERIFY and drafting traffic be routed to CPU regimes
(a plain CPU instance, or a numactl-pinned per-socket cell)
instead of the deployed GPU seat? A CPU routing rule required
a median ≥15% lower than the current route, a paired lower
bound >1.00×, p95 no worse, and task-success non-inferiority.

## Method

The model of record (Qwen3-8B Q4_K_M, one weights blob,
served identically across arms) replayed over a frozen
12-row VERIFY set (8 unique items — 4 rows are duplicates)
and a frozen 24-item drafting set, under two load shapes
(1 and 4), two cells per arm per shape. Arms: the deployed
seat (Ollama on the M4000), CPU llama-server, pinned CPU
cell, llama-server on the bench RTX, Ollama on the bench
RTX, and the RTX under a registered companion load.

## Measured result

VERIFY, shape 1 (items/h · median s · validated of 12):

| arm | items/h | median | validated |
|---|---|---|---|
| control (deployed M4000 seat) | 88.2 / 90.9 | 41.22 / 40.08 | 8 / 9 |
| cpu | 39.0 / 38.9 | 94.13 / 94.15 | 9 / 9 |
| cpu-cell (pinned) | 36.8 | 99.09 | 9 |
| **rtx-llama (bench RTX)** | **420.4 / 415.0** | **8.98 / 9.04** | 8 / 8 |
| rtx-ollama | 146.2 / 91.9 | 18.34 / 39.92 | 8 / 8 |
| rtx-contended | 127.4 / 60.3 | 26.93 / 60.75 | 8 / 7 |

- **The CPU regimes fail the median bar decisively at both
  shapes** — 94.1 s vs ~40.7 s pooled control at shape 1
  (2.3× worse). At shape 4 the CPU arm's throughput reaches
  parity only because the control's Ollama serialization
  queues; its p95 is worse (184–189 s vs 165–172 s).
- **Pinning a lone VERIFY instance buys nothing** (99.09 s) —
  the cell rule's win is a two-instance aggregate effect,
  not a single-instance one.
- **The dominant finding is a placement result:** the same
  8B served by llama-server on the bench RTX runs VERIFY at
  **415–420 items/h, median ~9.0 s — 4.7× the deployed
  seat's throughput with a 78% lower median** — and drafting
  at 2.8× (20.0 vs 7.2 items/h, identical validation 48/48).
  Ollama arms serialize (NUM_PARALLEL=1): throughput is flat
  across shapes and latency queues; llama-server arms scale
  with parallelism.
- Drafting on the pinned cell helps modestly (+17% items/h,
  −15% median vs unpinned CPU) — unlike VERIFY, where it
  gave nothing.
- YOLO arms (registered 80-frame slice): GPU and CPU
  detection agree exactly (1,014 persons, 48 balls, both
  arms) — no M4000-role conclusion is drawn from 80 frames
  beyond that agreement.
- Harness defects recorded, not papered over: the registered
  companion load's decline clauses could not be scored
  (companion.py writes its summary only at natural end; the
  harness killed companions at cell end), and per-item replay
  files survive only for each arm's last cell (the runner
  overwrote them per cell; cell summaries are complete).

## Verdict

**FAIL for the registered hypothesis — no CPU routing rule
is earned.** The placement result is reported for the
owner's decision, not adopted by this leg: any checker move
is a checker configuration change, subject to the freeze
that keeps such changes out of an in-flight bake-off window.
And F-112 records that the checker cannot currently pass its
own relocation gate at all — verdict stability comes first.
No production configuration was changed by this leg.
