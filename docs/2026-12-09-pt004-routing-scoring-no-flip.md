# Four scorings of one routing bake-off agree in every block: the challenger wins on completions and ships 69 wrong answers doing it — no flip

- **Date:** 2026-12-09 (measured)
- **Platform:** fleet routing bake-off harness — a frozen
  task set (primary block n=666), the fail-closed
  incumbent router vs a challenger, scored four ways:
  the paper's frontier metric and three fleet variants
  (MCR / ICR / ACR).
- **Source record:** PT-004 run report, 2026-12-09
  (`pt-004-run-2026-12-09.md`). Filed in `docs/` as a
  completed test record (no F-number).

## Question

A routing paper's headline depends on its scoring rule:
under the paper's frontier metric, does a more aggressive
router beat a fail-closed incumbent — and does the answer
survive re-scoring under the fleet's own metrics?

## Measured result

**NO FLIP.** The frontier scoring and all three fleet
scorings (MCR / ICR / ACR) **agreed in every block** — the
paper's metric is not what decides this comparison, on
this data.

**What the agreement conceals, and the report does not:**
in the primary block the challenger wins under every
scoring — while carrying **69 shipped-wrong** results
against the incumbent's **0**. Its lead is built entirely
of completions the fail-closed incumbent never landed
(8 of 666 tasks): the incumbent refuses work it cannot
verify; the challenger ships it, wrong, and the scorings
credit the completions. Every metric that counts a
shipped-wrong answer as a completion will crown the
challenger; the fleet's practice counts shipped-wrong as
the failure it is.

## Verdict

**Paper filed as confirming on fleet data — for the
scoring question.** The routing question it appears to
answer is settled by the shipped-wrong column, not the
scoreboard: a router that ships 69 wrong answers against
0 does not replace a fail-closed incumbent under any
scoring the fleet will use. The durable lesson travels
with the numbers: when a challenger "wins," read the
error column before the score column — the win and the
errors are usually the same rows.
