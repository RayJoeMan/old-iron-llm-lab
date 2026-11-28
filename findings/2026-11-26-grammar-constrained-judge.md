# A JSON-schema judge is 3.7× faster and stricter: the schema kills the reasoning preamble that ate the verdict time (F-117)

- **Date:** 2026-11-26 (measured; protocol adopted by the
  owner, 2026-11-27)
- **Platform:** Mint — see `platforms/mint.md`; i7-6700HQ,
  32 GB, qwen3:30b-a3b via Ollama (temp 0, think off, one
  attempt each), production VERIFY prompt plus a
  JSON-schema `format` constraint
  ({verdict: PASS|FAIL, defects: [string]})
- **Source record:** Mint test chain item 9
  (`mint-test-chain-2026-11-25.md`).

## Question

The unconstrained 30B judge spends ~85 s per verdict, most
of it reasoning preamble. Does constraining the output to a
JSON schema — same frozen set, same prompt — keep the
verdicts while cutting the latency?

## Measured result

The frozen set is F-116's 24 items, re-scored under the
schema; the comparators are the frozen unconstrained
verdicts from both judges.

| | Grammar (schema) | Production protocol (matched 8, same day) | Unconstrained 30B |
|---|---|---|---|
| Median latency / verdict | **22.96 s** (20.09 s on the matched 8) | 81.38 s | 85.2 s |
| Split | 9 PASS / 15 FAIL | 8 PASS / 0 FAIL (subset) | 21 PASS / 3 FAIL |
| Malformed / reasoning leaks | **0 / 0 (24/24 clean)** | 8/8 well-formed | 24/24 well-formed |
| Agreement vs cloud judge | **13/24 = 54.2%** | — | 9/24 = 37.5% |
| FAIL-class recall vs cloud judge | **11/18 = 61.1%** | — | 3/18 = 16.7% |

- **All three bar conditions pass, no kill triggered:**
  matched-8 latency ratio **0.247×** (bar ≤0.5×); agreement
  4 items *better* than the unconstrained run (bar: no worse
  than its 9 minus 1); FAIL-class recall nearly 4× higher,
  not lower. Kill checks: reasoning leaks 0 (kill at >2),
  malformed JSON 0 (kill at any).
- The schema judge **errs strict** — it fails 4 drafts the
  cloud judge passes — the mirror image of the
  unconstrained 30B, which erred lenient (passed 15 the
  cloud judge failed). When the cloud judge said FAIL,
  grammar agreed 11/18; when it said PASS, only 2/6.
- Caveat, part of the record: agreement is still only
  54.2% in absolute terms. The grammar judge is a stricter,
  faster judge, not a cloud-identical one.

## Verdict

**BAR PASSED — the schema protocol is the recommended
judge shape, and was adopted by the owner on 2026-11-27.**
Constrained decoding removes the reasoning preamble that
drove the ~90 s verdicts, cutting median latency ~3.7×
while moving the local judge *closer* to the reference
judge on both agreement and FAIL-class recall.
