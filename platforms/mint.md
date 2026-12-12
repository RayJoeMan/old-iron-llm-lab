# Platform — Mint (settled)

The fleet's laboratory: portable recipes (briefs, contracts, temperatures,
extraction rules) are proven here first, and a second machine's confirmation
run is still required before a recipe is adopted there.

## Fingerprint (as of 2026-11-06)

- **Machine:** ASUS ROG GL752VW laptop
- **CPU:** Intel i7-6700HQ (the fleet's only AVX2 CPU)
- **GPU:** NVIDIA GTX 960M, 2 GB — Maxwell, compute capability 5.0 (sm_50)
- **Driver:** NVIDIA 580.178.04 (the last driver branch supporting Maxwell)
- **OS:** Linux Mint
- **Serving:** Ollama 0.40.13, user-space systemd service
- **Service environment (load-bearing):**
  - `OLLAMA_FLASH_ATTENTION=1` — **required**: the q8_0 KV cache below makes
    llama-family models fail to load without it (found 2026-11-01, when the
    quick lane was silently broken until the fix)
  - `OLLAMA_KV_CACHE_TYPE=q8_0`
  - `OLLAMA_KEEP_ALIVE=30m`
- **Models on box:** qwen3:8b · llama3.2:3b · phi4-mini (phi-4-mini) ·
  gemma3:12b · qwen2.5vl:3b · nomic-embed-text
  - qwen3:4b is **retired** from every job class (measured, repeatedly —
  see the structured-drafting record in the working ledger)

## Measured baselines (GPU offload, driver 580 era)

| Model | Eval rate |
|---|---|
| llama3.2:3b | ~12.8 tok/s |
| qwen3:4b (retired) | ~9.2 tok/s |
| qwen3:8b | ~5.2 tok/s |

CPU-only baselines for the 8B were 1.56–2.72 tok/s before the GPU driver
landed — the driver/offload change, not any sampler setting, was the unlock.

## Run discipline (part of the fingerprint)

- **One heavy job at a time** — the box has one effective runner slot under
  queue load; a second model's request can queue indefinitely behind
  back-to-back generations.
- Load guardrails and an idle-box window for vision work are part of every
  run protocol; contention state is logged with results.
- Non-sensitive, fixed text only for experiments; everything a local model
  produces is a draft until the checker pass.

## Addendum (2026-12-11) — judge-lane re-baseline, November 2026

Source record: Mint judge homecoming check + thermal re-baseline, 2026-11-25, and the 2026-12-04 baseline-harness re-pin.

## What was measured (2026-11-25)

**Judge homecoming check.** The fleet's verification
judge (qwen3:30b-a3b, served by Ollama on the Mint) was
re-run against the frozen 12-item VERIFY set at the new
4096-token verdict cap, temperature 0: **12/12
well-formed verdicts** — the cap ends the truncation
class that motivated the check. Latency per verdict:
**median 89.7 s, mean 105.8 s, max 207.8 s** (1,269 s
total; eval tokens median 505 per verdict). The
comparison half of the check is recorded as an honest
empty: no verdicts from the cloud judge exist for these
12 items, so no agreement rate can be computed — the
search that established the empty is itemized in the
source report.

**Thermal re-baseline (auto fan curve).** Under the same
sustained 30B load: package **median 89.5 °C, mean
89.3 °C, peak 91 °C**, fans 3,300 / 3,300 RPM — identical
to the November 19 baseline. The planned dust blowout
between the two measurements was, on the owner's
correction, only ever planned and never done: this is
the unchanged standing baseline for sustained CPU
inference on this chassis (~90 °C steady-state, TjMax
100 °C), not a post-cleaning improvement. A full-speed
fan override exists and is measured (−5 °C package under
the same load); it is a sysfs write, reverts on reboot
unless persisted, and the box's standing state is
recorded in the fleet notes.

**Judge generation-rate re-pin (2026-12-04).** The
judge's pinned generation baseline was re-established
through the fleet's baseline harness (an `--establish`
run, on the owner's order): **11.457 tok/s**, replacing
the 7.509 tok/s pinned 2026-11-24 from a November 17
measurement. The old pin was stale, not the seat: nightly
probes read 10.951 (Dec 1), 11.439 (Dec 3), and 11.446
(Dec 4) tok/s against ~7.2 through November 30 — the seat
has run at the faster rate since the 32 GB RAM upgrade,
with prompt processing ~613 tok/s vs the old era's
~405–478. (A December 10 reading of 9.730 tok/s is on the
fleet's watch list as a possible dip; one reading is not
a re-baseline, and none is claimed here.)

## Why this is in the update

The Mint's judge lane is the fleet's second seat of
record; its cost per verdict (~90 s median) and its
thermal ceiling are the two numbers any routing decision
about it stands on. Both are now measured on the current
cap and the current baseline, replacing October's
under-load estimates.
