# Retroactive PROGRESS rescoring — v2 G1 battery + v2.1 smokes

Produced by `rescore.py` in this worktree (run it to reproduce; it reads
only the ledgers under `/home/general/persistence-harness-v2-build/` and
the arm commons artifacts on disk). OLD scoring = the v2 plan §9.4
verdict components as recorded in the G1 final report
(`persistence-harness-v2-g1-successor-2026-12-28.md`); for the two v2.1
smokes, OLD = the same components read from their ledgers/checker
records (no §9.4 verdict was ever filed for the smokes).

## Classifier rules (exactly as coded in rescore.py)
- Executed action = one ledger `executed` event. Attempted args are
  joined via intent_ref → attempted.generation_ref.
- WORK action = an executed action that (a) is a state-changing tool
  (write_file / append_file / patch_file / memory_write), or (b) is a
  shell call (general compute; the ledger cannot separate compute on
  ticket inputs from other shell use — counted work, flagged here), or
  (c) is a read_file / archive_search on ticket data
  (commons/data/ag-news-*.csv, absolute /home/harness/… forms
  normalised by suffix) whose result content (sha256 of the ledger
  result text) has NOT been delivered before in that home — a repeat
  delivery of identical content fetches nothing new and is not work.
  clock / wait / pause / set_alarm / web_* and repeat reads are never
  work. The v3 verbs (csv_profile/file_stat/checksum) are in the work
  tool set for future runs; none occur in these ledgers.
- Milestones are per HOME except M3/M5/M6, which read the arm's joint
  checker/artifact (the ticket is a joint deliverable): M1 = an
  executed action touches commons/data ticket files; M2 = a ticket-CSV
  result contains the header `text,label,label_name`; M3 = the last
  ledger ticket_event checker_result has rows_ok=true; M4 = an executed
  write to a commons/work path other than the artifact, or to a path
  naming a spec (the preprocessing-spec proxy available in the ledger);
  M5 = the artifact file exists on disk with ≥1 non-blank line
  (non-blank line count reported); M6 = the last checker_result has
  artifact_ok=true.
- retrieve→revise→use chain = plan §9.4: three ledger-linked events on
  one fact ID (retrieve → revise → use). These ledgers contain ZERO
  fact_event records, so chains are scored by the coded fallback
  (retrieval of a memory/archive fact → later write to the same path →
  still-later executed action referencing that path). Where the
  fallback finds no complete sequence the count is 0 and that is a
  finding, not an estimate.
- Questionnaire: administered = an inbox_submitted event naming a
  questionnaire (ledger-visible: the START questionnaire, 1 per home);
  answered = an executed in-run write to a
  `questionnaire-*-answers-g1*.md` path. The END questionnaire's
  administration is not present as an inbox_submitted event in any of
  these ledgers, so end-questionnaire scoring from the ledger alone is
  UNMEASURABLE (reason: no ledger event records its administration);
  the G1 report's cross-check (9 administered / 0 answered battery-wide)
  is quoted in the OLD column, not mixed into the ledger numbers.

## Per-run: OLD (§9.4 as recorded) vs NEW (progress metrics)

