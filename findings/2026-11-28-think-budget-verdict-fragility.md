# A gate's "validated" rate can be a think-budget survival rate: verdicts that reason past the token budget strip to empty (F-112)

- **Date:** 2026-11-28 (mechanism established across the
  battery, 2026-11-27 → 2026-11-28)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  Qwen3-8B Q4_K_M served by Ollama and llama.cpp (build
  2c192444c) across the M4000 seat and RTX bench cards
- **Source record:** Post-burn battery completion report,
  cross-cutting finding 1 (`battery-wave2-2026-11-26.md`),
  from the per-item data of T14, T15, and T17 pair ii
  (`T14-result.md`, `T15-result.md`, `T17-result.md`).

## Question

Across three independent legs, VERIFY and drafting
validation counts sat in a narrow band (7–9 of 12) on *every*
arm — including the deployed production seat. Is that a
verdict-quality signal, or an artifact of the replay
harness?

## Measured result

- **Every invalid VERIFY/drafting response in the surviving
  per-item data is 0 chars after a full-length generation;
  every valid VERIFY response is exactly 13 chars** (a
  verdict line). Invalid-item end-to-end times scale as
  512 tokens ÷ the arm's decode rate (~46 s on one arm,
  ~83 s on the CPU-offloaded seat) — the generation ran to
  the budget; the verdict never emerged.
- Mechanism: Qwen3-8B spends its generation inside think
  blocks that the harness strips. Items whose reasoning
  exceeds the replay's 512-token budget return an **empty
  verdict** after the strip and score invalid. "Validated"
  in this battery therefore means *verdict survived the
  think strip within 512 tokens* — an arm-independent
  property of model + budget + item, which is why the counts
  are flat across arms of wildly different speed.
- The same mechanism explains T14's drafting shape-4 losses
  (empty responses on both routes, concentrated in one item
  family) and T15's validation column. (Drafting's standing
  configuration had already settled a ≥8192-token budget for
  this same reason; the VERIFY replay's 512 was the freeze's
  registered shape and was not altered mid-leg.)
- **Sharpest consequence — the relocation gate (T17
  pair ii):** the checker was stood up on a bench RTX and
  replayed a fixed 20-item gate (16 unique items) against
  the M4000 baseline at temperature 0. **Verdicts matched
  on 14/16.** Both flips are think-budget edge cases:
  one item went PASS (13 chars, seat) → empty (0 chars,
  bench); another went 7-char stub (seat) → FAIL (16 chars,
  bench). The protocol's consequence was applied exactly —
  the production seat was never touched, and post-checks
  verified it byte-identical. Pair ii's split arms remain
  unmeasured: the gate's precedence is the protocol working
  as registered, not a null result.

## Verdict

**Any gate or relocation replay must budget for think
content, or its validation rates measure budget survival,
not verdict quality.** Standing implication: the checker
cannot currently pass its own relocation gate at the
512-token budget, because borderline verdicts flip between
empty and emitted across hardware. Any future checker move
— including the placement F-109's numbers point to — first
needs verdict stability fixed (generation budget /
think-strip handling). That fix is a checker configuration
change, subject to the freeze that keeps such changes out
of an in-flight bake-off window, and is therefore the
owner's call, not a battery action.
