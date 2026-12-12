# Twenty inference engines audited at source level against one old-hardware floor: 11 run unpatched, 3 are a flag or a line away, exactly 4 floors are genuine

- **Date:** 2026-12-10 (desk audit; read-only — nothing
  built, run, or patched)
- **Platform:** the audit floor is Fortress — 2× Xeon
  E5-2660 v2 (Ivy Bridge: AVX, **no AVX2/FMA3**, F16C
  present), 3× Quadro RTX 4000 (Turing sm_75, 8192 MiB),
  CUDA 13.1 (sm_75 is the offline-compile floor), driver
  595.112.07, 128 GB DDR3. Secondary: the Mint (i7-6700HQ,
  AVX2; GTX 960M sm_50, 2 GB).
- **Source record:** Q139 engine-compat audit, 2026-12-10
  (`q139-engine-compat-audit-2026-12-10.md`; 20 trees
  cloned read-only, every verdict carrying file:line
  evidence in the lane's annex). Filed in `docs/` as a
  completed test record (no F-number). **Every RUNS
  verdict below is a source-level claim** — no block found
  in source; only a bench proves an engine serves.

## Question

The fleet kept meeting engines that "don't run on our
hardware." How much of that is real? Audit the field —
20 engines — against the floor, classify each
(RUNS / FLAGS-ONLY / GATING / GENUINE FLOOR), and rank
what a port would cost and whether the fix generalizes
upstream or is old-hardware-only.

## Measured result

**The fleet's problem is much smaller than the pattern
felt.** Of 20 trees: **11 RUN at source level with no
patch at all** (Strata, vLLM, ExLlamaV2, MLC-LLM in-tree,
mistral.rs, candle, ORT GenAI, TabbyAPI, LocalAI,
Xinference, GPT4All); 2 more are one flag away (LMDeploy;
mistral.rs's accelerated paths); 1 is one gencode line
away (SGLang). **The genuine floors are exactly four:**
the Basalt lineage's main path (NVFP4/TMA instruction
dependence), TensorRT-LLM (the architecture was
deliberately removed upstream — the sm_75 kernel bodies
do not exist in the tree to enable), ik_llama.cpp (an
AVX2 iqk layer), and one Kindi sub-path (its CPU-expert
C code: unguarded AVX2/FMA intrinsics built with
`-march=native`, which should fail to compile on Ivy
Bridge — a bench compile settles it). Everything else
that "didn't run" was defaults, gates, or never actually
checked in source.

**The named finds:**

- **SGLang is the audit's one clean GATING case:** the
  runtime's floor is explicitly sm_75 (with an fp16
  downgrade), but the kernel package's AOT list never
  compiles sm_75 gencode. The fix is one list entry —
  and it generalizes: any Turing user hits this.
- **vLLM treats Turing as a supported, special-cased
  arch**; its capability-filtered backend registry lands
  Turing on Triton attention by construction. The open
  questions are purely runtime (8 GB KV fit, tok/s).
- **The Basalt lineage's forks are the informative
  negative:** reaching sm_89 from sm_120 took compiling
  out FP4 paths, dead-coding TMA, and converting data to
  bf16×2 — and the result still ships cp.async and E4M3
  conversion PTX, both post-Turing. Each arch generation
  down in this lineage is a kernel-body project; sm_75
  sits below two further instruction cliffs. Priced deep,
  ranked last, deliberately not queued.
- **Driver-interface census:** no engine in the field
  leans on CUPTI or MPS on its serve path (the open-source
  driver's profiling gap blocks profiling features, not
  serving). Unified memory in executed code appears only
  in TensorRT-LLM (moot — arch refused). The engines that
  lean on the driver's PTX JIT inherit a different driver
  risk class than the AOT engines.
- **Corrections the audit makes to the fleet's own
  record:** Kindi *does* have MoE expert tiering and MTP
  on the serve path (default-off on Turing because it
  measured no gain on a T4 upstream); a stale "kernels
  need sm_80+" header comment in Strata's tree contradicts
  its actual guard, which refuses only below 7.5.

## Verdict

**The rectification queue, ranked** (fleet value ×
patchability, general/upstreamable fixes first): SGLang
gencode patch + bench; LMDeploy 75-real bench (zero
patch — an arch flag restores it); the Strata serve bench
(queued separately, and since run — see the Strata
record); vLLM Turing bench; ExLlamaV2 + TabbyAPI benches;
Kindi bench (incl. the compile question); then two desk
follow-ons (MLC-LLM's TVM dependency; ORT GenAI's package
arch list). **Deliberately not queued:** a Basalt sm_75
port, TensorRT-LLM, and an ik_llama AVX iqk rewrite. Each
queued lane takes its own brief and the owner's
per-codebase approval; this audit authorizes none of
them. The standing lesson: on old hardware, "doesn't
run" is a hypothesis to audit in source, not a fact to
route around — 17 of 20 times here, the wall wasn't one.
