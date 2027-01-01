# Fleet Findings — measured results from a home-lab LLM fleet

> **Status: PUBLIC (since 2026-11-06).** Contents current as of
> 2026-12-13: the Mint adoption batches and the 2026-11-12 Mint
> rulings, the Fortress certified batteries R10–R17 plus the
> Tranche A session-variable battery (F-70 → F-100), one
> explicitly INTERIM page for the still-running R19 battery, and
> the fleet task-delivery program records (Fleet Bus A/B, v2,
> v3, and SwarmChat) under `docs/`, plus the Fortress cell rule and four-GPU operations records, the Mint 30B judge-lane adoption, and the 2026-11-22 vision-funnel and coder-tryout measurements, plus the 2026-11-25 OpenVINO battery and Mint test chain and the Fortress post-burn battery (T9 + Waves 2–3) with its two corrections to earlier findings (F-111 → F-37, F-113 → F-38). Plus the December 2026 update
> in `docs/`: the open-source-driver (nvdriver) program records,
> the Qwen4 seat trials and the seat-shape switch, the
> paper-test series, and the post-swap / DDR3-1866 platform
> refresh, and the 2026-12-13 Strata tuning,
> clock-protocol, and NOWAIT-adoption record.

**License:** © AEIV LLC, all rights reserved. This is not open-source
software. Running the harness for evaluation and testing — and publishing
your results — is permitted; see [LICENSE](LICENSE). Commercial use
requires a separate written license from AEIV LLC.

## What this is

A curated collection of **measured findings** from a small, deliberately old-hardware
local-LLM fleet: prompt/brief contracts, sampling and routing choices, platform quirks,
and failure envelopes — each one produced by a controlled experiment with a pre-registered
bar, a frozen eval set, and a named checker.

The fleet's working premise: on salvaged hardware (a Maxwell laptop GPU, a dual-socket
AVX-only Xeon workstation), *useful output per token* is won by routing, brief design,
batching, and verification discipline — not by engine swaps. This repo is where the
evidence for that claim lives, in public, in a form other people running old hardware
can check.

## Who runs it

A home-lab fleet operated by one owner (GitHub: RayJoeMan) with an AI orchestrator
(Muse lane) that designs the experiments, runs the adoption reviews, and verifies
every number before it is filed. Local models do the generation work under test;
they never grade their own homework (see Methodology).

## Honesty rules

These rules are the point of the repo. Every finding here is held to them:

1. **Measured numbers only.** No estimated, extrapolated, or "should be" figures are
   presented as results. Where a number is an estimate, the entry says so.
2. **Hardware fingerprint on every finding.** A result without its platform
   (machine, GPU + compute capability, driver, serving stack + version, relevant
   service environment) is not a finding. See `platforms/`.
3. **Pre-registered bars.** Experiments state their pass bar before the run.
   A bar that fails is a fail; bars are not renegotiated after the draw.
4. **Negative results are published too.** Rejected challengers, wedges, crash
   boundaries, and "no difference" outcomes are findings, filed with the same care
   as the wins. Several entries here exist *because* a plausible idea measured badly.
5. **Replicates over single draws.** Single-draw wins are proposals, not results.
   Adoption requires replication — ideally fresh-seed, byte-checked where the lane
   is deterministic.
6. **Checker independence.** The checker is never the model that did the work.
   Where a measured exception exists, the entry names it, prices it, and names
   its backstop (see the summary merge-loop finding).
7. **Corrections stay visible.** When a later measurement overturns an earlier
   record, the correction is filed, not silently edited away.

## Scope — read this first

**This repo holds curated exports only.** The working ledgers (the full chronological
experiment log, the production queue, per-agent contract scaffolds) stay private.
What appears here is a finding that has already been **adopted or certified** in the
working program, rewritten as a standalone entry with its evidence.

**No business or operational content appears here.** No customer data, no commerce,
pricing strategy, outreach, credentials, network addresses, or production content.
Eval sets are described by what they measure and how large they are; raw eval text
is included only where it is fixed, non-sensitive instructional text — and anything
doubtful on that line is excluded and flagged (see `evals/README.md`).

## Layout

