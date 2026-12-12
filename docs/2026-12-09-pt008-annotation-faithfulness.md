# Document-annotation faithfulness, priced on samples: one corpus at 0.0 errors per 100 units, the other at 25.9 — the claimed 7–26× ratio is undefined against a zero denominator

- **Date:** 2026-12-09 (measured)
- **Platform:** desk measurement over published dataset
  samples — GroundTeX sample (40 pages, 710 units) and a
  streamed prefix of the DocGenome corpus (36 pages,
  282 units, 52.2 MB prefix of the full release; both
  samples pinned by commit in the fleet record).
- **Source record:** PT-008 counting report, 2026-12-09
  (`pt-008-counting-2026-12-09.md`). Filed in `docs/` as
  a completed test record (no F-number).

## Question

A dataset paper claims its annotation pipeline is 7–26×
more faithful than a predecessor corpus. Price both
corpora's actual error rates on samples, in errors per
100 annotated units, before believing the ratio.

## Measured result

| corpus | errors | units | pages | errors / 100 units |
|---|---|---|---|---|
| GroundTeX sample | 0 | 710 | 40 | **0.0** |
| DocGenome sample | 73 | 282 | 36 | **25.9** |

All 73 DocGenome errors are one class: **dropped
content** — annotated regions whose content is absent
from the record. The claimed 7–26× improvement ratio is
**undefined** against a zero denominator: with 0 errors
in 710 units, the 95% upper bound on GroundTeX's true
rate is ≈0.42/100, which puts DocGenome roughly **61×**
higher — the claim's direction survives and its
magnitude is, if anything, understated on these samples.

**Caveats, carried in the verdict:** the GroundTeX
sample contains **no tables**, so the table class is
untested on that side (a zero measured on absent classes
is not a zero); and 6 borderline Text-category fragments
on the DocGenome side would raise its rate to 28.0/100
if counted — the counting rule is stated in the report
so the number can be re-derived either way.

## Verdict

**Premise PRICED.** The newer corpus's sample is
error-free where the older drops a quarter of its units'
content; the ratio claim cannot be confirmed as stated
because ratios against zero are not numbers. For any
fleet use of document corpora, the operative facts are
the two rates and the error class — dropped content is
the failure to audit for, and a sample without tables
proves nothing about tables.
