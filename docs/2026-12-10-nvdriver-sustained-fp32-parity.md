# Sustained FP32 at a pinned 1545 MHz: the open-source nvdriver matches the stock driver — the binding constraint is the card's thermal envelope, not the driver

- **Date:** 2026-12-10 (measured overnight into 2026-12-11)
- **Platform:** Fortress guest lane — two-card VFIO guest on
  the Fortress host (2× Xeon E5-2660 v2, 128 GB DDR3-1333,
  host driver 595.112.07); bench card one Quadro RTX 4000
  (TU104, sm_75, 8192 MiB). Arms: the frozen nvdriver module
  (fleet pin 28e7f95, sha-verified in-guest every boot), a
  patched-module arm (descriptive only), and stock
  580.178.04 read first-hand in-guest every stock boot.
- **Source record:** Q129 report, 2026-12-10
  (`q129-sustained-fp32-2026-12-10.md`). Filed in `docs/` as
  a completed test record (no F-number).

## Question

The fleet's open-source NVIDIA driver (nvdriver) had
proven burst FP32 parity with the stock driver, but the
sustained thermal/clock regime was an open indictment:
does a gap open over minutes of continuous FP32 load?

## Method

One VFIO window, eight guest boots, one driver load per
boot (first-load rule), counterbalanced pairs. Clocks
pinned at 1545 MHz on every arm (stock via persistence
mode + lock; nvdriver via plain lock — the methods each
arm was previously proven to hold). Per boot: a 300 s
continuous cuBLAS SGEMM (8192³) with throughput in 15 s
windows, then a serving mix on a staged 8B (150 s
prefill-heavy, 150 s decode-heavy), with continuous
single-process telemetry sampling. Parity bar
pre-registered at ±1% (t-CI95). A 1635 MHz stage did not
fire, by design: its precondition (a stable 1635 stage in
the predecessor lane) had already failed on the record.

## Measured result

**Sustained GEMM, full-run means (TFLOPS):**

| pair | nvdriver | stock | gap |
|---|---|---|---|
| p1 | 6.7080 | 6.6261 | −1.24% |
| p2 | 6.5962 | 6.6352 | +0.59% |
| p3 | 6.6180 | 6.6001 | −0.27% |

Mean pair gap **−0.31%**, t-CI95 [−2.57, +1.96] — inside
the ±1% parity bar. Arm means: nvdriver 6.6407, stock
6.6205 TFLOPS. The patched-module arm (a free-time scrub
candidate) read 6.5910 mean — inside the pair spread; the
patch neither helps nor hurts sustained FP32.

**No differential drift.** Every arm starts at ~7.0 TFLOPS
and decays over ~2 minutes to the same plateau (late-60 s
means: nvdriver 6.524, stock 6.529). The sampler names the
mechanism, and it is not a driver property: temperature
median **85 °C on all 8 boots**, throttle record dominated
by **0x20 (SW thermal slowdown)** — 500–548 of ~650 samples
per boot on every arm — while 0x4 (SW power cap) appears
in only 16–44 samples per boot. Over minutes, the card's
thermal envelope binds both drivers identically. (The
guest-window protocol stops the host fan daemon for the
whole window, so the bench card heat-soaks further than in
short legs; the condition is identical across arms.)

**Serving legs (full-span means):** prefill-heavy
nvdriver 1287.0 vs stock 1258.8 tok/s (pair gap −2.25%,
nvdriver ahead); decode-heavy 52.37 vs 53.58 (+2.26%,
stock ahead). Both spans land between the ±1% parity bar
and the >3% real-gap bar — neither is bar-judged a gap —
but both are systematic (pair gaps span only ~0.3 points
within each span), and both are recorded here rather than
averaged away. The decode direction matches the lane's
late-phase clock observation (last-third SM 1365 vs
1395 MHz); the prefill direction is not explained by that
mechanism and runs against the mid-phase clocks.

## Verdict

**PARITY at sustained FP32.** At sustained load there is
no FP32 gap to find: the ~4% residency difference the
program localized for FP16 (a power-cap phenomenon in
short, cooler legs) does not express in sustained FP32,
because the binding constraint over minutes is the card's
thermal envelope, which is driver-independent.
