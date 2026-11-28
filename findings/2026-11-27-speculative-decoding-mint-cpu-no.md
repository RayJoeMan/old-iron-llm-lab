# Speculative decoding on a 4-thread CPU loses 9–23% in every shape — the draft predicts well and still doesn't pay (F-119)

- **Date:** 2026-11-27 (measured)
- **Platform:** Mint — see `platforms/mint.md`; i7-6700HQ
  (4c/8t), 32 GB, bundled llama.cpp `llama-server` (0.9.0-dev),
  targets on CPU (`-ngl 0`), draft qwen3:0.6b,
  `--spec-type draft-simple`, n-max 8, p-min 0.75, q8_0 KV +
  flash attention on both models
- **Source record:** Mint test chain item 11
  (`mint-test-chain-2026-11-25.md`).

## Question

Does a 0.6B draft earn "keep as draft" for the 4B and 8B
targets on CPU? Bars: 4B ≥1.25× decode with 15/15
byte-identical outputs; 8B ≥1.4× with ≥4/5 identical per set.
Frozen prompt sets built before inference (15 drafting
prompts for the 4B; 5 drafting + 5 judge prompts for the
8B), temp 0, 3 reps per prompt.

Two build facts shape the result: both installed llama.cpp
builds on this box are CPU-only (no CUDA backend), so the
draft ran on CPU, not the 960M — the spec's "where the build
allows" condition does not hold here. And without
`--spec-type draft-simple` the draft loads but speculative
decoding never engages (caught in pre-run smokes, not in
the scored run).

## Measured result

| Target / set | Baseline | Draft | Ratio | Acceptance | Byte-identical |
|---|---|---|---|---|---|
| qwen3:4b drafting (15) | 7.05 tok/s | 5.53 | **0.784×** | 76.0% | 4/15 prompts |
| qwen3:8b drafting (5) | 3.81 | 3.46 | **0.907×** | 88.3% | 0/5 |
| qwen3:8b judge (5) | 3.07 | 2.38 | **0.775×** | 71.2% | 0/5 |

- **FAILED on both targets, both conditions.** No kill
  triggered: acceptance stayed above the 40% floor
  everywhere (68.7–88.3%); zero crashes, zero OOMs, 0 errors
  in 150 records.
- The draft predicts *well* (71–88% acceptance) — the
  failure is pure overhead. On a 4-thread CPU the draft's
  own forward passes plus batched verification cost more
  than the target passes they save.
- The identity failures are real and attributable: each arm
  is perfectly self-deterministic (all 3 reps byte-identical
  within every arm/set), but batched verification shifts
  logits enough to flip near-tie greedy picks (first
  divergences at chars 86–526), after which generation
  diverges.

## Verdict

**NO — the 0.6B does not earn "keep as draft" on this
hardware.** Speculative decoding is a net decode loss of
9–23% in every measured CPU shape, and it does not preserve
byte-identity under greedy decoding. This is the published
negative prior for CPU speculative decoding, now measured
first-hand. (The GPU-side result is a different question —
on Fortress, same-card drafting wins +42% at the right
draft length; see the 2026-11-08/09 speculative-decoding
entries.)
