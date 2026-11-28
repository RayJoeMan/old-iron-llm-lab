# Q5_K_M is faster on the median and still does not earn the M4000 seat — the bar is a conjunction (F-110)

- **Date:** 2026-11-28 (measured)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  M4000 (sm_52, **8192 MiB**), driver 580.178.04, llama.cpp
  build 2c192444c + Ollama serving the VERIFY seat live as
  found; governor schedutil, numa_balancing=1, THP madvise
- **Source record:** Post-burn battery T15 (`T15-result.md`);
  closure of the related T13 entry is recorded at the end.
  Validation semantics per F-112 (512-token replay budget;
  invalid = empty-after-think-strip). "Newly false-accepted
  criticals" is unscorable as registered — the freeze has no
  gold labels.

## Question

Does Q5_K_M displace Q4_K_M as the quant of the VERIFY seat
model (Qwen3-8B) on the M4000, under a pre-registered
conjunction: median ≥10% faster, paired 95% lower bound
>1.00×, p95 regression ≤+5%, validation non-inferior?

## Method

ABBA order (incumbent-Ollama, incumbent-llama, Q5, Q5,
incumbent-llama, incumbent-Ollama) on the seat card with the
production seat live as found; the frozen 12-row VERIFY set
at shape 1; plus llama-server envelope rows (raw decode /
prefill) at two prompt shapes. IQ4_XS was **not measured** —
it is not on-box, and requantizing from the Q4_K_M blob
would break the same-source rule; recorded, not substituted.

## Measured result

| arm | items/h | median s | p95 s | validated |
|---|---|---|---|---|
| incumbent-Ollama (clean cell) | 90.9 | 40.07 | 45.11 | 9/12 |
| incumbent-llama | 86.0 / 86.0 | 45.08 / 45.20 | 46.07 / 46.09 | 7 / 7 |
| **q5km** | **103.4 / 103.4** | **31.29 / 31.29** | 48.07 / 48.09 | 10 / 10 |

Clause scoring against the clean incumbent cell:

- median 31.29 vs 40.07 = **−21.9% ✓** (≥10% required);
  throughput +13.8%
- p95 48.08 vs 45.11 = **+6.6% ✗** (cap +5%; the p95 of a
  12-item cell is a near-max statistic and fragile — but the
  bar is the bar)
- validation 20/24 (83.3%) vs 9/12 (75%) → **non-inferior ✓**
- paired 95% lower bound: vs the same-vehicle incumbent,
  median ratio 1.133, bootstrap CI **0.959–1.605 ✗** (LB
  must clear 1.00). The paired bound against the Ollama
  incumbent is **not computable** — the clean cell's per-item
  rows were overwritten by the second cell (the T14 runner
  flaw), so the surviving pairing is the llama one.

One incumbent cell is **excluded as test-contaminated**: the
seat model had expired under `OLLAMA_KEEP_ALIVE=30m` during
the llama arms, and its reload landed partially CPU-offloaded
(recorded size 5,986,561,555 vs the as-found 5,586,592,726,
of which only 779,647,713 B was VRAM-resident). The seat was
restored byte-identically after the leg and verified.

Envelope rows (llama-server, medians): raw decode slightly
favors the incumbent at both prompt shapes (11.60 vs 10.99;
10.76 vs 10.26 tok/s); prefill favors Q5 (~102.8 vs ~96.5;
~106.5 vs ~100.2). The tension between the two vehicles'
pictures is stated rather than smoothed over.

## Verdict

**NOT ADOPTED.** Q5_K_M is decisively faster on the median
and non-inferior on validation — and the conjunction fails
on the paired lower bound and the p95 cap. The incumbent
Q4_K_M stands on the M4000 seat.

**Related closure (T13):** the residency/quant follow-on
entry closed with **no arms run** — its admission rule
required a survivor of the earlier quality screen (T5),
which produced zero survivors (Q5_K_M's KLD ratio 0.5014×
missed the ≤0.5× bar by 0.28%, paired LB 0.9877, decode
0.90× — NO REPLACEMENT on all three criteria). With no
surviving candidate there was no quant to re-measure
residency for; Q4_K_M remains the quant of record for all
GPU seats. A future quant earns a follow-on only by
surviving a T5-class screen — a new battery entry, not a
revival of this one.
