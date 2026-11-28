# Nemotron-3-Nano-30B as judge: well-formed, fixture-perfect, closer to the reference than the incumbent — and 1.46× too slow (F-118)

- **Date:** 2026-11-27 (measured 2026-11-26 → 2026-11-27)
- **Platform:** Mint — see `platforms/mint.md`; i7-6700HQ,
  32 GB, Nemotron-3-Nano-30B-A3B Q2_K keeper via llama-server
  (CPU-only, `-ngl 0`, ctx 8192, the GGUF's own chat
  template, temp 0, production VERIFY protocol, one attempt
  per item — well-formedness is the measured surface)
- **Source record:** Mint test chain item 10
  (`mint-test-chain-2026-11-25.md`).

## Question

Can the Q2_K Nemotron keeper earn a larger-validation /
tiebreaker judge role against the incumbent 30B judge, under
a four-condition bar: 24/24 well-formed, zero unsafe PASS on
defective fixtures, reference-judge agreement no worse than
the incumbent's minus 5 points, and median latency no worse
than the incumbent's?

## Measured result

Sets: the frozen 24 VERIFY items (F-116's set) + 12 fixtures
(6 valid / 6 defective) + latency reps — 52 calls total.

| | Nemotron Q2_K | Qwen3-30B (incumbent) |
|---|---|---|
| Well-formed verdicts (main 24) | **24/24** | 24/24 |
| Split | 13 PASS / 11 FAIL | 21 PASS / 3 FAIL |
| Median latency / verdict | **124.5 s** (mean 159.7, range 71–355) | 85.2 s |
| Agreement vs reference judge | **11/24 = 45.8%** | 9/24 = 37.5% |
| Fixtures | **12/12 correct** (0 unsafe PASS, 0 false FAIL) | 12/12 |

- Three of four conditions pass: well-formedness ✓ (zero
  malformed anywhere, fixtures included); zero unsafe PASS ✓;
  agreement **beats the incumbent's own** by 2 items against
  a floor of its agreement minus 5 points ✓.
- The failing condition is latency alone: **124.5 s vs the
  85.2 s bar (1.46×)**. The latency subset (items ×3 reps,
  median-of-medians 104.5 s) ran faster than rep 1 — warm
  page cache on the Vault-resident GGUF — and still missed.
  Load note: the GGUF lives on the Vault HDD; llama-server
  load took ~6 min vs ~144 s from SSD.
- Like the grammar judge (F-117) it errs stricter than the
  unconstrained incumbent, but less so.

## Verdict

**BAR FAILED on latency only — NO SEAT.** Per the item's
spec, the filed outcome is a roster note: Nemotron Q2_K is
a well-formed, fixture-perfect judge that agrees with the
reference more often than the incumbent does — and at
~1.46× the incumbent's median latency it does not earn the
larger-validation / tiebreaker proposal. The keeper model
is retained regardless (it is the smoke-verified keeper of
record); it simply holds no judge seat.
