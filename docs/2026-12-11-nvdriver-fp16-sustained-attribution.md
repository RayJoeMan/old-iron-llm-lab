# The FP16 deficit is a duration gradient: 4.2–4.7% cold, ~3.5% short, 1.71% sustained — and at matched plateau clocks the survivor sits in the SM path, not in clock residency

- **Date:** 2026-12-11 (measured)
- **Platform:** Fortress guest lane — VFIO guest on the
  Fortress host (2× Xeon E5-2660 v2, 128 GB DDR3-1333, host
  driver 595.112.07); bench card one Quadro RTX 4000
  (TU104, sm_75, 8192 MiB). Arms: frozen nvdriver module
  (pin 28e7f95, sha-verified in-guest every boot) vs stock
  580.178.04 read first-hand in-guest. Clocks pinned at
  1545 MHz per arm's proven method; parity 37/37 on all
  12 boots.
- **Source record:** Q150 report, 2026-12-11
  (`q150-fp16-sustained-residency-2026-12-11.md`), closing
  the record hole left by Q125 (short-leg FP16 gap) and
  Q127 (clock residency). Filed in `docs/` as a completed
  test record (no F-number).

## Question

The fleet's nvdriver runs FP16 tensor work measurably
slower than stock in short legs, and sits at lower clocks
while doing it (≈1485 MHz / ~110 W vs 1545 / ~120 W). Is
the deficit just the clock residency — or does a gap
survive when both drivers are held at the same clocks
under sustained load?

## Method

One VFIO window, 12 guest boots, arms counterbalanced in
3 pairs per battery. Two batteries: the predecessor lane's
frozen pulsed probe verbatim (8192³ FP16, identical probe
binary hash-gated in-guest every boot), and — after the
pulsed shape failed as a residency leg on the nvdriver arm
(nvdriver's 10–17 s per-process init against ~0.53 s of
GEMM is a ~3% duty cycle; those legs are VOID as residency
legs, recorded, and the repair is disclosed here rather
than smoothed over) — an in-process back-to-back stream
instrument running the identical frozen GEMM configuration
as one continuous stream, 7,000 reps ≈ 168 s per boot,
with continuous telemetry sampling (170–176 rows/boot, no
holes).

## Measured result

**The gap is a duration gradient on one shape:**
~4.24/4.73% on the coldest short legs (predecessor lane),
**3.58% (ref) / 3.46% (vmm)** on the standard short
protocol in this lane (t-CI95 [2.34, 4.82] / [2.06, 4.86]),
and **1.71% sustained** (pair gaps 1.06 / 2.02 / 2.04;
t-CI95 [0.32, 3.10]).

**Residency converges under sustain.** Early window
(first 30 s): the familiar split — nvdriver SM median
1485–1500 MHz at ~101–102 W with throttle 0x4 dominant,
stock 1545 at ~118–120 W. Plateau window (last 60 s): the
split is gone — SM median ~1390 MHz **both arms**, power
~108.5 W both, throttle **0x20 (SW thermal) on ~100% of
samples both arms**, 85 °C both. Residual mean-clock
difference across boots is ≈0.2% at most; it cannot carry
a 1.71% gap whose confidence interval excludes zero.

**Attribution asymmetry, stated plainly:** the sustained
read is ref-mode (the stream harness is cudaMalloc-based);
the vmm sustained gap is inferred from its probe value
plus the ref-mode sustained result under a mode-independent
pattern every prior lane observed — not directly measured
sustained.

## Verdict

**ATTRIBUTED-SM.** Clock residency is the correct
explanation of the short-leg gap (at the early window the
~3.5% gap is of the clock ratio's order, 1545/1485 ≈
+4.0%). It is not the explanation of the sustained gap:
at matched plateau clocks a 1.71% deficit persists inside
the GEMM stream (wall ≈ event, so not launch overhead),
in the SM path. What differs under sustain is named as
the open residue, not explained. One process note travels
with the verdict: the lane's pre-registered tripwire —
"sustained residency diverges materially from the
short-leg picture" — fired on its own terms (the split
vanished), which by the program's rules returns the
fine-tune phase to the owner rather than tuning on; the
convergence itself is the same thermal pattern the FP32
lane measured, a designed-for branch of the measurement,
not an apparatus anomaly. Both readings are filed; the
owner's reading governs.

## Later record (2026-12-12)

The fine-tune phase this verdict's tripwire returned to
the owner has run and closed. Its gating measurement
(FT-1) re-ran the question under two stricter protocols
on the current pin and fixture: at sentinel-verified
**locked clocks the FP16 gap is zero** (+0.015%, CI95
[−0.105, +0.135]%), and in the fan-stopped protocol the
gap reproduces but its decomposition assigns it entirely
to SM-clock residency — the clock term over-explains it,
leaving no positive execution remainder. The plateau
signature above (~1390 MHz both arms) did not reproduce
on the current fixture: there, stock rides its SW-thermal
limit (~118 W, SM ~1470) while nvdriver holds ~112.5 W
(SM ~1450) and never engages it. This record's
measurements stand as measured; its "survivor in the SM
path" attribution is superseded by the FT-1 record
(`2026-12-12-nvdriver-ft1-clock-residency.md`).
