# Strata + DFlash2 on sm_75: 1.61× the adopted llama.cpp shape for Qwen4-35B-A3B — measured, seat decision pending

- **Date:** 2026-12-11 (measured)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  fingerprint in force: 2× Xeon E5-2660 v2 (AVX + F16C, no
  AVX2/FMA3), 128 GB DDR3-1333, one Quadro RTX 4000 8192 MiB
  (sm_75) as the bench card, host driver 595.112.07. All
  numbers PRE-SWAP.
- **Source record:** Q138 arm C bench report, 2026-12-11
  (`q138-armc-strata-2026-12-11.md`). Filed in `docs/` as a
  completed test record (no F-number): the measurement is
  complete, the seat-shape adoption is a separate owner
  decision and is **not** made by this record.

## Update (2026-12-12) — re-baselined post-swap; seat switch made

The decision this record left pending has been taken.
**Post-swap re-baseline:** the exact arm C configuration
was re-run on the post-swap box (2× Xeon E5-2687W v2,
DDR3-1333): warm decode **47.79 tok/s** (3 measured reps
47.77 / 48.37 / 47.24), inside the ±10% transport band
(41.8–51.0) around the 46.38 pre-swap figure — the model
transports across the swap, a hair stronger if anything.
DFlash2 engagement evidence repeated in every rep;
acceptance and prefill sat in the same family as the
original run.

**Seat switch (owner, 2026-12-12): executed and verified
through the seat path.** The Qwen4 seat's launch shape of
record is now Strata v0.2.29 + DFlash2: a dedicated seat
launcher beside the arm A launcher, serving on the seat
port with `--spec 6 --draft-conf 0.35`, KV fp16, ctx
4096, single card — the run config differs from the gated
configuration only in `--spec` (2 → 6) and its working
directory. Verified by residency (7,126 MiB on the seat
card) plus timed generations through the seat's own
serving path: 49.8–58.2 tok/s server-reported on
chat-shaped requests (a different basis from this
record's fixed-prompt bench basis; the two are reported
side by side, not conflated), DFlash2 drafting at 65–66%
acceptance, the server log's drafting line naming DFlash2
alone — no silent fallback. The arm A llama.cpp launcher
is untouched and remains the rollback path; the seat
stays on-demand. All figures in this update are at
DDR3-1333; the DDR3-1866 set was installed later on
2026-12-12 (see the platform page) and no seat
re-baseline at 1866 had been run when this record was
filed. The Verdict below stands as the 2026-12-11 record;
this update supersedes its "adoption pending" line.

## Question

A community result claimed a Strata-engine build with
block drafting is the fastest llama-family path for
Qwen4-35B-A3B — on a modern card. Does the path engage at
all on sm_75 (upstream lists Qwen4 DFlash2 as tested only
on sm_120 / sm_89 / sm_86), and if it engages, does it beat
the fleet's adopted llama.cpp shape (28.75 tok/s, same
card, same day) at equal quality?

## Method

Strata v0.2.29 built on-box for the floor
(`-DCMAKE_CUDA_ARCHITECTURES=75 -DSTRATA_ISA_FLOOR=avx`,
gcc-13 pinned; tree left byte-clean). The model must be
packed (the engine does not serve raw GGUF). Engagement
was proven **before any number counted**: one-shot runs
with the engine's own end-of-run speculation counters for
the lookup-only baseline, the MTP drafter, and the DFlash2
drafter, plus a fence-checked re-serve sample during the
gate runs. Bench basis identical to the adopted shape's:
single card, 512-token prompt, 128 new tokens, KV f16,
1 warm-up + 3 measured reps. Quality gates: the Q138 sets,
scorers, and temperatures unchanged, served on the DFlash2
configuration at context 4096.

## Measured result

**Engagement — proven at runtime, all three drafters.**
Baseline (lookup drafting): drafts accepted from
suffix/prompt-lookup only, as the source study predicted.
MTP: draft layer loaded (894 MiB VRAM), 167 of 234 drafts
accepted (0.714), 2.26 tokens/round. DFlash2: 216 of 337
accepted (0.641), 3.48 tokens/round, suffix drafts 0 of 0 —
every accepted draft is DFlash2's. Through the serve path:
851 drafts offered, 578 accepted (67.9%) on gate-identical
requests. To this fleet's knowledge this is the first sm_75
runtime evidence for the Qwen4 DFlash2 path — it works.

**Speed (warm tg means, same basis as the adopted shape):**

| configuration | tok/s | vs adopted shape |
|---|---|---|
| llama.cpp, ncmoe 32 (adopted) | 28.75 | 1.00× |
| Strata base (lookup drafting) | 41.68 | 1.45× |
| Strata + MTP | 45.35 | 1.58× |
| **Strata + DFlash2** | **46.38** | **1.61×** |

The base configuration already beats the adopted shape
before any learned drafter fires: the difference is the
offload strategy (a large resident expert cache — 1,854
slots resident in the baseline leg — vs llama.cpp's fixed
per-layer CPU residency), on the same card and CPU.
Drafting adds its own margin on top (MTP +3.7, DFlash2
+4.7 tok/s over base). Prefill (511 tokens) 440–476 tok/s
in all configurations.

**Quality gates (+DFlash2 serve):** BFCL-style **24/24**
(adopted shape: 23/24), JSON-schema **19/20** (19/20),
fleet tasks **25/27** (25/27) — at least matching on all
three sets. Failure anatomy differs at equal totals: the
DFlash2 configuration's failures were 1 empty response and
2 content omissions under sampling, vs the adopted shape's
dropouts.

**Setup hazards (measured, named because they fail
silently toward a lesser configuration):** a run config
naming the bare family id is routed to a filter that
strips the drafting flags and the engine exits before
READY; the pack data-dir must sit two levels deep or the
serve start misses the DFlash2 pack and **falls back to
MTP while reporting a download problem for a pack that
exists**. A bench that trusts the start log's first line
without the drafting-selection line would gate the wrong
drafter.

## Verdict

**MEASURED — supersedes on speed, adoption pending.**
DFlash2 engagement is proven on sm_75, warm generation is
1.61× the adopted llama.cpp shape, and quality at least
matches on all three gate sets. The recommended seat
configuration on this evidence is Strata v0.2.29 (geometry
q4_lite) serving the packed Qwen4-35B-A3B with DFlash2,
single card, KV fp16, ctx ≤4096. The seat-shape switch is
the owner's call and this record does not make it. Open
riders: long context is unmeasured on this engine (nothing
here speaks to the 128K-class regime); the post-swap
re-baseline owed for the adopted shape applies to this
shape as the seat candidate.