```
methodology/    how experiments are designed, checked, and adopted
platforms/      per-machine fingerprints + baselines (the context every number needs)
findings/       dated, self-contained adopted/certified results
contributions/  tracker for drafts sent (or ready to send) to upstream projects
evals/          descriptions of the frozen eval sets behind the findings
```

See `STRUCTURE.md` for the full tree and the conventions for adding an entry.

## Contents (2026-12-13)

- **109 finding entries** in `findings/` (see `findings/README.md`
  for the index):
  - **28 Mint findings**: the 16 adopted entries — the TUNING
    #97 batch (2026-11-04), adoptions #138/#139 (2026-11-05),
    the five adoption filings of 2026-11-06, and the 2026-11-09
    adoptions (#221 restate-then-label, #234 chunk-fuse, #236
    de-noising band) — plus the 2026-11-12 rulings: the E258
    phi4-mini drift certificate **CERTIFIED** (hook axis filed
    as a range), E263's checker certification **closed, bar
    not met**, and E259-F **subsumed by W8, closed unrun**
    (TUNING #277/278) — plus the 2026-11-17 adoption of the 30B judge lane (TUNING #296). E264 (bar met, PROPOSED) is recorded
    in the index's not-seeded section until its adoption
    review rules. The 2026-11-25 → 2026-11-27 rounds add eight:
    the OpenVINO battery (**NOT ADOPTED, 0-for-3**, TUNING
    #306–#308) and the Mint test chain — the judge head-to-head
    (agreement 9/24; the judges are not interchangeable), the
    soak + starvation pair (starvation not reproduced), the
    **grammar-constrained judge (adopted)**, the Nemotron
    challenger (NO SEAT on latency alone), speculative
    decoding on CPU (NO), fan AUTO (NO), and a filed
    **retraction** of the fleet's own GenAI warm-prefill
    numbers (a last-prompt cache hit, not prefill).
  - **79 Fortress findings**, all certified: batteries R10
    (F-35 → F-41), R11 (F-42 → F-48), R11.5 (F-49 → F-52), R15
    (F-53 → F-58), R16 (F-59 → F-64, plus the T6/T7 void arms
    filed as void), R17 (F-65 → F-69, the replication/audit
    battery), and **Tranche A (F-70 → F-100)** — the
    2026-11-12 session-variable battery on the Windows/Vulkan
    lane: what moves a draw (prefix state and co-residency
    do; reload, restart, seed, and num_ctx do not), the
    Qwythos omission pricing, the think-on collapses, and a
    732-cycle soak that found the trap draw constant at
    47/49. One arm is filed as void inside F-94: A25's
    phi4-mini check produced no data (HTTP 404 — the model
    is absent from that lane's store). The November round adds the cell rule (F-101–F-106), the four-GPU fan-control record, the CPU-YOLO AVX probe, the jersey-funnel ensemble study, and the in-house checker build. The post-burn battery round (F-107–F-113) adds the warm-serving expert-cache curve (F-39's headline is method-bound), the single-card ncmoe36 gate PASS, the VERIFY routing failure with its RTX placement result, Q5_K_M NOT ADOPTED, the think-budget verdict-fragility mechanism, and two corrections to this repo's own earlier findings: **F-111** bounds F-37 (row split is load-infeasible on the current build; tensor split beats layer 1.44–1.60× on the homogeneous pair) and **F-113** files the provenance of F-38's split figure (an old-build, mixed-pair measurement with no loadable counterpart on the current cards).
  - **2 INTERIM pages**: battery R19 (the 128 GB oversized-model
    proof) is still running; its completed arms are published as
    a single interim entry with no F-numbers, pending the
    battery audit. The post-burn battery's T9 page is interim by
    design: the epoch-1 pre-swap capture is banked (including
    the finding that the pinning collapse does not replicate on
    a quiet box), and its verdict renders post-swap against
    that capture.
- **Fleet task-delivery program records** in `docs/` — the
  pre-registered A/B program behind the fleet's two adopted
  task-delivery systems, scored on tokens per error-free job
  (all tokens counted):
  - **Fleet Bus A/B (2026-11-13)** — the original head-to-head
    against the file queue.
  - **Fleet Bus v2 (2026-11-14)** — COMPLETE, **NO WIN 7/8**
    (the wall-clock leg failed at 1.488x); published in full
    as a negative result.
  - **Fleet Bus v3 (2026-11-15)** — **ADOPTED**: cleared the
    pre-registered bar 8/8 twice against the file queue —
    942 vs 1,512 tokens per error-free job, shipped-wrong
    0 vs 8, wall 0.617x. The validator-feedback experiment
    is filed inside it as a closed negative result.
  - **SwarmChat (2026-11-15)** — **ADOPTED** on an all-fresh
    confirmation: 808.94 vs 812.12 tokens per error-free job
    against the Fleet Bus v3 reference, 34 correct each,
    0 shipped-wrong, 0 lost. Its V1 run failed on a harness
    fault (4 lost, scored not excused) and is published
    in full alongside the v2 parity fix.
- **December 2026 program records** in `docs/` — the
  open-source-driver program, the new-model seat trials, and
  the paper-test series, each filed as a completed test
  record (adoptions remain separate owner decisions):
  - **Qwen4-35B-A3B automation seat (2026-12-11)** —
    **ADOPTED** on-demand on an upstream llama.cpp build:
    28.75 tok/s on one 8 GiB Turing card, quality gates
    23/24, 19/20, 25/27; the fleet pin cannot load the
    model at all. Post-swap re-baseline (2026-12-12):
    30.06 tok/s on the 2687W pair.
  - **Strata + DFlash2 (2026-12-11)** — 46.38 tok/s
    (1.61×) on the same card with gates at least matching;
    first sm_75 runtime evidence for the path. Post-swap
    re-baseline 47.79 tok/s, and the **seat-shape switch
    to Strata + DFlash2 was made on 2026-12-12** (llama.cpp
    shape retained as rollback).
  - **Strata tuning + clock protocol (2026-12-13)** —
    the knob sweep's one survivor (draft-conf 0.45)
    plus node-1 NUMA pinning: 50.62 → **52.28 tok/s**
    at DDR3-1866 on the bench basis. The 3-card span's
    loss was a DVFS clock-residency artifact: locked
    at 1770 MHz the span runs **88.59 tok/s**, and the
    full protocol (n=60/arm) makes span clock locks
    **mandatory (+47.53%)** while single-card shapes
    gain nothing from locking. `STRATA_ADAPT_NOWAIT=1`
    removed the adaptive tier's blocking wait
    (apply_pending 13.69% → 0.052% of round wall) for
    **+7.59%** (55.55 vs 51.63 tok/s median) and was
    **adopted into the seat shape on 2026-12-13**. A
    staging-hook build that measured +3.06% at 5 reps
    **reversed at 15 reps (−4.03%) and was NOT
    ADOPTED** — filed as the program's small-sample
    cautionary record.
  - **nvdriver vs stock 580.178.04** — sustained FP32
    **PARITY** (−0.31% mean gap); completion latency
    **STRUCTURAL** (the GR non-stall interrupt is never
    raised on TU104; blocking waits quantize to a 100 ms
    fallback tick); P2P establishment ceiling
    mechanism-proven (the BAR1 window's edge) with a fix
    validated at 256 MiB and filed upstream; the current
    pin (upstream master + the P2P fix) passes the **full
    chain** — `make check`, SIM 2,630/0, guest parity
    37/37, full P2P battery clean. The FP16 deficit's
    fine-tune phase **closed**: at locked clocks the gap
    is zero (CI95 [−0.105, +0.135]%), and the fan-stopped
    gap decomposes entirely into SM-clock residency — a
    power-policy difference (~118 W stock vs ~112.5 W),
    not an execution deficit. The GSP-fallback suspicion
    is excluded (identical GSP-RM firmware on both arms);
    the fn 72 payload question closed unanswered
    (capture structurally unreachable). A new pin
    (`repin-2026-12-16`, `cb560c8c`) passed the full guest
    battery on 2026-12-16 (parity 37/37 ×2, 12,000-op soak
    and 300 s stress clean) and was adopted on 2026-12-17,
    with FP16 −3.76% and FP32 sustained −0.84% (a
    clock-residency step-down after ~60 s) as the accepted
    counterweight; the 2026-12-19 v0.4.0 delta audit found
    those verdicts carry over a v0.4.0 re-pin in whole.
    The 2026-12-19 desk phase closed the source side of
    the residency question: no site in the fn 72 init
    exchange is indicted (the enforced budget is
    firmware-derived from the shared VBIOS in both arms),
    so the patch leg does not exist and the question
    rests on a wire capture; the B-11 epoch-marker
    instrument is built and desk-qualified; upstream
    #1893/#1902 change nothing on this pin; and the
    display audit found every display path a first-ever
    execution, with a virtual-display counterfeit risk
    the sink day must design around (see the 2026-12-19
    desk-phase record in docs/). On 2026-12-23 the
    620 line (tree `d9396466`) was adopted as the
    nvdriver of record and ran bare metal as the
    host's own driver: parity 37/37 on the metal,
    generation 98.9 tok/s against the 94.2 stock
    reference, PLM locked on the metal exactly as in
    the guest (unlock refused, zero writes), and the
    full DRM surface present with a desktop session
    still unproven. The +117,833,728 B total_mem
    delta was root-caused on 2026-12-24 to a
    reporting convention (stock subtracts its
    reserved heap from the client-visible total;
    nvdriver applies that cap on its 580 path only),
    with the delta proven genuinely allocatable by a
    fill-to-top test; the PR #1367 requalification's
    one failed leg was closed the same day as a
    construction artifact (stock faults identically).
    A 24-hour bare-metal soak as the machine's main
    driver is in progress (see the 2026-12-24 record
    in docs/). The VFIO guest's
    standing attach is now the root-port shape, and a
    completed FLR clears the clock latch.
  - **`--moe-cache-mib` VERIFIED-LIVE (2026-12-08)** —
    exact to the MiB, and it beats the fork built to
    replace it (32.12 vs 27.80 tok/s at matched VRAM).
  - **Engine-compat audit (2026-12-10)** — 20 engines at
    source level: 11 run unpatched on the floor, exactly
    4 genuine floors; and the companion non-AVX2 study
    (2026-12-09): two of three "AVX2-required" engines
    have no AVX2 in code.
  - **RTX 4000 firmware (2026-12-10)** — the 125 W
    ceiling is firmware-stored and identical on both
    drivers (board power limit exonerated); the three
    cards are not firmware-identical.
  - **Paper tests PT-001 → PT-008 (2026-12-07 → 09)** —
    span-of-control UNCONFIRMED across three attempts;
    process-vs-answer grading gap +12.0 points with a 45%
    false-pass anatomy; routing scorings agree, no flip;
    first-to-repeat ties majority-64 at 53% of rollouts
    (bar not met); annotation faithfulness priced
    (0.0 vs 25.9 errors/100 units).
  - **DDR3-1866 verification (2026-12-12)** — the 1866
    set configured at 1866 on every stick; Triad
    ≈42.9 GB/s per socket NT (+25% over the same-day
    1333 anchor), ≈31.2 temporal. The citable figures
    are 42.9 / 31.2 — not the ~48 the raw clock ratio
    suggests.
- **Platform pages refreshed in this update** — the
  Fortress page now states the settled 2026-12-12
  fingerprint (2× E5-2687W v2, 128 GB DDR3-1866, native-
  Ubuntu host, 3× RTX 4000, host driver 595.112.07, guest
  lane on stock 580.178.04 vs the current nvdriver pin);
  the Mint page gains the November judge-lane addendum.
  Earlier entries still state the fingerprint in force at
  their measurement.
- **Contributions** (see `contributions/`): the llama.cpp
  bug report remains DRAFT — NOT SENT; the nvdriver
  upstream work is now tracked alongside it — PR #1135
  MERGED (2026-12-09), PR #1264 CLOSED upstream as
  superseded by PR #1579, PR #1367 OPEN (the P2P fix;
  CI green 2026-12-12; the upstream branch has since gone
  stale against master — see `contributions/`), PR #1259
  CLOSED as superseded by #1367.

