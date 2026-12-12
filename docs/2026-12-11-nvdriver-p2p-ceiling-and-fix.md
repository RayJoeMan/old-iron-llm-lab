# Peer-to-peer on nvdriver: an establishment ceiling at the BAR1 window's edge — mechanism proven, fix built and validated at 256 MiB

- **Date:** 2026-12-11 (validation arc 2026-12-10 → 2026-12-11)
- **Platform:** Fortress guest lane — two-card VFIO guest
  on the Fortress host (2× Xeon E5-2660 v2, 128 GB
  DDR3-1333, host driver 595.112.07); two Quadro RTX 4000
  (TU104, sm_75, 8192 MiB). Arms: frozen nvdriver module
  (pin 28e7f95) vs stock 580.178.04, parity 37/37 on every
  boot of every lane. All host-path numbers PRE-SWAP.
- **Source records:** Q145 validation report
  (`q145-p2p-validation-2026-12-10.md`), Q154 root-cause
  report (`q154-p2p-ceiling-root-cause-2026-12-11.md`),
  Q156 fix-candidate report
  (`q156-p2p-fix-candidate-2026-12-11.md`), all 2026-12.
  Filed in `docs/` as a completed test record (no
  F-number). The upstream filing is tracked separately in
  `contributions/`.

## Question

`cuDeviceCanAccessPeer` advertises 1/1 under nvdriver.
Is peer access between two Turing cards actually
workload-true — and where it is not, is the limit
hardware, or the driver?

## Measured result, in the order the program learned it

**1. Validation (Q145): correct where establishable,
not establishable at 256 MiB.** Direct dereference is
word-exact at every size from 4 KiB through 64 MiB in
both directions; a 12,000-op verified soak is clean;
65,696 peer ops run clean through a 300 s concurrent-GEMM
stress with parity maintained. But at 256 MiB a
peer-accessible allocation cannot be established in
either order (enable-first: the allocation returns 401;
alloc-first: the enable returns 401 and the dereference
faults 700). Stock passes the identical legs in the same
guest. Verdict at the time: **NOT VALIDATED** — an
advertisement that reads 1 while a 256 MiB peer
allocation cannot be created is not truthful over the
scope a workload would assume, and the lane filed the
failed bar by name rather than advertising the partial
range. The copy path, for the record, is strong where it
runs: cuMemcpyPeer peaks **6.55 GB/s (0→1) / 5.18 GB/s
(1→0)** at 16 MiB vs ~4 GB/s host-staged — and stock posts
identical numbers (6.54/5.18), so the cap is the box's
PCIe topology, not the driver. One real nvdriver-specific
soft spot: the peer-kernel path 1→0 at 16 MiB runs
3.81 GB/s vs stock's 5.08.

**2. Root cause (Q154): positional, not budgetary.**
Desk proof at the pin plus guest legs run against
pre-registered predictions. Under nvdriver a peer mapping
can only be built through the *owning* GPU's static
boot-time 1:1 BAR1 identity window — VRAM [0, 256 MiB) on
TU104 — so any allocation segment whose **physical end**
passes 256 MiB fails establishment. Nothing is budgeted,
counted, or evicted; the test is purely positional. The
decisive leg: identical live bytes (16 MiB), opposite
outcomes, decided only by physical position — and stock
passes the past-window placement, so the position is not
a hardware constraint. Fresh-context user-byte intercept:
**136 MiB** in both directions (256 MiB minus ~120 MiB of
heap base + context overhead), shifting byte-for-byte
with unrelated preload on the owner card, exactly as the
model predicts. Stock's mechanism is different in kind:
a fixed-cost channel (peer IDs + a 512 KiB write-mailbox
reserved once at BAR1 init), per-allocation mappings in
the *accessing* GPU's own vaspace.

**3. The fix (Q156): mirror stock's mechanism.**
Desk verdict first: the non-window mapping branch was
already complete — the entire gap was upstream, that
nobody programs the hardware mailbox or allocates a
peer_id on the GSP route (the stock-style fallback was
dead on TU104). The candidate (4 files, +717/−7, SIM
2,095/0 vs the pin's 2,092/0 baseline) issues the four
P2P control codes already present in GSP-RM's method
table at stock-exact sizes. Validated in-guest against
the guest kernel: **establishment at 256 MiB passes in
both orders and both directions** (the frozen module
returns 401 at exactly these legs); the deref ladder is
0/0 mismatches at all 12 size/direction cells through
256 MiB; the 12,000-op soak and a 300 s stress (59,853
peer ops, 0/0, under concurrent GEMM) are clean; parity
37/37 on every boot including post-stress; the stock
control matched on every shared leg; both root-cause
witnesses flipped as specified (the 136 MiB intercept is
gone — the ladder runs to 384 MiB; the past-window tail
now enables).

**Qualifications, stated in the filing itself:**
GSP-RM's acceptance of the four controls is established
functionally, not by trace (the candidate's trace path is
gated by a flag the frozen load contract doesn't enable,
so the trace evidence was never emitted — a measured
evidence gap, not smoothed over); the WAR-flag flip was
never exercised because its precondition (establishment
failure) never occurred — the validated shape carries it
false. The fix was validated as a pin-based build and
later carried onto upstream master with a diff audit
(per-file change lines identical); runtime validation on
master itself has not been run, and the filing says so.

## Verdict

**Ceiling: a driver design property, not hardware.**
**Fix: PATCH CANDIDATE — validated at runtime on the
full battery.** The honest-off posture that shipped while
the ceiling stood (advertise no peer caps) was replaced
by an implementation filed upstream as a pull request
against nvdriver/nvdriver (see `contributions/`); the
fleet's own no-peer-workloads rule stands until that
filing merges or the owner rules otherwise.
