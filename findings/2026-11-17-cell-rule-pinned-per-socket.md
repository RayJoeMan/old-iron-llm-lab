# The cell rule: pinned per-socket instances beat the default launch by +55% CPU-only, +197% with each socket's own GPU (F-101)

- **Date:** 2026-11-17 (adopted)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  fingerprint in force at measurement: 2× Xeon E5-2660 v2
  (AVX-only, dual-socket NUMA, 10 local / 20 remote distance),
  128 GB DDR3; the GPU arm used the two RTX 4000s then installed,
  one per socket (sysfs-verified: node 0 = RTX 4000 @05:00.0 +
  M4000 @06:00.0; node 1 = RTX 4000 @41:00.0)
- **Source record:** Fortress NUMA placement test, 2026-11-17
  (fleet report `fortress-numa-placement-test.md`); adopted the
  same day as the fleet's standing launch convention ("cell rule,"
  Stage 1).

## Question

For CPU-resident model launches on a dual-socket box, does NUMA
placement actually move decode speed — and if so, which launch
shape should be the default: one unmanaged instance, one
`--numa distribute` instance, or one pinned instance per socket?

## Method

Subject: the production champion GGUF (ud-qwen3-30b-a3b-2507,
UD-Q3_K_XL, 13.83 GB) on the fleet-stock llama.cpp build
(`llama-server`, build 2c19244), CPU-only for arms A–C. Identical
instrument in every arm: fixed 114-token B2 prompt (byte-identical
file, md5 recorded), temp 0.3, seed 42, ctx 4096, np 512, `-np 1`.
Page caches dropped before every arm so page placement is made
under that arm's own policy; one discarded warm generation before
scoring; 3 scored generations per instance; total thread budget
held constant at 20 (= physical cores): A/B `-t 20`, C/D `-t 10`
per instance. Page placement read back from `/proc/<pid>/numa_maps`
and `numastat -p` after the warm call.

## Measured result

Median eval tok/s (prompt-eval in parentheses):

| Arm | Shape | Per-instance | Aggregate |
|---|---|---|---|
| A — default | 1 instance, no NUMA flags, `-ngl 0` | **11.94** (35.57) | 11.94 |
| B — distribute | 1 instance, `--numa distribute` | **13.16** (19.50) | 13.16 |
| C — pinned pair | 2 instances, numactl cpunodebind+membind per socket | 9.03 / 9.45 (35.33 / 37.14) | **18.48** |
| D — pinned pair + local GPU | as C, each instance `-ngl 20` to its own node's RTX 4000 | 17.60 / 17.91 (56.03 / 56.35) | **35.51** |

Within-arm eval spread ≤ ±0.5% everywhere (inside the ±2%
de-noising band).

- The pinned pair delivers **+54.8% aggregate** over the default
  at the same total thread count; per-thread efficiency rises
  from 0.60 tok/s/thread (A) to 0.90–0.95 (C). Two resident
  specialists on separate sockets do not halve each other; they
  nearly double the box.
- Distribute is the better *single-instance* decode setting
  (+10.2%) but pays for it in prefill: prompt-eval **−45%**
  (19.50 vs 35.57 tok/s). Prefill-heavy work feels that; the
  default remains the better single-instance shape for long
  prompts.
- Arm D is the fastest configuration measured, per-instance and
  aggregate: a pinned instance plus its own socket's GPU beats
  even the best single CPU instance (17.6–17.9 vs 13.16) with
  half the CPU threads.
- **The mechanism surprise, recorded so nobody over-claims it:**
  membind did *not* localize the model weights. Both C instances
  mmap the same GGUF file, and page-cache pages are placed by
  first fault globally — the weight pages sat ~50/50 across
  nodes in both C and D. What *was* 100% node-local in both
  instances is heap/anonymous memory. The measured win is
  thread locality + both memory controllers working in
  parallel, **not** per-cell weight residency. (A follow-up arm
  with per-instance file copies or `--no-mmap` loads was
  identified and not run; it changes the production file
  layout, which is an owner decision, not a test detail.)
- Default placement is uncontrolled: after a cache drop, arm A's
  first-touch placed ~99.8% of the model on node 0 (14,124 MiB
  vs 30 MiB); on a warm production cache, placement is whatever
  history left behind.

## Verdict

**ADOPTED** (2026-11-17) as the standing launch convention —
the *cell rule*: CPU-resident launches on Fortress default to
pinned per-socket instances (numactl nodebind/membind, thread
budget split across instances); the unmanaged single-instance
default is retired. Wording is cell-first with named exceptions,
and no claim of weight residency is made — the measurements
show thread/heap locality, and the entry says so.
