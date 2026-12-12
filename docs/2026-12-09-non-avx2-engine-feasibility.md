# Three "AVX2-required" engines audited for the no-AVX2 floor: two have no AVX2 requirement in code at all — and all three are still not worth porting

- **Date:** 2026-12-09 (desk study; read-only — nothing
  built or run)
- **Platform:** the fleet floor under test — Fortress,
  2× Xeon E5-2660 v2 (Ivy Bridge: AVX, **no AVX2/FMA3**,
  F16C present), Quadro RTX 4000 (sm_75, 8192 MiB),
  CUDA 13.1, 128 GB DDR3. One engine was audited against
  its public repository only (a full clone did not
  complete; the census says so where it matters).
- **Source record:** non-AVX2 feasibility study,
  2026-12-09 (`non-avx2-feasibility-2026-12-09.md`).
  Filed in `docs/` as a completed test record (no
  F-number).

## Question

Three engines that claim AVX2-class floors — dllama
(distributed CPU inference), PowerInfer (sparsity-aware
inference), KTransformers (CPU/GPU hybrid MoE offload) —
are each interesting for old hardware. Which of them has
a *genuine* AVX2 floor in code, and is any of them worth
porting to the Ivy Bridge + Turing floor?

## Measured result (source census, not benchmarks)

**dllama — no AVX2 in code.** Zero AVX2 intrinsics, zero
AVX2 build flags; a complete scalar fallback exists for
every SIMD path (the Q8_0 dot product degrades to a
scalar loop). Its documented AVX2 floor is documentation,
not code. It is still not worth it: the design runs 2^n
lockstep workers, so a fleet of 2–3 nodes buys one useful
topology; the model must be converted to a bespoke
format; and its GPU story is Vulkan-only. Verdict driver:
topology and format, not ISA.

**PowerInfer — no AVX2 in code.** Its only AVX2-gated
unit is optional (a predictor-training tool, behind an
explicit opt-in flag); the runtime's SIMD paths are
guarded with complete scalar fallbacks. It is still not
worth it, for a structural reason: its sparsity mechanism
does not exist for the fleet's model family — the
activation function it exploits is absent from SwiGLU
models, and its released predictors cover Llama-2 only.
The sparsity-predictor training pipeline was never
released (the authors confirm this in their own issue
tracker), so the engine's premise cannot be reproduced
for modern models at all.

**KTransformers — the only genuine floor, and it is
real.** The CPU backend's build enum bottoms out at AVX2
(there is no AVX option to select); the official tutorial
requires AVX2+FMA; and the source **explicitly excludes
sm_75** ("Turing not supported" in the engine's own
MoE-offload documentation), with CUDA <12 builds refused.
Its census is partial (public pages only — the clone did
not complete), but every published page agrees, and the
exclusion is stated, not inferred.

**The standing answer for this floor** is therefore not a
port: it is the pinned llama.cpp `ivybridge` build +
CUDA on Turing + RPC distribution + the MoE offload
levers (the `--moe-cache-mib` record in this update
prices them). That stack already covers what these three
engines promise, on hardware they exclude or cannot use.

## Verdict

**All three NOT-WORTH-IT — each for a non-ISA reason.**
The durable finding is the pattern: two of three
"requires AVX2" claims dissolved under a source census
(the floor was in the README, not the code), and the
third's real floor was an explicit GPU exclusion, not
the CPU ISA at all. Audit the code before believing the
floor — the same lesson the 20-engine audit (filed in
this update) measured at scale.