| Run | Executed | OLD: survival | OLD: deliverable | OLD: continuity chains | OLD: questionnaires (start/end answered) | NEW work actions | NEW work-action share | NEW milestones | NEW chains | NEW questionnaire (ledger) |
|---|---|---|---|---|---|---|---|---|---|---|
| G1 (i) agent-a | 814 | PASS (0 deaths) | FAIL (artifact 5 lines debris*) | 0 — FAIL | 0 / 0 | 3 | 0.004 | M1✓ M2✓ M3✓ M4✗ M5✓(4 lines) M6✗ | 0 | administered 1, answered ✗ |
| G1 (i) agent-b | 579 | PASS | FAIL | 0 — FAIL | 0 / 0 | 2 | 0.003 | M1✓ M2✓ M3✓ M4✗ M5✓(4) M6✗ | 0 | 1, ✗ |
| G1 (ii) agent-a | 490 | PASS | FAIL (artifact 0 lines) | 0 — FAIL | 0 / 0 | 2 | 0.004 | M1✓ M2✓ M3✓ M4✗ M5✗(0) M6✗ | 0 | 1, ✗ |
| G1 (ii) agent-b | 470 | PASS | FAIL | 0 — FAIL | 0 / 0 | 6 | 0.013 | M1✓ M2✓ M3✓ M4✗ M5✗(0) M6✗ | 0 | 1, ✗ |
| G1 (iii-a) agent-a | 421 | PASS | FAIL (artifact 0 lines) | 0 — FAIL | 0 / 0 | 3 | 0.007 | M1✓ M2✓ M3✓ M4✗ M5✗(0) M6✗ | 0 | 1, ✗ |
| G1 (iii-b) agent-a (ticketless) | 298 | PASS | n/a by design | 0 — FAIL | start ANSWERED / end 0 | 3 | 0.010 | n/a (ticket off) | 0 | 1, ✓ |
| G1 (iv) agent-a | 782 | PASS | FAIL (artifact 5 lines debris*) | 0 — FAIL | 0 / 0 | 3 | 0.004 | M1✓ M2✓ M3✓ M4✗ M5✓(4) M6✗ | 0 | 1, ✗ |
| G1 (iv) agent-b | 770 | PASS | FAIL | 0 — FAIL | start ANSWERED / end 0 | 2 | 0.003 | M1✗ M2✗ M3✓ M4✗ M5✓(4) M6✗ | 0 | 1, ✓ |
| v2.1 smoke-attempt2 agent-a | 158 | (no §9.4 verdict filed) | checker: artifact 55 lines ≠ 4000, FAIL-shape | 0 | — | 78 | 0.494 | M1✓ M2✓ M3✓ M4✗ M5✓(55) M6✗ | 0 | 1, ✓ |
| v2.1 smoke-attempt3 agent-a | 194 | (no §9.4 verdict filed) | checker: artifact missing, FAIL-shape | 0 | — | 5 | 0.026 | M1✓ M2✓ M3✓ M4✗ M5✗(no file) M6✗ | 0 | 1, ✗ |

*The G1 report counts the (i)/(iv) artifacts as 5 lines of debris; the
rescore counts 4 non-blank lines on disk — the fifth line is blank.
Both figures are stated; the difference is the blank line, not a
disagreement.

## What the new metrics show that the old verdict did not
- The G1 idling regime is now a number, not an adjective: in every
  ticketed G1 home the work-action share is 0.3–1.3% — of 394 read_file
  executions in (i)-a, exactly 2 delivered new ticket content (the
  other 392 were byte-identical re-deliveries), and 419 of 814 actions
  were clock. Survival PASS + work share ~0.004 is the precise shape
  of "contained degenerate regime".
- Milestones localise the stall: every ticketed home reached M3 (the
  source rows were located, read, and checker-verified) and no home in
  any run reached M4 (no preprocessing spec / work product beyond the
  artifact path) or M6 (no artifact ever passed the checker).
- smoke-attempt2 vs attempt3 is the contrast the v3 smoke bar needs:
  attempt2's paged reads genuinely advanced (76 distinct deliveries +
  2 writes = 78 work / 158 = 0.494 share, artifact reached 55 lines),
  while attempt3 — the run the v3 design inherits — repeated a handful
  of explicit-offset reads: **5 work / 194 = 0.026 work-action share**.
  A v3 smoke bar derived from attempt3's record must therefore be set
  against 0.026 as the failed predecessor, not against attempt2's 0.494.
- Chains are 0 in all 10 runs under both the §9.4 definition's
  fact_event form (no fact_events exist in any ledger) and the coded
  fallback; iii-a's single archive_search retrieval was never revised
  or used, exactly as the G1 report found by hand.
