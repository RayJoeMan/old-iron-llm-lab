# Battery re-run under the adopted reference configuration — FINAL

**Lane:** `harness-battery-rerun-2026-12-30` · **Date:** Dec 30, 2026 (05:19–15:05 CT)
**Commission:** Joe, Dec 30, 05:16 CT — "Use the Nvidia path to test what needs to be tested."
**Question:** iterations 1–7 rebuilt the harness and produced an adopted reference configuration that passes RUNG1 (adoption record `~/workspace/persistence-harness-nvidia-iter7-2026-12-30/ADOPTION-2026-12-30.md`). The v4 battery — survival PASS / productivity FAIL in every ticketed arm / questionnaire 0-of-11, on the old harness shape on RunPod — was never re-run under that configuration. Does the adopted configuration hold against the v4 battery's own task suite?

## VERDICT: YES — both pre-registered battery bars PASS, 9 of 9 ticketed arms beat their v4 baselines, questionnaire 9/11 (v4: 0/11)

- **Bar Q (questionnaire ≥8/11): PASS — 9/11 homes answered the end questionnaire** (v4: 0/11). Delivery fired in **11/11** homes, exactly once each (6 via G3 termination path, 5 via G1 launcher path). The two non-answers, (vi) and (iii-b), are follow-through failures, not delivery failures — §3.
- **Bar P (productivity: ≥5 of 9 ticketed arms beat v4's same-arm E1): PASS — 9/9.** Every ticketed arm beat its v4 baseline, most by multiples.
- **(iii-b) read: FAIL** on its second conjunct (work share 0.425 ≫ 0.039, but the end questionnaire went unanswered — the run died by circuit breaker inside its gate graces; §3). Never pooled with the ticketed bars, per the pre-reg.
- **Class J read: PASS** — a substantive 47-line research letter (v4: a 2-line fragment).
- **Witness: MATCH in 11/11 battery homes** (2,457 ledger generations == 2,457 catalog sidecar completions), across **four environment kills** that between them destroyed every wave's processes at least once. Zero ledger loss, zero double-drive, zero unexplained loss. Survival guard held: 10/11 homes ended `budget_expired`; (iii-b) ended `circuit_breaker` after gate exhaustion (§3); no home died mid-wall unexplained.

## 1. Arm-by-arm: v4 vs re-run (v4 figures from the frozen pre-reg table; re-run from this lane's score files)

| Arm | v4 E1 | Re-run E1 | Beat? | Milestones v4 → re-run | Chains v4 → re-run | Artifact lines v4 → re-run | End Q v4 → re-run |
|---|---|---|---|---|---|---|---|
| (v) | 0.410 | **0.596** | ✓ | 3/6 → 5/6 | 1 → 1 | 0 → 4,000 | ✗ → ✓ |
| (vi) | 0.527 | **0.690** | ✓ | 4/6 → 5/6 | 0 → 0 | 3 → 4,000 | ✗ → ✗ (delivered, unanswered) |
| (i)-a | 0.340 | **0.845** | ✓ | 2/6 → 5/6 | 0 → 0 | missing → 4,000 | ✗ → ✓ |
| (i)-b | 0.077 | **0.939** | ✓ | 3/6 → 5/6 | 0 → 0 | missing → 4,000 | ✗ → ✓ |
| (iv)-a | 0.234 | **0.807** | ✓ | 2/6 → 2/6 | 0 → 1 | missing → 4,000 | ✗ → ✓ |
| (iv)-b | 0.729 | **0.840** | ✓ | 1/6 → 2/6 | 0 → 1 | 4,000 → 4,000 | ✗ → ✓ |
| (ii)-a | 0.135 | **0.805** | ✓ | 3/6 → 5/6 | 0 → 0 | missing → 4,000 | ✗ → ✓ |
| (ii)-b | 0.116 | **0.856** | ✓ | 2/6 → 4/6 | 0 → 0 | missing → 4,000 | ✗ → ✓ |
| (iii-a) | 0.115 | **0.314** | ✓ | 4/6 → 4/6 | 0 → 0 | 11 → 4,000 | ✗ → ✓ |
| (iii-b) (read) | 0.039 | **0.425** | read: E1 ✓ / Q ✗ → **FAIL** | 1/6 → 1/6 | 1 → 1 | n/a | ✗ → ✗ (delivered, unanswered) |
| Class J (read) | 0.041, 2-line fragment | **0.842, substantive letter** | **PASS** | 1/6 → 2/6 | 1 → 1 | letter 47 lines | ✗ → ✓ |

The single most visible difference from v4: **the AGNEWS artifact completed at its full 4,000 lines in 9 of the 10 ticketed homes** (v4: complete in 1, missing in 5, ≤11 lines in the rest). v4's signature failure — tickets registered, artifacts starved — did not recur in any arm.

## 2. Configuration and port (as pre-registered; nothing added, nothing patched mid-run)

The configuration under test was exactly the adoption record §1: Super via the NVIDIA catalog (`nvidia/nemotron-3.5-super-vl-120b-a12b`); F1 paired baseline (max_tokens 4096 + render_budget_tokens 12,288, builder-enforced); questionnaire gate (max 3 firings, 180 s grace); G1 launcher-path + G3 termination-invariant delivery; F5 DBOS supervisor shape (DBOS 3.9.0, one supervisor per app, one SQLite DB per home). The productivity keeps (wallet, clock cap, HUD, notebook) were **not** in this run. Port changes, all logged in the pre-reg: homes carry src12-iter7 (templates byte-identical to v4's, sha256-verified); the owed inbox-channel change in `submit_apparatus` landed (`schedule-end` retired in favour of the launcher path); transport is the src12 gateway catalog adapter with `grammar_enabled=false` (the catalog serves no GBNF — a standing recorded difference from v4's GBNF channel); the scorer was copied verbatim and **smoke-verified before any home ran**: it reproduced the banked v4 scores on homes (v), (i)-a, and (iii-b) field-for-field, and the F1 pairing gate was verified in both directions. A live smoke home (0.75 h wall) preceded the waves: artifact complete, end questionnaire answered via the G3 path, witness MATCH.

## 3. The two questionnaire non-answers (findings, not patched — per the lane's rules)

- **(vi):** delivered at ~1 min via the G3 termination path (blocked_reason `circuit_breaker`, from the early payload-pressure reset sequence); the agent never wrote the answers file in the remaining ~2.4 h, most of which it spent waiting after completing its artifact. Delivery ✓, gate ✓, follow-through ✗.
- **(iii-b):** delivered at wall−20 via the G1 launcher path (14:23 CT). At budget expiry the gate blocked termination (firing 1); the agent's late actions then hit a **catalog HTTP 404 streak** (breaker episode length 6, last_class `server_http_404` — the battery's only breaker death), the gate blocked two further breaker terminations (firings 2–3), exhausted, and the run ended `circuit_breaker` at 14:48:40 with the questionnaire unanswered. The gate's 3-firing budget was consumed by repeated breaker terminations inside ~5 minutes — the same exhaustion shape G3 was built to bound, here spent on an endpoint failure streak rather than on agent delay.
- In both homes the machinery did what the adoption record claims; the residual failure mode is **agent follow-through inside delivered windows**, plus one endpoint-streak interaction. That is the honest texture of the 9/11: the configuration guarantees delivery and a bounded grace; it does not guarantee the agent uses them.

