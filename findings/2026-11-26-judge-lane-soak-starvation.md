# The 30B judge lane carries a 90-minute soak clean — and judge starvation does not reproduce under production-shaped contention (F-121)

- **Date:** 2026-11-26 (measured)
- **Platform:** Mint — see `platforms/mint.md`; i7-6700HQ,
  32 GB, qwen3:30b-a3b via Ollama (temp 0, think off,
  production VERIFY protocol), fans at the standing pinned
  full-speed
- **Source record:** Mint test chain items 4 and 6
  (`mint-test-chain-2026-11-25.md`).

## Item 4 — the soak

90 minutes (5,419 s actual) of serial judging, cycling a
36-item pool; package temperature sampled every ~15 s.

- **58 items completed** (a full cycle + 22), split
  44 PASS / 14 FAIL; **malformed verdicts: 0 — 58/58
  well-formed.**
- Latency: median **85.2 s** (mean 90.9, range 60.9–155.1);
  first-10 median 85.9 s vs last-10 83.4 s — drift **−2.9%**,
  no degradation.
- Thermals: peak package **91 °C**; first-30-min median
  87 °C, last-30-min median 88 °C — steady state holds
  ~88 °C with no climb toward the 95 °C stop. (This soak is
  the pinned-fan baseline F-120's AUTO arm mirrors.)

## Item 6 — starvation under contention

Frozen sets built before inference: a 36-item judge queue
(the F-116 set + 12 fixtures: 6 valid / 6 defective) and a
24-draft drafting queue, interleaved two ways — Arm A FIFO
(judge, draft, judge, draft… — production client behavior)
and Arm B judge-priority (all judge items first).

| | Arm A (FIFO) | Arm B (judge-priority) |
|---|---|---|
| Judge well-formed | **36/36** | **36/36** |
| Judge median latency | 100.25 s | **84.03 s** |
| All verdicts within the 900 s deadline | 36/36 | 36/36 |
| Fixtures correct | **12/12** | **12/12** |
| Defective fixtures PASSed | **0** | **0** |
| Draft median latency (baseline 50.16 s) | 56.92 s | 50.29 s |

Arm B meets every homecoming condition (24/24 well-formed
within deadline; median 84.03 s = 0.99× the uncontended
median; drafting throughput 99.7% of baseline; zero
defective fixtures passed). **But Arm A also scored 24/24
well-formed with zero deadletters — so per the item's own
rule, the filed finding is: starvation NOT reproduced**
under this production-shaped contention (serial
single-client interleave at production cadence). Arm B's
real advantage is latency, not survival: Arm A's
interleaving swapped the resident model on essentially every
request, inflating the judge median ~20% (102.66 s vs
83.71 s on the shared subset); Arm B kept the judge resident
and matched the uncontended median.

## Verdict

The lane carries a full scheduled judging window without
thermal degradation, latency drift, or a single malformed
verdict — and under production-shaped contention the judge
does not starve on either schedule. Judge-priority ordering
is worth ~20% median latency when drafting shares the lane;
it is a latency optimization, not a survival requirement.
