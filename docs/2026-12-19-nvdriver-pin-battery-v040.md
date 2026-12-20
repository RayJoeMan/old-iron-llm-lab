# A new nvdriver pin passes the guest battery and is adopted; the v0.4.0 delta carries its verdicts over in whole

- **Date:** 2026-12-19 (battery measured 2026-12-16; pin
  adopted 2026-12-17; delta audit 2026-12-19)
- **Platform:** Fortress guest lane — VFIO guest on the
  Fortress host; bench card one Quadro RTX 4000 (TU104,
  sm_75). Pin under test: `repin-2026-12-16` tip
  `cb560c8c` = upstream base `03826fc6` + the single
  carried PR #1367 patch commit. Guest configuration:
  `gsp_abi=580` + `driver_version=580.178.04` against
  stock 580.178.04 userspace; `uvm_sysfs_compat=1`
  required.
- **Source records:** VFIO window report, 2026-12-16
  (`vfio-window-2026-12-16-night.md`); v0.4.0 delta audit,
  2026-12-19 (`nvdriver-v040-delta-audit-2026-12-19.md`).
  Filed in `docs/` as a completed test record (no
  F-number).

## The Dec 16 battery — every functional leg passes

Three guest boots on `cb560c8c`, against the previous
pin's same-week baseline:

| Leg | Result |
|---|---|
| Build / freeze | PASS (module hash and vermagic verified in-guest) |
| Parity | **37/37, passed — twice, including post-stress** |
| P2P matrix | identical to baseline (0→1 = 1, 1→0 = 1, self = 0) |
| Establishment @256 MiB | 4/4 OK |
| Deref ladder (6 sizes × 2 directions) | 12/12 OK, mismatch 0 |
| Derefalloc 256 MiB × 2 | 2/2 OK |
| Soak | **12,000 ops, 0/0** |
| Stress | **300 s — 65,549 peer ops, 256,091 GEMMs, 0/0** |
| dmesg Xid / NVRM (nv boots) | 0 |

## The two deficits — the accepted counterweight

- **FP16 stream: −3.76%** vs same-night stock (46.139 vs
  47.941 TFLOPS) — the standing deficit, unchanged from
  the previous pin's −3.56%. Per the FT-1 record filed
  alongside the earlier records in `docs/`, this deficit
  is clock-residency-carried and PROTOCOL-SCOPED: at
  locked clocks the drivers are indistinguishable.
- **FP32 sustained: −0.84%** vs same-night stock (6.9550
  vs 7.0136 TFLOPS), where the previous pin held parity
  (+0.19%). The shape is a clock-residency step-down:
  the nv arm's first ~4 windows sit at stock level, then
  it steps down to a ~6.90–6.96 plateau for the remaining
  ~16 windows while stock stays flat; short-burst FP32
  remains at parity.

The pin was **adopted by the owner on 2026-12-17** with
those two numbers as the accepted counterweight.

A rider in the same window (B-11, whether the short-burst
gap and the sustained residency are one mechanism) was
INCONCLUSIVE for the second consecutive window: the gap
reproduces (−3.80% / −3.51%) but neither pre-registered
branch fires, and its record names the blocker — the
sampler cannot be windowed to the timed reps with the
frozen probe.

## The v0.4.0 delta audit (2026-12-19) — carry-over in whole

The delta past the adopted pin is **16 commits, not the
release's 146** (130 of the 146 are already inside the
pin's base). Of the 16, exactly one changes behaviour on
a TU104-executed path (additive UVM tools ioctls, #1630),
one changes a version-negotiation string visible only to
a 620/auto-mode consumer (#701), and one touches a
TU104-path file with a change that is an identity function
on TU104 (#1776). Nothing touches the modeset/DRM files,
a TU104 compute or clock path, or the alloc/free/scrub/
peer paths. Verdict, leg by leg: **the Dec 16 battery
evidence — parity, P2P, soak/stress, the FP32/FP16
numbers, and the UVM-compat requirement
(`uvm_sysfs_compat=1` still required) — carries over a
v0.4.0 re-pin in whole.** No new testing is required by
anything in v0.4.0; whether to re-pin to the tag is the
owner's sprint-boundary decision, and this record makes
no recommendation either way beyond the audit's own:
the delta is neutral.

PR #1367 at the tag: the carried patch merge-trees onto
v0.4.0 with **zero conflicts** (resulting tree
`c0da3fe9`). The upstream PR branch's own staleness
against current master is a separate, standing finding
(see `contributions/`).
