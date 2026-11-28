# Correction — provenance: F-38's 22.57 tok/s dual-split figure is an old-build, mixed-pair measurement with no loadable counterpart on the current fleet (F-113)

- **Date:** 2026-11-28 (provenance note accepted by the
  owner the same day)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`
- **Source record:** Post-burn battery T16 (`T16-result.md`);
  the gate it fed is filed as F-108. This file corrects the
  **provenance** of the published F-38 entry (2026-11-08,
  MoE placement: dual-GPU split) — F-38's numbers are not
  withdrawn; their conditions are.

## The correction

F-38's headline arm — dual-GPU layer split of the 30B MoE
at **22.57 tok/s eval** — is an **R10 measurement: old
build, the RTX+M4000 mixed pair, the UD Q3_K_XL file**. It
has been cited since as if it were a current-fleet
reference. It is not:

- On the current build (2c192444c) and the homogeneous RTX
  pair (2× 8192 MiB), the pure layer split of the 30B
  (17.3 GiB, Q4_K_M) **fails to allocate** —
  `llama_model_load` reports "unable to allocate CUDA0
  buffer" (17.3 GiB of model across 16.2 GiB of VRAM).
- The only dual-card 30B arrangement this hardware admits
  is layer + cpu-moe (10.90 / 10.75 tok/s decode), and
  single-card `--n-cpu-moe 36` beat it outright at the T16
  gate (F-108).
- The UD Q3_K_XL split itself was not re-run on the new
  pair — the (a) figure is **historical until it is**, and
  must be cited with its build, pairing, and file attached.

## Verdict

**PROVENANCE NOTE applied to F-38, 2026-11-28.** Current
policy: 30B MoE placement is single-card ncmoe36 (F-108);
dual-card 30B split is not a production shape on
2× 8192 MiB cards. F-38's remaining arms (the one-card
cache and offload measurements) stand as R10 records under
their own conditions — subject to F-107's warm-serving
re-measurement of the cache arm.
