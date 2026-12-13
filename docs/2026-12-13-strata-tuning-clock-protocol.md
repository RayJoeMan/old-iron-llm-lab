# Strata on the settled fingerprint: the tuning ceiling, a removed blocking wait, and the clock-lock protocol

- **Date:** 2026-12-12 → 2026-12-13 (measured); the one
  adoption in this record is dated 2026-12-13 (owner).
- **Platform:** Fortress — see
  `platforms/fortress-provisional.md`; fingerprint in
  force: 2× Xeon E5-2687W v2 (AVX + F16C, no AVX2/FMA3),
  128 GB DDR3-1866 ECC (Triad ≈42.9 GB/s per socket NT),
  Quadro RTX 4000 8192 MiB (sm_75) — bench card
  41:00.0 — host driver 595.112.07.
- **Engine / model:** Strata v0.2.29 + DFlash2 serving
  the packed Qwen4-35B-A3B (q4_lite geometry; expert
  quants IQ4_XS / Q4_K / Q5_K / Q6_K), `--spec 6`,
  KV fp16, ctx 4096. Bench basis unless stated:
  fixed 512-token prompt, 128 new tokens, single card,
  single stream.
- **Source records:** the Q175 three-arm tuning
  program, the Q181 seat flip, the Q179 ring-wait
  timeline, the Q190 span-fix cell, the N-01 clock/DVFS
  protocol, the N-28 NOWAIT bench, and the Q197
  staging-hook confirmation (fleet reports,
  2026-12-12/13). Filed in `docs/` as completed test
  records; adoptions are the owner's and are recorded
  with their dates where they occur.

## Tuning the seat shape (Q175, flip executed in Q181)

Baseline at DDR3-1866, adopted configuration, serial:
decode **50.62 tok/s**. The full knob sweep — spec
window and draft confidence, KV quant and context,
every MoE knob offered, batching shapes, clock locks,
and an Ivy-Bridge-targeted rebuild (−3.1%) — produced
exactly one engine-side survivor: DFlash2
`--draft-conf 0.45` → **52.28 tok/s (+3.3%)**. NUMA
node-1 pinning is decode-neutral serially (−0.3%,
noise), worth **+3.9% on prefill** and **+32% under
cross-instance contention**, so it is in the shape as
insurance. Two hard rejections price the architecture:
turning the adaptive tier off (`--adapt-every 100000`)
costs ~31% (29.29 tok/s) and forcing all expert misses
onto the GPU (`--pcie-frac 1`) costs ~33% (28.62) —
the CPU expert pool plus the adaptive tier is
load-bearing on this hardware, not a fallback. The
tuned shape (conf 0.45 + node-1 pinning) was executed
as the seat's launch shape on 2026-12-12 (Q181), gate
in band; the pre-tuning shape is the rollback.

Where the remaining time goes: a timeline attribution
of the verify-window ring wait (Q179) found **69%
(adopted shape) to 80% (tuned) of the wait is genuine
GPU dependency**, with wake latency measured at 0.0% —
the CPU-side optimization program closed on that
measurement; what remained was one named component in
the adaptive tier, priced by N-28 below.

## Span and clocks: the loss was DVFS (Q190), the protocol (N-01)

The 3-card layer-split span had measured **slower**
than the tuned single card (span 60.47 vs tuned
single 70.21 tok/s, serve-path statistic). Q190
tested the clock hypothesis in one cell: locking all
three cards at 1770 MHz took the span to **88.59
tok/s** (median of 5; 1.262× the tuned single). The
mechanism is residency: in a serial 3-stage pipeline
each card waits ~2/3 of the time, so DVFS never ramps
— the unlocked span's cards resided at 1005–1260 MHz /
~44 W while the single card resides at 1770 MHz /
~118 W. The span's loss was a clock-residency
artifact, not a structural cost of splitting.

N-01 then ran the full protocol (arms interleaved,
20 reps/arm/session × 3 sessions per shape, n=60/arm,
verdict rule pre-committed):

| shape | unlocked | locked @1770 | Δ | verdict |
|---|---|---|---|---|
| span (3-card split) | 59.08 | **87.16** | **+47.53%** | **LOCK-MANDATORY** |
| gen (single card) | 51.12 | 50.62 | −0.98% | lock never helps |
| serve1 (single card) | 71.25 | 68.08 | −4.45% | inside its 5.17% threshold; no case for locking |

Llama-bench shapes were flat (Δ ≤ 0.63%). The same
run set the program's noise floors (minimum detectable
effect): gen 1.19%, serve1 1.96%, span 17.54%, llama
3B 1.16% / 8B 0.58% — every later percentage bar in
this program is read against them. Protocol of
record: **any span serve locks 1770; single-card
shapes do not lock — residency logging suffices.**

## Removing the adaptive tier's blocking wait (N-28)

N-04's attribution had named one component — the
adaptive tier's `apply_pending` blocking wait — at
~70% of the remaining round-wall remainder. N-28
benched `STRATA_ADAPT_NOWAIT=1` against the standing
tuned shape under three pre-registered prongs (7
reps/arm interleaved, card 41:00.0 serial, clock
residency 1890 MHz in both arms — no clock confound):

- **Speed:** candidate median **55.55** vs control
  **51.63 tok/s = +7.59%** (bar ≥ +3%; ~6× the gen
  noise floor).
- **Mechanism:** `apply_pending` mean share of round
  wall **13.69% → 0.052%** (ratio 0.0038 against a
  ≤0.20 bar); rounds paying >1 ms of it went from
  ~46–49% to 0.0%. The wait is absent in the
  partition, not inferred from net time.
- **Correctness:** no kill fires — BFCL medians 24
  (candidate) vs 23 (control), JSON 19 vs 19,
  acceptance 0.753 against a 0.660 kill line, empty
  responses 3 vs 4, zero crashes.

**Adopted (owner, 2026-12-13):**
`STRATA_ADAPT_NOWAIT=1` joins the standing seat
shape. The seat's shape of record is now Strata
v0.2.29 + DFlash2, `--spec 6`, conf 0.45, node-1
NUMA pinning, `STRATA_ADAPT_NOWAIT=1`, KV fp16,
ctx 4096, single card, on-demand.

## A result that did not survive replication (Q197)

A staging-hook build (pre-staging expert data on two
spare cores) measured **+3.06%** at 5 reps/arm
(51.93 vs 50.39 tok/s) under the wobble-aware
protocol. The pre-committed confirmation — 15
reps/arm, interleaved, median statistic — reversed
it: control **51.58** vs candidate **49.50 tok/s
(−4.03%)**, both prongs failed, gate leg failed.
**NOT ADOPTED; the question is closed.** Filed
because it is the honest companion to N-28: on this
bench, a 5-rep median can sit a full effect-size
away from the 15-rep answer, which is why the
program now pre-commits its statistic and runs a
confirmation before anything is adopted.

## Verdict

**Standing seat shape of record (2026-12-13):**
Strata v0.2.29 + DFlash2, spec 6 / conf 0.45,
node-1 pinning, `STRATA_ADAPT_NOWAIT=1`, KV fp16,
ctx 4096, single card, on-demand test
infrastructure — bench-basis decode 50.62 (adopted
config) → 52.28 (tuned) → 55.55 tok/s (NOWAIT
median). Span serves lock 1770 MHz by protocol;
single-card shapes never lock. The vendor's shipped
self-tuning was already close to this hardware's
ceiling; the measured headroom was in a blocking
wait and in clock residency, not in configuration.
