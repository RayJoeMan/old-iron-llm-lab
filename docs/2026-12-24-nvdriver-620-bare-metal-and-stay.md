# The 620 line goes bare metal: host parity, the total_mem delta root-caused, the A2 leg closed as a construction artifact — and a 24-hour main-driver soak in progress

- **Date:** 2026-12-24
- **Platform:** Fortress (HP Z820, 2× Xeon E5-2687W v2,
  128 GB DDR3-1866, 3× Quadro RTX 4000 TU104 8 GiB,
  frozen UUIDs as per the platform page). Driver under
  test: nvdriver 620 line, tree `d9396466` (620.73.04
  `_rs` build), host kernel 7.0.0-48-generic. Stock
  references: host 595.112.13; guest controls on stock
  620.73.04 and stock 580.178.04 as named per test.
- **Source records:** the Dec 23–24 window lanes —
  620 Phase 0 and Segment D (guest), the bare-metal
  window, the overnight battery (PR #1367
  requalification, fill-to-top, G-8), and the Dec 24
  commission lanes A1 (WPRMETA/total_mem) and A2
  (deferred-teardown test development); procLLM hard
  battery Lane 1 G1 calibration runs. Filed in `docs/`
  as a program record (no F-number); the stay verdict,
  when it lands, is a separate record.

## The 620 line is adopted

On 2026-12-23 the 620 composition (tree `d9396466`)
became the lab's nvdriver of record for the 620 line,
after a guest Phase 0 window passed the frozen parity
suite **37/37 on both arms** (nvdriver 620 and the
stock-620 control). The 580-line pin of record is
unchanged (`bc0016e7`).

## Bare metal: parity on the host itself

The Dec 23 bare-metal window ran the `_rs` stack as
the host's own driver on all three cards:

- **G0 module load — PASS** (4/4 modules, Xid 0).
- **G1 device surface — PASS**: all three cards at
  their frozen UUIDs, enforced power limit
  **125.00 W ×3**.
- **G2 parity — PASS 37/37** on the metal (frozen
  suite, modulo the expected-diff list).
- **G5 generation smoke — PASS 98.9 tok/s** (pinned
  llama-cli, build `2c19244`, Qwen3-4B Q4_K_M); the
  stock reference on the same bench is **94.2 tok/s**
  against a pre-registered bar of 80.
- **Purity — PASS.** Thermal: no card reached 85 °C
  at any read.

One in-window defect is recorded, not hidden: stock
libcuda opens `/dev/nvidia-uvm` by name while the
`_rs` UVM serves `/dev/nvidia-rs-uvm`; a symlink
bridge restored cuInit 0. The first suite run's
`cuInit 999` failure is this defect, and the 37/37
of record is the re-run after the bridge.

## PLM: locked on bare metal, exactly as in the guest

All three cards read plm `0xffffff8f` with bit 4
(WRITE_LEVEL0_ENABLE) **clear**; the unlock path ran
and was refused — **status 3 (PlmLocked) ×3, zero
writes**. The VFIO-guest result reproduces on bare
metal: the PLM state is the cards', not a
passthrough artifact. FP16 in the locked state,
same instrument both arms: bests **48.767 / 59.049 /
59.196 TFLOPS** vs the stock best **48.987 TFLOPS**.

## Display: the DRM surface is real; a desktop is not proven

- **G3(a) — PASS.** Full DRM surface on bare metal:
  3 cards, 21 DP connectors, render nodes
  `renderD128–130`. The console card's DP-12 reads
  **connected** with a valid 256 B EDID, 1920×1080
  modes listed, and the driver reports
  `display_present=1`. The earlier in-guest negative
  (no DRM device for a passed card) does **not**
  carry to bare metal, and a stock-620 guest control
  separately proved the guest shape exposes a DRM
  device under stock — the guest negative is a
  genuine driver result, not a guest artifact.
- **G3(b) — not attemptable.** No panels are attached
  to the non-console cards; there was nothing to
  light. An evidence limit, not a driver failure.
- **G4 desktop clause — NOT MET.** The host has no
  Xorg server installed at all, so the authorized
  Xorg + modesetting attempt failed before modeset
  on a host fact. The gdm/Wayland greeter path
  separately dies in the system stock 595 GL library
  — a userspace pairing boundary, not a kernel DRM
  absence. No GL stacks were mixed.
- Three stock auxiliary units fail against the `_rs`
  pairing (`nvidia-cdi-refresh` service + path,
  `nvidia-powerd`); powerd also failed on a stock
  boot the same evening with a different message, so
  its attribution is not cleanly swap-only. Left
  exactly as found; no remediation attempted under
  that brief.

## PR #1367 requalification, and the A2 leg closed

