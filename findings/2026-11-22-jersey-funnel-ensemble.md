# The jersey-number funnel: a swarm of weak readers, measured — agreement is a routing signal, not evidence (F-105)

- **Date:** 2026-11-22 (measured; panel-critiqued same day)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  reader/checker lanes on the RTX 4000s, the production
  checker seat on the M4000 (Maxwell sm_52); specialist arms
  executed in a network-isolated sandbox on Fortress
- **Source record:** Phase D/E/F bake-off reports, 2026-11-21/22
  (`ocr-arms-bakeoff`, `enhancement-arms-bakeoff`,
  `specialist-readers-bakeoff`), the sandboxed specialist
  battery final report (2026-11-22), and the frontier-panel
  critique of the assembled process (2026-11-22), which caught
  and corrected the pooled-figure errors recorded below.

## Question

A production pipeline reads jersey numbers from amateur
lacrosse footage: a VLM reader proposes, a second VLM checks,
a human verdicts the queue — and the verdicts (2,580 items,
100% decided) are the gold. Around that core sits a crowd of
candidate specialists (OCR engines, fine-tuned readers,
legibility classifiers, temporal models). Which voices
actually add signal, what is the ensemble worth over the
best single reader, and what may agreement between voices
legitimately be used for?

## Method

Frozen eval sets throughout: subset150 (150 unique items:
86 known-truth / 64 rejects) and subset80 (46 / 34),
**subset80 ⊂ subset150** — all figures per-subset, never
pooled (see the correction below). Gold snapshot
md5-verified; production issue rule (≥2 crops agree, none
disagree) unless an arm's contract says otherwise. Every
specialist arm was scored on the same subsets against the
same bars: the independent-confirmation seat is held to
EasyOCR's standard (100% issued precision, 0 false issues).
Third-party checkpoints and repo code ran only inside a
network/mount-isolated sandbox (isolation proven before any
load), after the owner's explicit go-ahead; no incidents.

## Measured result

**The core funnel.**
- InternVL3-8B (reader): 69.6% exact on known-truth
  (subset80), issued precision 84.8% (56/66).
- Qwen3-VL-8B (checker): subset150 precision 81.0%,
  recall 54.7% under the headline protocol; on the M4000
  its per-item cost is a **48.2 s median, sequential** —
  the checker is the pipeline's binding constraint, which
  is why checker policy is gated rather than universal.
- Raw frames beat every enhancement view tested;
  enhancement-as-replacement is dead on this evidence.

**The agreement correction (the panel's catch, kept
visible per the honesty rules).** The assembled draft's
headline pooled the two subsets and double-counted items.
Corrected, on unique items: ≥3/4 multi-view agreement is
right **42/43 = 97.7%** of the time — but it is one reader
agreeing with itself under perturbation, **not** independent
evidence. It is demoted to a routing/priority signal: it
orders the human queue; it files nothing. The draft's
seat-7 tally was likewise wrong against its own table:
best-channel views rescue **4 items and poison 3** (unique),
a net +1 — not the claimed margin.

**The one independent voice.** EasyOCR never disagrees with
any arm on co-issued items and confirms **15/15 on unique
items at 100% precision**, confidence AUC 0.81. It is
sparse — that is the shape of an independent-confirmation
seat: low coverage, zero false issues, genuinely
independent errors.

**The specialist battery — no seats.** PARSeq ×3 (best:
soccer fine-tune, 85.2% precision but 11/64 false issues;
its failures are recognition, not localization — a tight
60% center crop moves 12/30 → 11/30 on items the reader got
right), TrOCR (wins 0 of 17 disagreements), MatchLive
(0.07 s/crop and loses *every* disagreement against every
arm), E-BARD (39% false-issue rate on subset150 rejects —
actively dangerous alone), legibility classifiers (AUC
0.652 / 0.703; threshold economics negative at every
cutoff), temporal BiLSTM (issues on 100% of items,
64/64 false issues — the most dangerous failure mode
measured), Uncertainty-JNR (7.0% exact as a reader — but
its Dirichlet uncertainty separates its own rare correct
reads from its errors at **AUC 0.883**, the strongest
confidence signal in the program; the mechanism is
harvested as a design candidate, the reader is not),
JEDE (number head at chance on lacrosse footage), and
PaddleOCR — **cannot run at all**: its build needs AVX2
and these Xeons are AVX-only. The wall is real, and it is
that stack's (see the CPU-YOLO probe, same round).

**The ensemble ceiling.** Oracle union over all voices:
**63/86 = 73.3%** of known-truth items (subset150), vs
67.4% for the stored-reads base — the entire specialist
crowd adds +5 items net, nearly all of it PARSeq's small
independent signal, now kept as stacker feature columns.
The recoverable margin lives in the readers' abstentions,
not in more readers.

## Verdict

**MEASURED — the funnel stands as built:** InternVL3-8B
reads, Qwen3-VL-8B checks (gated, because 48.2 s/item is
the constraint), EasyOCR holds the independent-confirmation
seat alone, view-agreement routes but never files, and no
specialist measured earns a seat. The owner's doctrine,
adopted the same day, is the one-line summary: relying on
one thing to work really well goes against the swarm
mentality — so the swarm was measured, voice by voice,
and most of it was told no.
