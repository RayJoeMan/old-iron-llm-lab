# Platform — Fortress — SETTLED (post-swap fingerprint, 2026-12-12)

> **This page supersedes the December fingerprint recorded
> in this update's platform addendum** (native-Ubuntu host,
> 3× RTX 4000, driver 595.112.07, pre-swap CPUs) **and the
> 2026-11-10 / 2026-11-08 fingerprints the earlier findings
> cite.** On 2026-12-12 the CPU pair was swapped
> (E5-2660 v2 → E5-2687W v2, thermal/load gate passed) and the
> memory was replaced (16× 8 GB DDR3-1333 → 8× 16 GB
> DDR3-1866, verified configured at 1866 on every stick).
> December numbers in `docs/` state the fingerprint in force at
> their measurement: the guest-lane and seat measurements of
> 2026-12-10/11 ran on the pre-swap box (2660 v2, DDR3-1333);
> the post-swap re-baselines and everything after the install
> ran on the fingerprint below.
>
> Per this repo's versioning rule, any change to CPU, driver,
> serving-stack version, or service environment is a fingerprint
> change and is recorded here with its date. The superseded
> pages are preserved in git history.

## Fingerprint (settled, 2026-12-12)

- **Machine:** HP Z820 workstation ("Fortress"), native
  Ubuntu host (the Windows/WSL host of the November pages is
  retired).
- **CPUs:** 2× Xeon E5-2687W v2 — 16 cores / 32 threads
  total, Ivy Bridge-EP (AVX + F16C, **no AVX2/FMA3**),
  dual-socket NUMA.
- **RAM:** 128 GB DDR3-1866 ECC RDIMM — 8× 16 GB Micron
  MT36JSF2G72PZ-1G9, one per channel (1DPC), **configured
  1866 MT/s on every stick** (verified first-hand at
  install). Memory bandwidth (STREAM Triad, per socket):
  **≈42.9 GB/s non-temporal / ≈31.2 temporal** — against
  the same-day 1333 anchor of 34.5 / 25.8 on these CPUs
  (+25% / +21%). See the 1866 Triad record in `docs/`.
- **GPUs:** 3× Quadro RTX 4000 (TU104, sm_75, 8192 MiB
  each); one PCIe slot empty. The Maxwell card from the
  November pages is no longer enumerated: the current host
  driver dropped Maxwell/Pascal/Volta support.
- **Host driver:** 595.112.07. Fleet llama.cpp pin:
  2c19244 (`ivybridge` build); upstream build 0c8a9726 also
  in service (the pin cannot load the Qwen4 model — see the
  seat record). The Qwen4 automation seat's shape of record
  is Strata v0.2.29 + DFlash2 (switched 2026-12-12; the
  llama.cpp shape is the rollback).
  `STRATA_ADAPT_NOWAIT=1` joined the shape on
  2026-12-13 (N-28: +7.59% at the median with the
  blocking wait verifiably removed; adopted by the
  owner the same day — see the 2026-12-13 record in
  `docs/`).
- **Guest lane:** a VFIO guest (Debian) carries the
  open-source-driver program: stock 580.178.04 vs the
  nvdriver pin `cb560c8c` (branch `repin-2026-12-16`,
  adopted by the owner 2026-12-17; upstream base + the
  fleet's carried P2P fix; guest battery 2026-12-16 —
  parity 37/37 ×2, soak/stress clean; see the 2026-12-19
  pin record in `docs/`). The previous pin, `830a98d4`,
  was full-chain validated 2026-12-12 (`make check`,
  SIM 2,630/0, guest parity 37/37). The standing attach is
  the **root-port shape** (adopted 2026-12-12): the passed
  card sits behind an emulated PCIe root port at guest
  address 0000:01:00.0 with FLReset+ in the witness chain,
  and a completed FLR clears the clock latch (the
  first-load rule is retired). Guest entry/exit follows
  the fleet's VFIO runbook (grub + reboot; runtime unbind
  is the restore path only).
- **Cards are not firmware-identical:** VBIOS
  90.04.87.00.01 (NVIDIA subsystem) on one card;
  90.04.99.00.02 (Dell subsystem) on the other two. See
  the firmware record in `docs/`.

## December transition (for readers pricing the December records)

- **2026-12-10/11 measurements** (the nvdriver sustained
  batteries, the seat trials, the firmware and audit
  records): pre-swap fingerprint — 2× E5-2660 v2, 128 GB
  DDR3-1333, guest lane on the legacy attach and the
  pre-repin nvdriver pin.
- **2026-12-12, pre-install:** post-swap re-baselines on
  the 2687W pair at DDR3-1333 (Triad anchor NT ≈34.5 GB/s
  per socket; seat shapes re-measured — llama.cpp 30.06
  tok/s, Strata + DFlash2 47.79 tok/s).
- **2026-12-12, post-install:** the fingerprint above.
  Seat numbers at 1866 had not been re-baselined when this
  page was settled.
- **2026-12-13:** the seat was re-baselined at 1866
  (bench basis: adopted config 50.62 tok/s, tuned shape
  52.28, NOWAIT median 55.55) and the clock-lock
  protocol was measured — span serves lock 1770 MHz
  (mandatory), single-card shapes do not lock. See the
  2026-12-13 record in `docs/`.
