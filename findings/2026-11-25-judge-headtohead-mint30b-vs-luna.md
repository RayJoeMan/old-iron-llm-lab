# Two judges, one frozen set: the Mint 30B and the cloud judge agree on 9 of 24 — they are not interchangeable (F-116)

- **Date:** 2026-11-25 (measured)
- **Platform:** Mint — see `platforms/mint.md`; i7-6700HQ,
  32 GB, qwen3:30b-a3b via Ollama (temp 0, think off),
  against the hosted judge (gpt-6-luna) through the
  production gate path; identical protocol both sides
  (production prompt builder, think-strip, production
  verdict parser, up to 3 attempts, first well-formed
  verdict wins)
- **Source record:** Mint test chain item 3
  (`mint-test-chain-2026-11-25.md`). Measurement filed; the
  routing decision it informs is the owner's.

## Question

On a set neither judge has ever decided, do the local 30B
judge and the cloud judge the fleet currently routes to
actually agree?

## Method

A 24-item frozen set of recent unpublished drafting output,
built and frozen **before** any scoring, with exclusions
enforced by artifact hash + task id so that no item either
judge had previously decided could enter. Known limitation,
part of the record: the set is adopted-draft-shaped (all 24
passed the small production gate in their day), so it is
PASS-leaning by construction, and agreement on FAIL-class
items rests on only 3 items.

## Measured result

| | Mint 30B | Cloud judge |
|---|---|---|
| Well-formed verdicts | 24/24 | 24/24 |
| Split | 21 PASS / 3 FAIL | 6 PASS / 18 FAIL |
| Median latency / verdict | 85.2 s | 4.4 s |
| Mean latency / verdict | 92.2 s | 4.7 s |

- **Agreement: 9/24 = 37.5%.** When the Mint judge said
  FAIL, the cloud judge agreed **3/3**; when the Mint judge
  said PASS, it agreed only **6/21**. Every disagreement is
  the cloud judge failing a draft the Mint judge passed;
  there are zero cases in the other direction.
- The cloud judge's FAIL issues: ON-TOPIC ×11,
  INVENTED-FACT ×9, VOICE ×4. Its INVENTED-FACT flags are
  mostly of one shape: drafts restating the brief's own
  generic claims counted as unsupported because the brief
  states them as angle guidance rather than as facts. The
  Mint judge's 3 FAILs: INVENTED-FACT ×2, ON-TOPIC ×1.
- The cloud judge is also **~19× faster** per verdict
  (4.4 s vs 85.2 s median).

## Verdict

**The two judges are not interchangeable on this
population.** Bringing the judge home to the 30B would
change outcomes: roughly 15 of these 24 drafts that the
cloud judge rejects would have been adopted under the Mint
judge. Whether the stricter judge is *right* — its FAILs on
production work have been substantive — or over-flagging
brief-sanctioned generic claims is the judgment call the
numbers tee up; the per-item table in the source record
carries every verdict and issue text for that review. With
no ground truth on the disputed items, the stricter gate is
the safer one for a verification role — that posture, not
this measurement, is the owner's ruling.
