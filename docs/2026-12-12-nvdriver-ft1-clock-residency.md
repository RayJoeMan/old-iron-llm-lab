# FT-1: at locked clocks the FP16 gap is zero — the fan-stopped gap is clock residency, and the fine-tune phase closes

- **Date:** 2026-12-12 (measured)
- **Platform:** Fortress guest lane — bench card (one
  Quadro RTX 4000, TU104, sm_75) passed to the guest on
  the adopted root-port shape; arms: stock 580.178.04 vs
  nvdriver at the current pin (`830a98d4`), module
  hash- and vermagic-verified in-guest. Floor 0.50
  percentage points, boot cap 20 (19 spent).
- **Source record:** Q174 FT-1 gating-window report,
  2026-12-12 (`ft1-gating-window-2026-12-12.md`). Filed
  in `docs/` as a completed test record (no F-number).

## Question

The FP16 sustained-attribution record left a residue:
a 1.71% deficit at matched plateau clocks, attributed
to the SM path, unexplained. The fine-tune phase was
adopted to chase it — but its gating measurement had to
answer first, under protocols stricter than the original
lane's: is there an execution-rate difference between
the drivers at truly identical clocks, or was the
residue the clock correction's remainder?

## Method

Step zero qualified the instruments before any leg
counted: a GPU-timer preflight (no timebase asymmetry
between arms), a sentinel workload that tracks imposed
clocks on both arms (sentinel ratios matched clock
ratios to ~0.1%), and a telemetry canary proving the
sampler values are live on both drivers. Then three
legs on the frozen FP16 stream instrument: **leg 1**,
both arms locked at 1350 MHz (lock verified by the
sentinel, not by request), 3 counterbalanced pairs;
**leg 2**, the attribution lane's fan-stopped protocol
re-run as the re-anchor, 3 pairs; **leg 3**, same-driver
null pairs (truncated by the boot cap; the noisier
driver's pair completed). A pre-registered decomposition
then priced the fan-stopped gap into SM-clock,
memory-clock, and timing terms.

## Measured result

**Leg 1 — at locked clocks, zero.** Per-GEMM gaps
across the three pairs: +0.065%, −0.032%, +0.012% —
mean **+0.015%, 95% CI [−0.105, +0.135]%**, entirely
below the 0.50 pp floor. A shorter-rep instrument reads
−0.059% (nvdriver marginally faster); the candidate
fixed-cost terms are small and sign-inconsistent. No
execution-rate difference is detected at identical
clocks.

**Leg 2 — the gap reproduces, and it is the clocks.**
Fan-stopped: frozen-harness gap **+3.83% ± 0.31**,
plateau-riding instrument **+1.92% ± 0.13**. But the
plateau signatures diverge: stock rides its SW-thermal
limit (85 °C, throttle-reason share 0.93–1.00, ~118 W,
SM ~1470 MHz) while nvdriver holds ~112.5 W (SM
~1450 MHz) and **never engages that throttle reason at
all**. The attribution lane's matched-plateau signature
(~1390 MHz both arms) did not reproduce on this
fixture.

**Leg 3 — nulls clean.** A stock/stock pair reads
−0.07% on the plateau instrument against the +1.92%
cross-driver gap; the procedure does not manufacture
the difference.

**Decomposition:** on every estimator the SM-clock term
**over-explains** the fan-stopped gap (remainders
−1.04% and −1.45%); memory clocks are identical (6500)
throughout; timing terms are ~0. At equal delivered
clocks there is no positive remainder. Consistency
check against the phase's desk leg: its corrected
residue (~1.00 pp, CI [0.86, 1.14]) came from the older
records with only a weak-form clock correction — FT-1's
direct measurement shows that residue was the
clock-residency term the weak correction under-removed.

## Verdict

**PROTOCOL-SCOPED** (the phase's own outcome taxonomy).
The sustained FP16 gap survives the fan-stopped
protocol and does not survive locked clocks: what
remains between the drivers is a **power-policy
difference** — stock spends ~118 W against its
SW-thermal limit for ~1470 MHz; nvdriver holds ~112.5 W
and ~1450 MHz and never reaches for that limit (the
clock-residency difference first measured in the Q127
line). There is no execution deficit left to tune. The
fine-tune phase **closes on this verdict**; its
follow-on legs are not booked. Whether the power-policy
thread itself is worth pursuing is a scope decision for
the owner, not a measurement question this record
answers.
