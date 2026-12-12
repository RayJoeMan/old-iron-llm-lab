# Grading the answer vs grading the process: on fleet data the gap is +12.0 points — and answer-only grading passes 45% of its failures as successes

- **Date:** 2026-12-07 (measured)
- **Platform:** fleet verification harness — the frozen
  VERIFY set and its production graders; judge seat
  DeepSeek v4-pro (the designated alternate judge was
  rate-limited out of the run; recorded in the report).
- **Source record:** PT-002 run report, 2026-12-07
  (`pt-002-webrelay-2026-12-07.md`). Filed in `docs/` as
  a completed test record (no F-number).

## Question

A verification paper claims grading a worker's *process*
(relayed intermediate evidence) beats grading its final
answer alone by 18–33 points. What is the gap on the
fleet's own verification data — and what does answer-only
grading actually cost in false passes?

## Measured result

**The gap is real and clears the pre-registered bar:**
**+12.0 points** on fleet data (bar ≥10). The paper's
18–33 point range is not reproduced — the fleet's number
is smaller, and it is the fleet's number that governs
fleet practice.

**The false-pass anatomy is the finding that matters.**
Under answer-only grading: headline accuracy 56% — but
**5 of its non-successes were graded as passes (45% of
non-successes)**: wrong work, certified. Under process
grading: accuracy 76%, and exactly **1 false-pass (9% of
non-successes)**. Answer-only grading does not merely
score lower; it manufactures confidence in failed work at
five times the rate.

**Known gap, named in the report:** one frozen-set item
(Q59 in the fleet's numbering) fooled *both* arms — the
process grader is better, not immune. Process grading
also costs more per verdict; the report prices the gap,
and the fleet's fail-closed practice already pays it.

## Verdict

**Gap measured: +12.0 points; the paper's direction
confirmed on fleet data at a smaller magnitude.** The
operational consequence predates this test and is
reinforced by it: answer-only grading stays barred from
any fleet gate that ships work — its false-pass rate is
the disqualifier, not its accuracy. (The formal ruling
closing this item is the owner's and is recorded as owed
in the fleet record; the measurement stands either way.)
