# A 30B MoE as a laptop judge lane: qwen3:30b-a3b adopted on the 2016 Mint at 32 GB

- **Date:** 2026-11-17 (adopted)
- **Platform:** Mint — see `platforms/mint.md`; fingerprint in
  force at adoption: ASUS ROG GL752VW, i7-6700HQ (AVX2),
  **32 GB DDR4-2400** (upgraded from 16 GB, 2026-11-16),
  GTX 960M 2 GB (the 30B lane is CPU-resident; the card cannot
  hold it), Ollama user service
- **Source record:** TUNING **#296** (adoption review,
  2026-11-17); judge proof run: Mint 30B judge backlog report,
  2026-11-17. The ~11.3 tok/s rate is the adoption-review
  figure, corroborated as the standing baseline in the
  2026-11-22 Qwen3-Coder tryout report's comparison table.

## Question

Can a 2016 laptop with 32 GB of RAM run a 30B-class MoE model
usefully — not as a curiosity, but as a standing production
lane with a defined job — and what job is it actually good at?

## Method

qwen3:30b-a3b (MoE, ~3B active) served by the Mint's standing
Ollama lane, CPU-resident. The adoption review (TUNING #296)
scoped the lane by role, not by headline rate: slow quality
drafting plus *judge* duty — the escalation seat for the
fleet's VERIFY gate, where a draft the small-model gate leaves
UNVERIFIED may be escalated **once** to the 30B judge and is
filed only on a judge PASS (a judge FAIL/UNVERIFIED closes the
item; there is no third attempt). Lane parameters were written
into the production queue's parameter profiles with the
adoption: temp 0.5 drafting / 0 verify, num_predict 8192
drafting / ≥4096 verify, **serial use only** (the box has one
effective runner slot under load).

The same review re-scoped an older safety rule on the new
evidence: TUNING #239's ban on CPU-only loads — written when
the box had 16 GB — now applies to the 16 GB configuration
only. At 32 GB, CPU-only loads of this model are permitted;
AUTO fit remains the default cold-start shape.

## Measured result

- Standing eval rate **~11.3 tok/s** CPU-resident at 32 GB —
  slow, and fast enough for the lane's actual work: serial
  quality drafts and one-shot verdicts, not interactive chat.
- Judge proof, first production backlog (2026-11-17): 4
  escalated drafts judged in **393.8 s serial, 6,221 tokens
  all-in** — and all 4 verdicts were well-formed on the single
  attempt through the gate's validators, which the small
  verifiers had never managed on these drafts. The lane's
  value is verdict *form and judgment at the margin*, not
  throughput.
- A negative control from the same program, kept on the
  record: the 30B is **not** the merge-loop checker. An
  earlier probe (TUNING #260, E249) missed its checker bar
  (0/3 recall against a 1-of-6 closure threshold) and the
  slot stayed closed; the adoption is for the escalation
  judge seat only, a different job with a different bar.
- Also closed the same day, by measurement: a transferred
  Fortress champion artifact (the UD-Q3_K_XL 30B build) was
  **not** certified as a champion-overflow lane on the Mint
  (E274); the copy was deleted on the owner's direction and
  the Mint's own 30B lane was untouched. The laptop lane is
  the stock Ollama model, not a transplant.

## Verdict

**ADOPTED** (TUNING #296, 2026-11-17): qwen3:30b-a3b is the
Mint's standing slow-quality + judge lane — VERIFY-gate
escalation for UNVERIFIED drafts, one escalation per item,
serial use only. The #239 CPU-only load ban is re-scoped to
16 GB configurations. On old hardware the useful question is
never "can it run the big model" — it is "which seat does
the measured rate actually fill." Here: the judge's chair,
not the checker's desk.
