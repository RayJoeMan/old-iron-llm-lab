# Tensor split beats layer split 1.44–1.60× on the homogeneous RTX pair; row split does not load at all — a bounded correction to F-37 (F-111)

- **Date:** 2026-11-28 (measured; correction accepted by the
  owner the same day)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  the homogeneous pair idx2 + idx3 (both RTX 4000, sm_75,
  **8192 MiB** each), driver 580.178.04, llama.cpp build
  2c192444c, `-t 4` F-37 launch shape, `-c 12288`, greedy,
  timings-based rates; prompts measured at 513 and 8,193
  tokens
- **Source record:** Post-burn battery T17 pair i
  (`T17-result.md`). This file is the **bounded correction
  to the published F-37 entry** (2026-11-08,
  layer-split policy on mixed GPUs): the correction is
  bounded to the homogeneous sm_75 pair on this build; the
  R10 measurement on the mixed pair stands as recorded.

## Question

F-37 concluded, from the mixed sm_52+sm_75 pair, that tensor
split "runs, validates, loses" (~2.2× slower than the best
layer split) and filed it as a dead end. Does that hold on a
homogeneous RTX pair — and does row split, the mode the
folklore actually recommends, beat layer there?

## Measured result

**Row split: LOAD-INFEASIBLE on this build, fleet-wide.**
Every row arm (both models, both registered proportions,
both device orders) fails at model load with the same error,
recorded verbatim: `llama_model_load: error loading model:
device CUDA0 does not support split buffers`. The failure is
not a Maxwell property — it occurs identically on the sm_75
pair. On this build there is no row mode to beat layer with.

**Tensor split: PASS-magnitude on every registered axis.**

| model | shape | layer (fresh reps) | tensor (5 reps) | ratio |
|---|---|---|---|---|
| 8B | short | 61.56 | 88.86 | **1.44×** |
| 8B | fill8k | 51.76 | 77.43 | **1.50×** |
| 14B | short | 37.07 | 57.63 | **1.55×** |
| 14B | fill8k | 32.50 | 51.97 | **1.60×** |

- Bars applied descriptively (the registered bar's letter
  names row arms, so this leg files the correction as a
  candidate rather than declaring it): ≥1.10× layer ✓ (all
  four cells); effects of 44–60% against a ~2.6% session
  drift band ✓; both models ✓; both prompt lengths ✓.
- Perplexity sanity (registered strike rule: >0.5% delta vs
  layer = correctness bug): 8B Δ −0.45% (favorable
  direction, inside the bound and the error bars); 14B
  Δ 0.00%. No arm struck. The sanity text is a repetitive
  seed passage (PPL ≈ 1.0, a weak discriminator) — stated
  as measured.
- Fresh layer reps replicate the T16 control within 0.7% —
  the pair's control chain is sound. Solo decode: 8B
  58.40 / 57.92 tok/s on idx2 / idx3 (the cards are twins).
  **14B solo is infeasible by construction** (9.16 GiB model,
  8192 MiB cards), so no 14B solo proportion exists;
  recorded, not substituted.

## Verdict

**BOUNDED CORRECTION to F-37, accepted 2026-11-28.** Two
parts of F-37 do not survive this build and pairing:
(1) row split is load-infeasible — there is no row mode to
recommend or beat; (2) tensor split is **not** a dead end on
the RTX pair — it beats layer split on every axis measured.
F-37's R10 tensor measurement (5.32 / 5.62 on the *mixed*
RTX+M4000 pair) stands as a pairing-specific result; it does
not generalize to the homogeneous pair. Current policy: on
the RTX pair, prefer tensor split over layer split for
models that must span both cards. F-37's split-only-what-
doesn't-fit rule and its replica findings are unaffected.
