# The current nvdriver pin passes the full chain: make check, the SIM suite, and the whole guest battery

- **Date:** 2026-12-12 (measured)
- **Platform:** Fortress — host (2× Xeon E5-2687W v2,
  128 GB DDR3-1333 at run time, host driver 595.112.07)
  and the two-card VFIO guest lane (Debian guest, stock
  arm 580.178.04). Pin under test: the fleet's re-pin
  branch at `830a98d4` = upstream master `c1121e07` + the
  PR #1367 commit + a rustfmt fix (byte-identical to the
  verified fix on the PR branch).
- **Source record:** Q173 attempt 2 report, 2026-12-12
  (`q173-full-test-chain-attempt2-2026-12-12.md`). Filed
  in `docs/` as a completed test record (no F-number).

## Question

Does the re-pinned nvdriver tree — upstream master plus
the fleet's P2P fix, at the exact commit the fleet now
runs — pass the whole validation chain end to end: the
project's own `make check`, the full simulator suite,
and the complete in-guest battery (parity, P2P, sustained
spot legs)? Attempt 1 of this chain stopped at the first
gate (the pin tree failed `cargo fmt --check`; the fix
existed only on the PR branch). The owner ruled the
remedy — apply the fmt fix to the pin and re-run the
full chain — and this record is that re-run.

## Method

Legs in order, each leg's result written before the next
started; a failure would have stopped the chain and
restored the host. Leg 1: full `make check` on the pin
tree (fmt, clippy with warnings denied, lib tests, and
the project's Python fixture gates). Leg 2: the full
workspace test run (the SIM suite, all targets). Leg 3:
one VFIO window, three guest boots — boot 1 built the
module in-guest from the pin archive (freeze check before
insmod: module hash and vermagic against the guest
kernel) and ran the full P2P battery with the
previously validated peer probe; boots 2–3 ran sustained
spot legs (FP32 and FP16) on one card with both arms
clock-pinned at 1545, read against the frozen Q129/Q150
references as spot checks only (one boot pair each, no
re-adjudication).

## Measured result

**Leg 1 — `make check`: PASS, every gate.** fmt clean,
clippy clean, lib tests **2,612 passed / 0 failed**, all
fixture and generation gates green. This is the first
full `make check` ever run on the pin tree; the fmt
defect that stopped attempt 1 is gone (the remedy commit
is the tree's tip).

**Leg 2 — SIM suite: 2,630 passed / 0 failed** (full
workspace run; the lib-only subset inside leg 1 is the
2,612 figure — the two numbers are different scopes of
the same tree, not a discrepancy).

**Leg 3 — guest battery: FULL PASS.** Parity **37/37**
on all three boots, including post-stress. P2P: cross-
device access both directions; 256 MiB establishment
both directions; the deref ladder (4 KiB → 256 MiB) clean
at every size with zero read/write mismatches; soak
**12,000 ops, 0 mismatches, 0 errors**; 300 s stress:
**66,869 peer ops, 0/0**, with 255,636 concurrent GEMM
launches; no Xid lines. Sustained spot deltas vs stock:
FP32 **+0.79%** (stock−nv)/stock — right at the frozen
parity reference's band (its 3-pair mean was −0.31%);
FP16 **+3.60%** on a single boot pair — the same sign and
order as the known residue (whose multi-boot estimate is
1.71%), recorded as measured and not re-adjudicated
here; the residue's own closing measurement is the FT-1
record filed alongside this one.

## Verdict

**FULL PASS.** The pin the fleet runs is validated at
every level the project and the fleet know how to apply:
the project's own gates, the simulator suite, and the
hardware battery on the exact cards. The chain closed
with the host verified back at its baseline (guest down,
boot configuration restored, cards at idle residency).
