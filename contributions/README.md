# Upstream contributions — tracker

The fleet's give-back rule (owner directive, 2026-11-06): *always give back
to anything we can; unused compute should always be used to make things
better.* When fleet research produces data an upstream project lacks —
measurements, bug reproductions, validation on hardware maintainers don't
own — the contribution is **drafted as a matter of course**.

**Posting is different from drafting.** Anything posted publicly under the
owner's GitHub account (RayJoeMan) takes the owner's per-item OK first.
A row below is a candidate, never an authorization.

The fleet's comparative advantage is not kernel authorship — it is
**hardware access + measurement discipline**: controlled, replicated,
log-attached measurements on the hardware cells public benchmarks skip
(Maxwell sm_50/sm_52, Pascal, dual-socket AVX-only Xeons behind DDR3,
WSL2 with real NUMA topology).

## Tracker

| # | Project | Contribution | Evidence state | Status |
|---|---|---|---|---|
| C1 | llama.cpp (`ggml-org/llama.cpp`) | Bug report: internal `--numa distribute` mode wedges generation on dual-socket WSL2 (zero tokens in 14 min) while external NUMA placement works | Data exists in the fleet record (platform hazard, Fortress pre-build) | **DRAFT — NOT SENT** ([draft](llama-cpp-numa-distribute-wedge-DRAFT.md)) |
| C2 | nvdriver (`nvdriver/nvdriver`) | PR #1135: rmapi — source IMEX channel count from profile default when unset | Reproduced and fixed from fleet guest-lane work | **MERGED** (2026-12-09) — the fleet's first merged upstream contribution |
| C3 | nvdriver (`nvdriver/nvdriver`) | PR #1264: rmapi — scrub video memory at free time instead of synchronously at alloc | Measured locally: a 512 MiB free drops from 7,772 ms (synchronous scrub at alloc) to 1.223 ms; third-party testing on Ampere + Blackwell (2026-12-11): bit-exact CUDA parity on 595 and 580 stacks, clean unload | **CLOSED — superseded upstream** by PR #1579 (scrub video memory on free with the copy engine, as stock PMA does, merged as `f4601d30`): upstream implemented the PR's stated objective by a different mechanism, and the PR's diff no longer applies to the reworked files (fleet desk checks, 2026-12-15/16) |
| C4 | nvdriver (`nvdriver/nvdriver`) | PR #1259: rmapi — fail P2P alloc and stop claiming PCIe P2P caps when no peer machinery exists ("honest-off") | Fleet P2P investigation record | **CLOSED — superseded** by PR #1367: merging it would have kept TU104 P2P switched off in front of a working fix; the posture question it raised survives as a follow-up, not as this PR |
| C5 | nvdriver (`nvdriver/nvdriver`) | PR #1367: implement GSP-route P2P peer establishment (mailbox + peer_id), validated on TU104 | The fix record in `docs/` (ceiling mechanism + 256 MiB validation); full-chain validation 2026-12-12 on the fleet pin build carrying this PR's commit: `make check` green, SIM 2,630/0, guest parity 37/37, full P2P battery clean (soak 12,000 ops 0/0; 300 s stress 66,869 peer ops 0/0) | **OPEN** (filed 2026-12-11) — CI green on the PR head (2026-12-12). Later record (2026-12-17/19): the upstream PR branch itself is stale against current master and trial-merges with conflicts in `rmapi_engine.rs` / `ga10x_gsp.rs` — branch staleness on the PR, not a defect in the patch; the carried patch in the fleet's adopted pin is byte-identical in content and merge-trees onto the v0.4.0 tag with zero conflicts. The fleet's local posture (L8) stands until the PR merges or the owner rules otherwise |

*Notes on the nvdriver rows (states verified first-hand against
the upstream tracker, 2026-12-11/12): evidence comments and
corrections were also posted under the fleet's GitHub identity on
upstream issues #1060, #1055–#1058, and #1152 during this period;
the rows above cover pull requests only. The fleet's local
no-peer-workloads posture stands until PR #1367 merges or the
owner rules otherwise — the filing is not the capability being
upstream-available.*

*Further ready candidates exist in the fleet's private contribution map
(bundled-backend behavior on Maxwell, quantized-KV failure envelopes, a
silent serving-config breakage class). They enter this tracker as their
drafts are written and checked against the upstream trackers — duplication
checks happen at draft time, not before.*