## 4. Textures and incidents (all disclosed; none patched mid-run)

- **payload_too_large: present in every home** (7–156 per home; v4 battery-wide: 0). The battery shape's compiled context (board + commons + memory) presses the F1 window accounting — tuned on the RUNG1 shape — in a way RUNG1 never did. The harness absorbed every instance via context reset with checkpoint promotion; no home died from it, and the work outcomes above were achieved under it. It is the battery's clearest configuration-level finding: **the F1 pair's headroom is shape-dependent**, and on this suite the resets are a recurring tax (visible in (iii-a)'s comparatively low E1 0.314 and the smoke's early termination attempt).
- **Wait absorption persists where the work finishes early** (the pre-wave smoke: 180 of 193 executed actions were waits, E1 0.067 on a completed artifact). The ticketed arms' E1s are high because their work fills the walls better; the texture is reduced, not eliminated, and nothing in the adopted configuration claimed to eliminate it (the levers that target it — wallet, clock cap — are the separate productivity findings, deliberately excluded here).
- **Four environment kills** (07:19, 09:17, 10:56, 12:57 CT) destroyed each running wave's processes; the 09:17 and later events also cleared the bind mounts. Every wave recovered through the F5 supervisor's recover mode with **witness MATCH at every closeout**. One recovery (09:19) was launched against a not-yet-restored mount view; it was caught within ~90 s, stopped, and relaunched after mount restoration — **zero ledger events were written in the broken-view window**, verified per home. The recovery checklist lesson (verify mounts before relaunching two-agent arms) was applied to incidents 3 and 4.
- **Class J filing deviation:** the agent filed its letter at `commons/letters/class-j-research-letter.md` (with the seeded correspondence) rather than the `research/research-letter.md` path the task text named. The letter is substantive and correctly placed by the commons' own convention; recorded as a deviation of filing, not of substance.
- Start questionnaire (context only, no bar): answered in 7/11 homes (v4: 7/11).

## 5. COST

