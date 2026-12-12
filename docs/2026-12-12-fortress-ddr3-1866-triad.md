# DDR3-1866 on the Z820, verified: configured 1866 on every stick, Triad ≈42.9 GB/s per socket

- **Date:** 2026-12-12 (measured)
- **Platform:** Fortress — HP Z820, 2× Xeon E5-2687W v2;
  the memory change is the subject: 16× 8 GB DDR3-1333
  ECC RDIMM out, **8× 16 GB DDR3-1866 ECC RDIMM** (Micron
  MT36JSF2G72PZ-1G9) in.
- **Source record:** Q178 verification report,
  2026-12-12 (`q178-ram-1866-verify-2026-12-12.md`),
  against the anchor registered by the post-swap
  re-baseline (`q164-post-swap-rebaseline-2026-12-12.md`).
  Filed in `docs/` as a completed test record (no
  F-number).

## Question

The pre-registered falsifier for the memory upgrade:
does this board/CPU/RDIMM combination actually deliver
1866-class bandwidth — every stick configured at 1866,
one per channel — or does it silently cap at 1333-class
behaviour? The pricing rule was registered before the
install: any 1866 delta is read like-for-like (same
store type, same thread count) against the same-day
1333 anchor measured on the new CPUs: NT ≈34.5 GB/s per
socket at the physical-core thread count, ≈35.2 at
10 threads, temporal ≈25.8.

## Method

Physical verification first (SMBIOS memory map read
first-hand): population, part numbers, configured speed
per stick, total capacity, NUMA split. Then the anchor
lane's Triad protocol mirrored exactly — same STREAM
binaries (200M elements, best-of-10), same per-socket
pinning, same cells: non-temporal stores at 8 threads
×5 runs and 10 threads ×3, temporal stores at 8 threads
×3, per socket; every run solution-validated.

## Measured result

**Population and speed: clean.** Exactly 8 populated
slots in the identical pattern on both CPUs (one per
channel, the board's 1DPC population), every stick
16 GB of the ordered Micron part (the SMBIOS string
carries the die suffix; same module, -1G9 speed grade),
**Configured Memory Speed 1866 MT/s on all 8 sticks** —
no POST downclock — and zero of the old 1333 parts
remaining. Total ≈128 GB. One DIMM had to be reseated
during the install; the map shows it fully home (no
missing stick or channel). The NUMA nodes read
asymmetric (64,064 vs 60,409 MB) despite identical
populations — the shortfall is firmware/MMIO
reservation on node 1, not population; the SMBIOS map
is the authoritative check.

**Triad, best of cell, per socket (GB/s):**

| Cell | 1333 anchor (S0/S1) | 1866 measured (S0/S1) | Delta |
|---|---|---|---|
| NT stores, 8t | 34.25 / 34.57 | **42.87 / 43.02** | +25.2% / +24.5% |
| NT stores, 10t | 35.29 / 35.17 | **45.96 / 45.58** | +30.2% / +29.6% |
| Temporal, 8t | 25.63 / 25.98 | **31.16 / 31.23** | +21.6% / +20.2% |

All 22 runs solution-validated; socket delta on the
headline cell 0.35% — symmetric.

## Verdict

**PASS.** The claim the falsifier tests is confirmed on
every cell of both sockets: real configured 1866 plus a
material bandwidth gain everywhere it was priced. The
fleet's memory fingerprint is now 8× 16 GB DDR3-1866
(see the platform page). Stated plainly so the number
is not over-quoted downstream: the gain is **not** the
full ×1.3997 clock ratio — the headline cell captures
~89% of it, and the achieved fraction of theoretical
peak fell (~81% at 1333 → ~72% at 1866), because the
latency-bound component of Triad does not scale with
clock. The citable figures are **≈42.9 GB/s per socket
NT and ≈31.2 temporal** — not the ~48 the raw clock
ratio would suggest.
