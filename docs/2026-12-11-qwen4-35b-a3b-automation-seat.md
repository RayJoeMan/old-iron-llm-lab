# Qwen4-35B-A3B earns an on-demand automation seat on one 8 GiB Turing card — on an upstream build, because the fleet pin cannot load it

- **Date:** 2026-12-11 (adopted; measured 2026-12-11)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  fingerprint in force: 2× Xeon E5-2660 v2 (AVX + F16C, no
  AVX2/FMA3), 128 GB DDR3-1333, 3× Quadro RTX 4000 8192 MiB
  (sm_75), host driver 595.112.07. The adoption numbers are
  PRE-SWAP (a CPU swap was pending at measurement); the
  post-swap re-baseline is appended below (2026-12-12).
- **Source record:** Q138 bench report, 2026-12-10/11
  (`q138-qwen4-35b-a3b-bench-2026-12-10.md`). Filed in `docs/`
  as a completed test record (no F-number) in this update;
  the adoption itself is the owner's, recorded 2026-12-11.

## Question

Does Qwen4-35B-A3B (a 35B MoE, 256 experts/layer, 8 used)
earn a local seat for automation-class work — tool calling,
structured JSON, short-to-mid-context document tasks — on
2013-era CPUs and one 8 GiB Turing card? And on which engine
shape, given the fleet's pinned llama.cpp build cannot load
the model at all (`unknown pre-tokenizer type: 'qwen4'`)?

## Method

Three arms on one card, weights unsloth/Qwen4-35B-A3B-GGUF:
(A) llama.cpp upstream build 0c8a9726 (2026-12-05), single
card, `-ngl 99 -sm none -fa 1`, KV f16, `--n-cpu-moe` swept
41 → 28; (B) two-card layer/tensor splits; (C) a second
engine — filed as its own record (Strata + DFlash2).
llama-bench `-p 512 -n 128`, 3 reps per shape. Quality gates
were TA1-qualified before any run, bars pre-registered:
a BFCL-style tool-calling set (24, bar ≥21), a JSON-schema
set (20, bar ≥18), and fleet work tasks (9 × 3, bar ≥24),
served on the adopted shape at context 4096 (the specified
8192 OOM-crashed the gate server; prompts/outputs are far
below 4096, shape otherwise unchanged — deviation recorded).

## Measured result

**Arm A sweep (warm tg128 means):** ncmoe 41 → 22.99 tok/s;
36 → 24.88; **32 → 28.75** (pp512 ~174). The sweep's knee is
the VRAM wall, not a speed plateau: ncmoe 28 is a hard OOM
(8,793.78 MiB alloc vs 7,786 MiB device), and generation was
still improving at 32.

**The MoE cache is a net loss in every shape that fits.**
At ncmoe 32, `--moe-cache-mib` 1024 and 4096 both OOM at
context creation. At ncmoe 36 + cache 1024 (the only cache
shape that loads) decode is 4.89–9.45 tok/s vs ~25 uncached
at the same ncmoe. The cache lever verified live for the
30B class (see the Q85 record) does not transfer to a 35B
on 8 GiB.

**Arm B (two-card splits) loses.** Layer split: 22.79
(ncmoe 36) / 24.25 (ncmoe 32); tensor split: 19.95 — none
beats arm A's 28.75, so the three-card condition never
fired. For this model the bottleneck is CPU experts, not
GPU residency — the inverse of the fully-resident 8B case
where tensor split won (F-111's line of record).

**Quality gates on the adopted shape:** BFCL-style
**23/24**, JSON-schema **19/20**, fleet tasks **25/27** —
all bars met. Failure anatomy, inspected first-hand: one
exact-match near-miss (the model embellished two place
names with state suffixes — correct function, correct
arguments otherwise), and generation dropouts (two empty
responses and one early truncation across 71 gate calls) —
a behaviour worth watching on this build, named here so
the seat harness carries an empty-response retry.

**Post-swap re-baseline (2026-12-12).** The pending swap
landed: 2× Xeon E5-2687W v2, RAM still DDR3-1333 at
re-baseline time. The adopted cell was re-run exactly
(same build, same weights, same card, same invocation,
`-ncmoe 32`): warm tg128 **30.06 tok/s** (reps 29.80 /
30.31; a first-invocation cold rep at 7.37 excluded under
the same warm-mean convention this record's sweep used),
warm pp512 195.1 vs ~174 (+12%, a CPU-side effect of the
higher per-core clocks; decode is the primary metric and
it is up too). **The adopted arm A number stands on the
2687W pair — +4.6% over the adoption figure.** The seat
shape of record then changed the same day: the owner
switched the seat to the Strata + DFlash2 shape (see the
companion record), and this arm A shape is retained,
launcher untouched, as the rollback path. All seat
numbers in this record are at DDR3-1333; the DDR3-1866
set was installed later on 2026-12-12 (see the platform
page and the 1866 Triad record) and no seat re-baseline
at 1866 had been run when this record was filed.

**Long context is unproven-slow.** A 119,935-token probe
(q8_0 KV, fallback ncmoe 36 — the adopted shape cannot fit
a 131,072-token q8_0 KV at all) prefills at **111.00 tok/s**
(TTFT 1,080.57 s), decodes at depth at 12.49 tok/s, and
retrieves the planted needle correctly. Capability at depth
is intact; the cost is time — and the number is PRE-FIX
(the q8_0 sparse-attention fast path, upstream PR #33682,
is absent from both the pin and this build).

## Verdict

**ADOPTED (owner, 2026-12-11)** as an on-demand
automation-class seat on the arm A shape: upstream build
0c8a9726, single card, `-ncmoe 32`, KV f16, context ≤4096
as served. Riders, none hidden: the seat's engine is not
the fleet pin (the pin cannot load this model; a re-pin is
a separate decision); the proven regime is short-to-mid
context; a post-swap re-baseline is owed, because the
adopted shape is CPU-expert-bound and the pending swap
targets exactly that bottleneck. A second engine measured
faster on the same card the same day — that result, and
the seat-shape decision it poses, is filed as its own
record (Strata + DFlash2).