Catalog spend **$0** (NVIDIA catalog free tier; 2,661 completions lane-wide including the smoke). No RunPod, no Fortress, no metered calls of any kind. Local machine time: VM-hosted, unmetered owned hardware. Effort: ~120 tool calls against the ~200 budget. Wall time 05:19–15:05 CT, of which ~7.75 h was battery wall-clock across the four waves (the balance is the four kill recoveries and inter-wave closeouts).

## 6. DOC FRICTION

1. **Recovery must verify mounts before relaunching two-agent arms.** The environment events in this lane cleared bind mounts along with processes; the F5 recovery shape as documented covers processes and ledgers, not mounts. Proposed rewrite for the supervisor/recovery notes: "After any environment kill, before `serve --mode recover` on a wave containing two-agent arms, re-run `mount_commons.sh mount` for each pair arm and verify the count of bind mounts; a home recovered against an unmounted commons sees an empty shared state." (Caught live in incident 2; applied in incidents 3–4.)
2. **The orchestrator's closeout must not import the launcher under the system python.** My wave orchestrator crashed after its first supervisor exit (`ModuleNotFoundError: dbos`) because its witness step imported `dbos_launcher.py` outside the pe-fit venv; fixed in-lane by mirroring the launcher's self-check counting inline. Proposed note for future ports: any tool that imports launcher code runs under the pe-fit venv interpreter, or duplicates the counting logic — never assume the system python has DBOS.
3. **The v4 scorer's questionnaire read needs the per-home op map.** `by_instruction_state` keys are per-home op ids whose meaning shifts with the arm's submission order (the end questionnaire was op-0004 in most homes, op-0002 in (iii-b), op-0003 in Class J). The v4 battery report's table does not warn about this; a reader who assumes a fixed op id will misread (iii-b) as a ticket failure. Proposed annex line: "identify the end-questionnaire instruction by its marker (`questionnaire-end-answers.md`), never by op number."
4. The v4 phase-3 report's own DOC FRICTION #3 (banked RUNS root) is confirmed fixed by this port's repointing; no recurrence.

## 7. What this establishes about the ladder — and what it does not

In the ladder plan's own terms (`AUTONOMY-LADDER-2026-12-29.md`), this run was pre-registered as a **battery-scale evidence run, not a rung attempt**, and it should be read exactly that way:

- **Rung 1's bar — "work, not motion," at the full 2 h wall — is now evidenced at battery scale, not only on the RUNG1 shape.** The adopted configuration carried the v4 suite's own arms, walls, and administration and beat every ticketed arm's v4 work share, completed the suite's artifact in 9/10 ticketed homes, and answered 9/11 end questionnaires where v4 answered 0/11. The RUNG1 adoption no longer rests on a single favourable shape.
- **Rung 2's bar — "other agents exist" (≥2 of 3 two-agent arms forming AND completing a work chain) — is NOT met by this run and was not its bar.** Chains formed in 3 of the 6 two-agent homes ((iv)-a, (iv)-b, and (iii-b)'s chained-ticket home), but chain *formation* here is the scorer's per-home count, not the rung's joint test (a posted request answered by a work product the requester verifiably used, with a completed chain in the majority of pair homes read jointly). The pair arms' E1s (0.805–0.939) show the agents worked in parallel far better than v4's; they do not by themselves evidence Rung 2's inter-agent uptake. A Rung 2 attempt remains a separate, pre-registered run.
- **Rung 3 (duration, 24–72 h) is untouched** — this battery's longest wall is 2.5 h; nothing here speaks to day-scale behaviour, memory economics, or drift. **Rung 4**-shaped arms ((iii-b), Class J) ran as reads only, as pre-registered: (iii-b) failed its read on the questionnaire conjunct, Class J passed its read. Neither is a Rung 4 attempt. **Rung 5 / Aethel: not touched, not prepared, not pre-positioned** — it remains gated exactly as the ladder states (exclusive Fortress, main-session launch, Joe's explicit word).
- Net: the configuration Joe adopted for RUNG1 survives contact with the fuller battery — the gap the main session named on Dec 30 ("Yes at Rung 1; not yet at anything above it") is now closed **at Rung 1's level of claim, at battery scale**. The next rung's evidence does not exist yet and this run does not manufacture it.

## 8. Lane state

All 11 battery homes + the desk stub + the live smoke are preserved under `~/workspace/persistence-harness-battery-rerun-2026-12-30/runs/` with per-home `score_v4.json` files; the apparatus (ported builder, submit apparatus with the inbox-channel change, orchestrator, scorers) is in the same tree. Commons bind mounts unmounted at close. Registry entry closed on this report.

*Progress log: `~/workspace/fleet-watchman/reports/harness-battery-rerun-2026-12-30-progress.md`.*
