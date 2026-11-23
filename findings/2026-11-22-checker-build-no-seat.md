# An in-house checker at ~300× the incumbent's speed still loses the seat — on recall, at the false-confirm caps (F-106)

- **Date:** 2026-11-22 (measured)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  training ran on a pinned per-socket CPU cell (numactl node 0,
  the cell rule) because no GPU met the ≥3.5 GB free-VRAM bar
  at build time; the AVX-only Xeons dictated the design (below)
- **Source record:** Checker build final report, 2026-11-22
  (`checker-build-2026-11-22.md`).

## Question

Can a small checker trained in-house on the pipeline's own
verdict gold — input: a track's crops + the reader's proposed
number; output: CONFIRM / ABSTAIN / REFUSE with calibrated
confidence — take the checker seat from the incumbent
Qwen3-VL-8B, which costs a 48.2 s median per item on the
M4000?

## Method

Data: 1,801 decided items → **1,607 gold** after exclusions
(188 frozen-eval keys excluded by key, plus 6 items caught
by a crop-md5 hash guard whose crops collided with eval
crops under different keys). 2,669 labeled examples: 945
positives, 1,724 negatives (including 945 synthetic confusion
negatives: ±1-digit / digit-swap variants of confirmed
numbers). Train/val split group-disjoint by (game, track).
Design, dictated by the CPU wall: frozen ResNet-18 features
precomputed once; an evidential Dirichlet head (calibrated
abstention, u = 2/S) trained on the cache; cycle 2 adds
layer-4 fine-tuning on cached layer-3 features; cycle 3 adds
a kind-weighted loss. Thresholds grid-fit on the validation
split only — never on the frozen evals. Scored on frozen
subset150 against pre-stated bars anchored to the incumbent:
precision > 81.0%, recall-KT > 54.7% (⇒ ≥48 of 86 true
proposals confirmed), false-confirm rates no worse than the
incumbent's under the same protocol. A third-source split
(the 38-item A8 audit game, owner-verdicted) cross-checks.

## Measured result

| Checker | Precision | Recall-KT | FC wrong (of 22) | FC reject (of 64) | Speed/item |
|---|---|---|---|---|---|
| Incumbent Qwen3-VL-8B (confirm protocol) | 88.2% (45/51) | 52.3% (45/86) | 2 | 4 | ~48.2 s median |
| Cycle 1 — frozen features + EDL head | **91.2%** ✓ | 36.1% ✗ | **0** ✓ | 3 ✓ | 374 ms |
| Cycle 2 — + layer-4 fine-tune | **87.2%** ✓ | 39.5% ✗ | 1 ✓ | 4 ✓ (at cap) | 154 ms |
| Cycle 3 — + kind-weighted loss | 84.2% ✓ | 37.2% ✗ | 1 ✓ | 5 ✗ | 23 ms |

- Every cycle beats the precision bar and holds
  false-confirm discipline at or near the incumbent's; every
  cycle fails recall. The best cycle (2) confirms 34 true
  proposals where the bar requires ≥48.
- **The binding constraint is the false-confirm caps, not
  the headline bars.** A threshold-frontier probe on cycle-2
  weights shows the frozen set *can* reach 48 confirms at
  ~81% precision — but only at operating points where
  false-confirms exceed both caps (4 vs cap 2; 7 vs cap 4).
  At every validation-legal operating point the model runs
  out of confirmable true items ~14 early.
- Third-source agreement: on the A8 audit game all three
  cycles score **zero false confirms** — and decline
  (refuse/abstain) roughly two-thirds of the items the owner
  confirmed. The recall weakness again, not precision.
- Val→eval transfer is noisy at this data scale: cycle 3
  won its validation split and lost on the frozen eval.
  1,607 gold items is thin for this frontier — stated in
  the source as the first named reopening condition (more
  verdict gold), ahead of a stronger backbone (blocked by
  the same AVX-only wall that shaped the design) and an
  extra evidence channel (EasyOCR's read as a second
  proposal channel).

## Verdict

**NO SEAT.** The in-house checker is real, well-calibrated,
and ~130–2,000× faster than the incumbent per item — and it
is not accurate enough at the required recall to take the
seat. The incumbent keeps it. Published because the failure
is informative: at this gold scale, a checker's problem is
not saying yes too loosely; it is being unable to say yes
often enough without breaking the false-confirm caps that
make a checker worth having.
