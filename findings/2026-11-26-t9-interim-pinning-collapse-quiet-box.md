# T9 INTERIM — the pinning collapse does not replicate on a quiet box; the epoch-1 pre-swap capture is banked (no F-number)

- **Date:** 2026-11-26 (measured)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  epoch 1: 2× Xeon E5-2660 v2 (AVX-only), 128 GB DDR3-1333,
  llama.cpp build 2c192444c, Qwen3-30B-A3B Q4_K_M production
  file (18,556,685,856 B), governor schedutil,
  numa_balancing=1, THP madvise
- **Source record:** Post-burn battery T9 (`T9-result.md`).

## Why this page is INTERIM

T9 is a paired record by design: the epoch-1 (pre-CPU-swap)
capture is banked now, and **the T9 verdict renders
post-swap**, when the identical suite re-runs on the
incoming CPUs. This page publishes the capture and its one
finding; it claims no verdict and carries no F-number. No
epoch-1 number here may be used as a control for a post-swap
arm.

## The capture

CPU reference block (unpinned, `-t 20`, 128 output tokens,
greedy) — median decode tok/s: short prompts **12.505 /
12.522**, 4K-filled **5.881**, 8K-filled **3.558**. Every
output hash is identical across reps **and identical to the
reference blocks run on the two preceding days** — the
determinism canary is clean across three battery days, and
cross-block drift is ≤1.6% on every prompt.

## The finding

The fix-batch record (2026-11-23, burn running throughout)
put a cpunodebind-only instance at **0.197 / 0.179 tok/s** —
a ~25× collapse, consistent with two earlier sightings
(0.16, 0.14). In this suite — same model, same build
family, **bind verified live** (the server process's
`Cpus_allowed_list` was exactly node 0's CPUs), quiet box
under the contention guard — **cpunodebind-only is the
fastest single-instance shape measured: 15.630 tok/s short
(1.26× the unpinned 12.363) and 3.923 at 8K-filled (1.10×)**.
No rep fell below 3.8 tok/s. The per-socket cell pattern
aggregated 14.696 (short) / 5.159 (8K-filled) across its two
instances.

All three historical collapse sightings were under load or
with membind in the launch; this is the first quiet-box,
cpunodebind-only, affinity-verified sighting. The collapse
is therefore **condition-dependent, not a property of
cpunodebind alone** — stated narrowly, on purpose: this
record does **not** amend the cell rule and does not license
pinning production seats, because production runs under
load, the condition family where the collapse has always
appeared. A load-conditioned replication is the experiment
that would settle the mechanism; it is a new queue item,
not improvised inside T9.
