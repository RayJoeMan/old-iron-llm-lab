# Blocking-sync completion under nvdriver waits on a 100 ms fallback tick: the GR non-stall interrupt is never raised on TU104 — structural, not tunable

- **Date:** 2026-12-10 (measured 2026-12-11)
- **Platform:** Fortress guest lane — VFIO guest on the
  Fortress host (2× Xeon E5-2660 v2, 128 GB DDR3-1333, host
  driver 595.112.07); bench card one Quadro RTX 4000
  (TU104, sm_75, 8192 MiB). Arms: frozen nvdriver module
  (pin 28e7f95) vs stock 580.178.04, clocks pinned at
  1545 MHz, parity 37/37 on all 5 boots.
- **Source record:** Q130 report, 2026-12-10
  (`q130-completion-latency-2026-12-10.md`). Filed in
  `docs/` as a completed test record (no F-number).

## Question

An earlier probe showed a blocking `cudaStreamSynchronize`
after a ~23 ms FP16 GEMM returning at ~100 ms under
nvdriver vs ~22 ms under stock. Is that a tunable setting,
a measurement artifact — or structural in how the
open-source driver delivers completion notifications?

## Method

A sync battery timing every synchronize individually:
the original GEMM shape (kernel ≈23 ms) and a 1024³ shape
(kernel ≈0.06 ms, so the wait dominates), batch ladder
1 / 4 / 20 under BlockingSync plus batch 1 under Spin,
across ABBA boot pairs plus a control boot with the one
in-tree tunable on the path (module parameter
`ga10x_events`) switched off. "Excess" = raw sync wait −
batch × the same run's event-timed kernel median: the
completion-notification latency with the work removed.
The mechanism was traced in the driver source and in the
driver's own counters, harvested at module teardown.

## Measured result

**Big shape, batch 1, BlockingSync excess:** nvdriver
**+77.7 ms** (medians +77.74 / +77.26 across boots; the
events-off control +77.90 — bit-for-bit the same
distribution) vs stock **+0.3 to +0.4 ms**. Raw waits:
nvdriver 100.5 ms against 22.4 ms of work. The wait is
quantized to a 100 ms grid: it ends at the first 100 ms
fallback tick after the work completes (23 ms of work →
100.5 ms wait; 91 ms → 100.5; 461 ms → 500.5). A wait of
length t pays 100·⌈t/100⌉ − t ms of pure notification
latency. Batch 4 excess: nvdriver +9.2/+7.4 vs stock
+1.1/+1.2. Batch 20: nvdriver +39.5/+32.4 vs stock +3.7.

**Small shape:** nvdriver batch 1 is **bimodal** — median
excess +0.09 ms (work finishes inside libcuda's initial
userspace poll: the fast tier) with p95 at +100.4 ms (the
fallback tier). Stock is on the fast tier everywhere.
**Spin scheduling erases the gap entirely** (excess ≈0.00
both arms) at the price of a busy core per waiting
context.

**The mechanism, settled by the driver's own counters:**
the host-side path is armed end to end (setup finds the
GR0 non-stall vector present; registration reaches the
arm step; the MSI handler and posting machinery are proven
live by a GSP stall post in the same boots) — but the
stop counters read **GR0 seen = 0** across thousands of
GR completions, while stock's GPU interrupt line advances
≈once per sync. The GR non-stall interrupt source itself
is never raised under nvdriver on TU104, so every
BlockingSync wait that outlives the userspace poll runs
to libcuda's 100 ms fallback tick. The only tunable on
the path already sits at its on default.

**Where the cost lands — and where it doesn't.** The
fleet's serving shape is untaxed: a streamed single-request
serving leg at the pin shows TTFT and inter-token latency
at parity (TTFT medians 97–98 ms nvdriver vs 103 ms
stock; inter-token 18.1 vs 18.3 ms). The cost lands on
sync-per-op CUDA clients that block on every small
operation under BlockingSync: up to +100 ms per wait,
quantized as above.

**A correction this lane makes to the earlier record:**
the predecessor probe's batch-20 "at parity" sentence
does not survive pinned re-measurement — nvdriver's
batch-20 elevation reproduces exactly (25.08 ms both
days) but stock's matching figure does not (22.8 under
the pin): nvdriver carries a real ~+1.6–2.0 ms per-GEMM
excess at batch 20. The earlier parity read was an
artifact of the stock arm's own elevation that day under
unlocked clocks. The batch-1 headline is untouched.

## Verdict

**STRUCTURAL.** Not a setting (the one tunable is already
on, and switching it off changes nothing), not noise (the
distributions do not overlap). A patch candidate is named
— make the GR non-stall interrupt actually fire on TU104;
the missing piece is engine-side enablement in the setup
sequence — and is reported, not built, by this lane. Until
then the workaround is application-side: spin scheduling.

## Later record (2026-12-11) — the named candidate was built, and it is not patchable at the named site

The patch candidate this record names was built and validated
(Q149, full 5-boot window, 2026-12-11): mirror the non-stall
event alloc into GSP-RM and forward SET_NOTIFICATION, in
stock's order. It changed nothing measurable — big-shape
batch-1 excess +77.642 / +77.376 ms (candidate) vs +77.272 /
+77.310 (frozen) and +0.393 (stock); GR0 seen = 0 on every
boot; parity 37/37 throughout; serving unmoved. Verdict:
**NOT PATCHABLE AT THE NAMED SITE.** What the lane could not
do is observe GSP-RM's side of the registration — the
witnesses its desk record named do not exist in this
driver's dmesg vocabulary — so its three readings
(firmware accepts-and-does-not-forward / the legs arrived in
a form GSP-RM does not act on / the closed-binary citations
describe the firmware's actual behaviour) all turn on that
missing witness. The candidate tree stands unfiled.
