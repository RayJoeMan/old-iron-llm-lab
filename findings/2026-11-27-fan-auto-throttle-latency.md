# Fan AUTO loses on clocks, not temperature: +50.4% judge latency under a 90-minute soak (F-120)

- **Date:** 2026-11-27 (measured)
- **Platform:** Mint — see `platforms/mint.md`; ASUS ROG
  GL752VW, i7-6700HQ, 32 GB, qwen3:30b-a3b via Ollama
  (temp 0, think off, production VERIFY protocol, single
  attempt), 5,400 s duration bound; fans AUTO
  (`pwm_enable` 2/2) vs the standing pinned full-speed
  (0/0) soak it mirrors
- **Source record:** Mint test chain item 12, against the
  item 4 baseline (`mint-test-chain-2026-11-25.md`).

## Question

The Mint's fans are pinned at full speed by standing
policy. Would the ASUS auto curve hold the same 90-minute
judging window just as well? Bar: peak ≤93 °C, zero new
thermal-throttle events, latency drift ≤5%, overall median
latency within 5% of the pinned soak.

## Measured result

| | AUTO | Pinned (baseline) |
|---|---|---|
| Items completed | 42 | 58 |
| Well-formed | 42/42 | 58/58 |
| Median latency / verdict | **128.13 s** | 85.21 s |
| First-10 → last-10 median | 154.76 → 119.62 s (−22.7%) | 85.91 → 83.4 s (−2.9%) |
| Package temp | peak **92 °C**; medians 90 °C | peak 91 °C; steady ~88 °C |
| New throttle events | **package count +6,817,719; throttle time +20,268,404 ms** | not snapshotted in the baseline |

The ≥96 °C safety guard never came close to triggering, and
fans were restored to pinned full-speed at run end and
verified.

## Verdict

**BAR FAILED (3 of 4 conditions) — AUTO is not
recommended; the standing pinned full-speed policy stands.**
AUTO does not lose on peak temperature (92 °C vs 91 °C, bar
met) — it loses on clocks: holding ~90 °C steady (vs ~88 °C
pinned) keeps the package deep in throttle territory for
the entire window, and the judge lane pays a ~1.5× latency
tax on every verdict (+50.4% median). The drift clause also
fails as written (−22.7% against a ≤5% band; the direction
is improvement, but the early-run penalty is itself part of
the AUTO cost — its first-10 median is 1.80× the pinned
baseline's).
