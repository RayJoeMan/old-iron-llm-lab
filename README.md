# Fleet Findings — measured results from a home-lab LLM fleet

> **Status: PUBLIC (since 2026-11-06).** Contents current as of
> 2026-11-28: the Mint adoption batches and the 2026-11-12 Mint
> rulings, the Fortress certified batteries R10–R17 plus the
> Tranche A session-variable battery (F-70 → F-100), one
> explicitly INTERIM page for the still-running R19 battery, and
> the fleet task-delivery program records (Fleet Bus A/B, v2,
> v3, and SwarmChat) under `docs/`, plus the Fortress cell rule and four-GPU operations records, the Mint 30B judge-lane adoption, and the 2026-11-22 vision-funnel and coder-tryout measurements, plus the 2026-11-25 OpenVINO battery and Mint test chain and the Fortress post-burn battery (T9 + Waves 2–3) with its two corrections to earlier findings (F-111 → F-37, F-113 → F-38).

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

## Contents (2026-11-28)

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
- **Platform pages due an update** — the Fortress page
  records the (2026-11-10) fingerprint and the 2026-11-08
  fingerprint the R10–R17 findings cite, but predates the
  native-Ubuntu host, the fourth GPU, and driver 580.178.04;
  the Mint page predates the 32 GB upgrade. The November
  entries state the fingerprint in force at their
  measurement; the platform-page refresh is a separate pass.
- **1 contribution draft**: a llama.cpp bug report (see
  `contributions/`), marked DRAFT — NOT SENT.

