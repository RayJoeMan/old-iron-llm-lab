# Upstream's `--moe-cache-mib` is real, exact, and beats the fork built to replace it: at matched VRAM the flag out-decodes the nopause cache 32.12 vs 27.80 tok/s

- **Date:** 2026-12-08 (measured)
- **Platform:** Fortress — 2× Xeon E5-2660 v2 (AVX + F16C,
  no AVX2/FMA3), 128 GB DDR3-1333, one Quadro RTX 4000
  8192 MiB (sm_75) as the bench card, host driver
  595.112.07. Builds: llama.cpp upstream 0c8a9726 and the
  icecore-engine fork ff7957b6. Test model Qwen4-35B-A3B
  Q4_K_M unless a phase names another.
- **Source record:** Q85 icecore-engine panel program run
  report, 2026-12-08
  (`q85-icecore-engine-panel-program-2026-12-08.md`).
  Filed in `docs/` as a completed test record (no
  F-number).

## Question

A fork of llama.cpp adds a GPU-resident "nopause" expert
cache for MoE offload. Two things needed pricing before
any seat question: (1) is upstream's own `--moe-cache-mib`
flag — present in the source, silent in the logs — a real
comparator or a phantom? (2) At matched peak VRAM on a
quiet host, does the fork's mechanism actually beat the
flag, and beat plain `-ncmoe`?

## Measured result

**Phase 0 — the flag is VERIFIED-LIVE, to the MiB.**
Control launch (no flag): 3,362 MiB loaded. Flagged
launch (`--moe-cache-mib 3882`): 7,244 MiB loaded — a
delta of **exactly 3,882 MiB**, dead-center of the
pre-registered ±10% band, and the flagged launch serves
(256-token decode at 22.9 tok/s). The machinery logs
nothing about itself; the VRAM delta is the evidence, and
it is exact. (The driver's auto-verdict printed INERT —
a false positive from a bare substring grep matching
routine unused-tensor warnings, byte-identical in the
control launch. The adjudication is filed; a
log-evidence bar needs exact signatures, not substrings.)

**Phase 1 — the fork is correct.** Residency-invariance:
288 cells (cache slots × pool-class × order, cold + warm)
compared on content and token counts — **zero divergent
prompts**; cache size, cache state, prompt order, and the
pool switch all leave greedy output token-identical. The
GPU-LRU stale-expert failure class is not live in the
tested matrix. Verdict identity against a frozen
reference set: zero flips, zero new false-passes.

**Phase 2 — the margins, at matched peak VRAM
(7,220 ±150 MiB band), quiet host, interleaved blocks:**

| arm | decode (tok/s) | prefill (tok/s) | peak VRAM |
|---|---|---|---|
| fork, nopause 32 slots | 27.80 | 418.9 | 7,197 |
| fork, nopause 1 slot | 19.15 | 373.0 | 5,397 |
| **upstream `--moe-cache-mib 3882`** | **32.12** | **524.1** | 7,347 |
| upstream `-ncmoe 33` (calibrated) | 26.89 | 484.8 | 7,369 |

- Mechanism vs cache: **nopause / cache-mib = 0.865×** —
  upstream's CPU-lookup cache decodes ~16% *faster* than
  the fork's GPU-resident cache at matched VRAM, and
  prefills faster too.
- Residency within the fork: nopause-32 / nopause-1 =
  1.452× (hit rate 64–68% at 32 slots vs 36–41% at 1).
- The fleet decision number: **nopause / matched-VRAM
  `-ncmoe` = 1.034×** — inside run-to-run spread. An
  earlier program's 4.19× claim for the mechanism does
  not survive a matched-VRAM baseline on a quiet host;
  it measured an unmatched baseline under contention,
  and it is retired here by name.

**Phase 3 — the fork's gate is open.** The fork loads
and serves both incumbent MoE models (Qwen3-30B-A3B;
Qwen3-Coder-Next 80B in its standard shape), with the
nopause cache engaging on both (30B: 4,888 MiB cache for
16,740 MiB of host experts, 0% CPU misses) — the op is
not Qwen4-only at runtime; it hangs off the shared MoE
graph builder, as the source read predicted.

## Verdict

**The comparator is real and it wins.** There is no
measured decode case for replacing `-ncmoe` with the
fork's mechanism on the 8 GiB cards: it ties plain
`-ncmoe` at matched VRAM and loses to a flag the upstream
build already has. No fork adoption follows. Two riders
travel with the numbers: the cache's benefit is
size-class-bound (on a 35B at 8 GiB the same flag is a
net loss in every shape that fits — see the Qwen4 seat
record), and any future seat trial of the fork would
have to overcome these margins, which are now the
evidence of record.