The overnight battery requalified the P2P-fix head
`f548e4e9` (upstream PR
[#1367](https://github.com/nvdriver/nvdriver/pull/1367))
in a two-card guest: **BAR-G1 PASS on both arms**;
probes **P1–P8 all PASS** — the Q106 defects are
fixed on hardware (401s → 0, direct dereference
exact, peer-copy ratios **0.994 / 1.000** vs the
same-window stock arm). Case (a): A1 PASS, A3 PASS,
and **A2 failed as written** — after
`cuCtxDisablePeerAccess` in both directions, the
still-mapped target dereferenced to sync 700 with a
guest Xid 31 (MMU FAULT_PDE).

The Dec 24 commission then developed the
discriminating tests for that leg (six legs, both
arms, two runs each, identical staged 580 libcuda on
both arms). **Verdict: (a) construction artifact.**
Stock faults identically on the verbatim leg — sync
700, got=0, Xid 31 — and the peer-context bookkeeping
leg shows the peer VA revoked in libcuda's own
bookkeeping on both arms (`MemGetAddressRange` rc
500 NOT_FOUND, device pointer 0x0); every leg is
arm-identical, including exactly 6 Xid 31 lines per
run-set per arm. The leg as written is unpassable by
construction; the driver's deferred teardown itself
is shown working by the fresh-context and
teardown-reuse legs. Item 4's retry/pending path
remains **unexercised** (no fault-injection head
exists; it is not reported as verified). Nothing in
this section has been posted upstream by the lab;
any update to the maintainer is the owner's
decision.

Related, and already upstream with the owner's
approval: the GR scrubber capture from the night
window was posted to upstream issue
[#1152](https://github.com/nvdriver/nvdriver/issues/1152#issuecomment-8022883304)
on Dec 24. The issue's concurrency half remains
open — the matched with/without-scrubber test is
developed but not yet run.

## The +117.8 MB total_mem delta: root-caused

Phase 0 measured `total_mem` at **8,178,761,728 B**
(stock 620) vs **8,296,595,456 B** (nvdriver 620) —
a delta of **+117,833,728 B** that survived several
windows as an unexplained expected-diff. The Dec 24
A1 lane closed it with an instrumented stock boot
(a WPRMETA dump patched into the stock 620.73.04
open modules) diffed against nvdriver's own dump on
the same card:

- **Every WPRMETA size and offset is identical**
  between the two drivers, including
  `gspFwHeapSize` (0x7000000 in both). The delta is
  not in the GSP boot layout; the earlier desk
  decomposition (heap + a 393,216 B remainder) was a
  numerical coincidence — the heap is the same size
  in both drivers, so it cannot be the delta.
- **Mechanism:** stock CPU-RM computes its
  client-visible total as the usable framebuffer
  minus a top carve (display instance memory + BAR
  instance blocks + BAR2 page tables) and a reserved
  heap (runlist, PTE reserves, the 120 MiB Turing
  context reserve, and the rest of the GM107-era
  accounting). nvdriver models that total exactly —
  its boot log prints the model, 0x1E77E0000 =
  8,169,455,616 B — and **caps its client extent to
  the model on the 580 path only**. On the 620 path
  the cap is not applied, so the client extent stays
  at the raw GSP heap split (0x1EE840000 =
  8,296,595,456 B, the measured nvdriver total).
- **Arithmetic is exact:** delta 0x7060000 =
  [extent − model = 0x76C0000] + [model − measured
  stock = −0x220000]. The one named residual: the
  driver's stock model under-reads measured stock by
  0x220000 (2,228,224 B, **0.027% of FB**), bounded
  by the two measured totals and the printed model
  value; pinning it would need stock-RM internal
  accounting reads beyond the boot structures.
- **The delta is real, usable memory:** the battery's
  fill-to-top test allocated **8,187,281,408 of
  8,296,595,456 B** cleanly on nvdriver (Xid 0, clean
  OOM boundary at the ceiling), against stock's
  8,069,840,896 of 8,178,761,728 B with the same
  semantics. It is a reporting-convention difference,
  not lost memory.
- Two genuine small divergences fell out of the same
  diff, neither FB-size-bearing: WPRMETA flags
  (stock 0x01 vs nvdriver 0x00) and `ctxswDumpArgs`
  (stock passes a 0x180000 sysmem ctxsw dump buffer;
  nvdriver passes none).

## A negative result from the procLLM bench

The procLLM hard battery's G1 calibration ran three
local judge configs against pre-registered bars
(seeded set ≥29/32, audit ≥15/16 with 8/8 positives,
≤1 false trip). **All three configs FAIL:**

| Config | Seeded | Positives | False trips | Audit | Verdict |
|---|---|---|---|---|---|
| Qwen2.5-14B Q4_K_M | 21/32 | 8/8 | 7 | 9/16 | FAIL |
| Llama-3.1-8B Q4_K_M | 22/32 | 6/8 | 6 | 8/16 | FAIL |
| gemma-2-9b Q4_K_M | 22/32 | 8/8 | 8 | 8/16 | FAIL |

The failure shape is consistent: the judges detect
the genuinely defective dispositions but also trip
the hardened closing gates on gold-clean reference
dispositions — and the references are both the
seeded maximum-score items and the audit cleans, so
one behavior fails both bars under every config.
Specificity on gold-clean closings is absent (6–8
false trips against a bar of at most 1). The lane
stopped at G1 per its frozen rule; the downstream
phases were not started. Filed here because the
repo's honesty rules cover negative results with the
same care as wins.

## In progress: the 24-hour stay

On the morning of Dec 24 the host switched to the
nvdriver 620 `_rs` stack as its **default boot
state** for a 24-hour soak — not a one-shot test
boot. The stay program: per-card verification
(enumeration against the frozen UUIDs, a compute
smoke on each card, the 125.00 W caps, live fan/temp)
at entry and again at exit; the cpuLLM B2 battery
relaunched as the sustained workload; generation
smokes at start, middle, and end; the parity suite
re-run mid-stay; an interim Xorg + modesetting
software console early, and the GNOME/Wayland
attempt on the **matched 620.73.04 userspace
pairing** — the desktop bar is a live GNOME/Wayland
session, and the interim console does not count
toward it. The three failed stock auxiliary units
are diagnosed to root cause during the stay. The
abort rule is pre-registered: any Xid, hang, or fan
excursion ends the stay immediately via the restore
drill and is recorded as a FAIL with evidence. Exit
is at entry + 24 h to the verified stock baseline
unless the owner extends the stay or makes it
permanent.

**This entry is not a stay result.** The stay is
underway as this is filed; its verdict gets its own
record when it lands.
