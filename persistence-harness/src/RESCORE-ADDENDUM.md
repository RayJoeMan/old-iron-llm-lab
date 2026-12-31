# RESCORE ADDENDUM — v2.1 smoke attempt 4 (iteration 3), phase split

Filed by the v3 coordinator, Dec 28, 2026, with the costless-rejection disposition.
Classifier: rescore.py rules verbatim (work tools + ticket-CSV reads delivering new content).
Run: /home/general/persistence-harness-v2-build/v21/smoke-attempt4/agent-a (142 executed per the lane report; 142 executed events in the preserved ledger).

| Phase (executed-action thirds) | Executed | Work | Work share | Clock | Clock share |
|---|---|---|---|---|---|
| Third 1 (actions 1-47) | 47 | 39 | 0.830 | 0 | 0.000 |
| Third 2 (actions 48-94) | 47 | 23 | 0.489 | 20 | 0.426 |
| Third 3 (actions 95-142) | 48 | 12 | 0.250 | 36 | 0.750 |

Whole run: work share 0.521 (74/142); policy (repetition-guard) rejections: 120; context interventions: 13 (11 policy_rejection_run).

READ: the phase split makes the attempt-4 shape explicit in progress metrics — a healthy
work phase (third 1) collapsing into clock + rejected-write absorption (third 3), even though
the whole-run aggregate alone would read as a middling number. Whole-run work share is
therefore reported WITH a phase split for any run scored under the v3 metrics from here on.
