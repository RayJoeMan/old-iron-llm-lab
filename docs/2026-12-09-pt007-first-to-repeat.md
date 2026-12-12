# First-to-repeat sampling vs majority vote: at m=5 it ties majority-64 exactly — at 53% of the rollouts, against a bar of 10% cost and 70% gain recovery. Bar not met.

- **Date:** 2026-12-09 (measured)
- **Platform:** hosted seats via a public router —
  primary seat gpt-4o-mini (passed the pre-registered
  seed-honouring protocol); a second seat passed the
  protocol then was rate-limited out at calibration and
  its draws excluded; a third failed the protocol with
  degenerate draws. Frozen set: 146 items (27 easy /
  119 hard), TA1-qualified. 10,512 draws, $4.44 total.
- **Source record:** PT-007 step-zero-extension report,
  2026-12-09 (`pt-007-stepzero-extension-2026-12-09.md`;
  the earlier run stopped at step zero when no seat
  honoured seeds — that stop is part of the record).
  Filed in `docs/` as a completed test record (no
  F-number).

## Question

A sampling paper proposes first-to-repeat (F2R): sample
until an answer repeats m times, instead of a fixed
majority vote — claiming most of majority voting's gain
at a fraction of its rollouts. Pre-registered fleet bar:
recover ≥70% of the majority-64 gain at ≤10% of its
rollout cost.

## Measured result

| strategy | accuracy | mean rollouts |
|---|---|---|
| pass@1 | 0.2808 | 1 |
| majority-16 | 0.3425 | 16 |
| majority-64 | 0.3356 | 64 |
| F2R m=2 | 0.3014 | — |
| **F2R m=5** | **0.3356** | **33.8 (52.8% of 64)** |

F2R m=5 lands **exactly** on majority-64's accuracy —
the parity is real. The economics are not the paper's:
gain recovery **0.375** (bar ≥0.70), cost fraction
**0.281** (bar ≤0.10). F2R m=2 recovers less. The
secondary readout is its own small finding: majority-16
(0.3425) edges majority-64 (0.3356) on this set — past a
point, more votes stop buying accuracy here. The scorer
was re-run byte-identical after the measurement
(determinism check in the report).

## Verdict

**BAR NOT MET.** First-to-repeat is a genuine
cost-halving at equal accuracy — 53% of the rollouts for
the same score — and that is worth knowing; it is not
the order-of-magnitude saving the claim needs, and
against the pre-registered bar (70% recovery at 10%
cost) it fails on both prongs. The fleet does not adopt
F2R as a default sampling strategy. The step-zero history
travels with the verdict: the first attempt at this test
stopped before measuring anything because no available
seat honoured the seed protocol — a reproducibility
finding about hosted seats in its own right.
