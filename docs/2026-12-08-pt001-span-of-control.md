# Span-of-control orchestration, tested three ways: on real work the error rate is too low to exercise the claim — under injected errors, both seats catch everything at every span

- **Date:** 2026-12-08 (series measured 2026-12-07 →
  2026-12-08)
- **Platform:** fleet orchestration harness — the
  incumbent seat (DeepSeek v4-pro via the fleet router)
  and a challenger (DeepSeek v4-flash), spans 2 / 4 / 8
  workers, tasks from a TA1-qualified generator.
- **Source records:** PT-001 run report
  (`pt-001-natureswarm-2026-12-07.md`), PT-001B retest
  report (`pt-001b-natureswarm-retest-2026-12-07.md`),
  PT-001C error-injection report
  (`pt-001c-error-injection-2026-12-08.md`), all 2026-12.
  Filed in `docs/` as a completed test record (no
  F-number). Paper tests are run against the fleet's own
  bars; the paper's claim is described, not endorsed.

## Question

A swarm-orchestration paper claims wider spans of control
(more workers per coordinator) improve outcomes. Does the
claim survive contact with the fleet's own seats and task
families — measured on shipped-wrong rate, not vibes?

## Measured result, in three attempts

**Attempt 1 (real work): UNCONFIRMED — the catch channel
was never exercised.** All 6 cells (span 2/4/8 × both
seats) completed 12/12 tasks with **0 shipped-wrong** —
because the real worker error rate was **0/72**: there
were no errors for wider spans to catch. Cost per
completed task on the smaller seat *rose* with span
(1,690 → 2,328 across spans 2 → 8). A claim about error
catching cannot be confirmed by a run with no errors.

**Attempt 2 (harder tasks): stopped at the difficulty
screen, per its own stop rule.** A TA1-qualified set of
140 tasks × 3 attempts (420 real attempts) produced an
aggregate error rate of **0.48%** — exactly **1**
sometimes-solved task in the whole set. The 10–40%
difficulty band the design needed is unreachable with
this generator on these seats. The screen also caught a
generator defect and disclosed it: 4 tasks were invalid
(the workers were right; the tasks were wrong).

**Attempt 3 (error injection): the channel, exercised at
last.** With verified-wrong results injected at 25%,
**both seats caught 21/21 at every span** — shipped-wrong
0, false alarms 0/63. The claim remains **UNCONFIRMED**
on the paper's own terms, but now with the mechanism
genuinely exercised: at these spans, with this verifier
shape, there is no span at which catching degrades.
Named caveat, carried in the verdict: 18 of the 21
corruptions were off-by-one arithmetic errors in
single-numeric-field answers — the easiest corruption
class to catch. Method-level errors (a wrong approach
producing a plausible answer) are untested by this
series.

## Verdict

**Claim UNCONFIRMED after three attempts, each of which
taught something the previous design couldn't:** real
fleet work at these spans is too clean to test a
catching claim; difficulty screens can fail honestly
(and should stop the run, as this one did); and injected
errors prove the channel works for the corruption class
injected — no further. The fleet keeps its current span
practice; nothing in this series prices a change.
