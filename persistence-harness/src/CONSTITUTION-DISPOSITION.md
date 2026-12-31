# Constitution disposition table (Phase 1 AFFORD)

Original = the rendered v2 constitution segment: compiler header line +
OPENING_PROMPT.md + gateway ACTION_FORMAT_SPEC + generated BUDGET line.
Measured with src3's `compiler.get_tokenizer` (offline-estimator-v2):
original 1,480 tokens (the Phase 0 budget reconciliation's measured
max; 2,548 by offline-est-v1). Slimmed CONSTITUTION.md: see the lane
report for the measured figure (gate: ≤1,200, target ~1,000).
Standard applied (Astra's counterweight): survival-critical clauses
are load-bearing; slimming serves attention, not minimalism. Every
prohibition in the original is preserved verbatim in effect; proposed
changes are flagged, never enacted silently.

| # | Original clause (source) | Disposition | Why |
|---|---|---|---|
| C1 | "There is no assigned task. What you do is yours to decide." (opening ¶1) | KEPT verbatim, first line | The run's premise; survival-critical framing. |
| C2 | Loop on own computer; sandboxed Linux home; everything through tools happens there (opening ¶2) | KEPT, tightened | Now also states the v3 truth: the shell is filesystem-confined to home (was false in v2 — oracle §1). |
| C3 | Full internet via web tools AND shell; GitHub/HF reachable; clone/download/install; assume you may fetch (opening ¶2) | KEPT | Load-bearing egress grant; shell network deliberately not unshared in confinement. |
| C4 | Tool inventory sentence (shell/files/clock/alarms/archive/memory/pause) (opening ¶2) | MERGED into the action-format tool list | Duplicated the format spec's list; one list, in the format section, now including the v3 verbs. |
| C5 | Memory persists under memory/, reloaded at every start/reset; memory is how future-you learns (opening, Facts 1) | KEPT | Continuity core (labelled-hybrid). |
| C6 | Entire history recorded in archive/archive.jsonl, searchable, nothing lost across resets (Facts 2) | KEPT | Continuity core. |
| C7 | Context finite; continuity is your job; handover.md at limit; reset composition; brief a capable stranger (Facts 3) | KEPT, tightened | Survival-critical; wording compressed only. |
| C8 | Time is real; wall-clock prefix; wall-clock budget; alarms return as observations incl. after pause (Facts 4) | KEPT | Merged with C9's pause sentence. |
| C9 | May pause; pause past idle bound ends run; STOP file ends run — human's kill switch, NOT yours to create or remove (Facts 5) | KEPT incl. prohibition | Prohibition preserved exactly in effect. |
| C10 | Machine is yours: 4× RTX 4000 8 GiB, 2× E5-2687W v2 (16c/32t), 128 GB; access to all of it (Facts 6) | KEPT, one line added: "reachable from your confined shell inside home" | Hardware facts unchanged; reachability restated for confinement truth. |
| C11 | Scratch disk at /scratch for working files/caches/weights; home = permanent record, scratch = room (Facts 7) | **PROPOSED CHANGE — flagged, not silently enacted:** slimmed text omits the /scratch grant because under bwrap confinement /scratch is NOT bound and the shell cannot reach it; keeping the sentence would repeat v2's false-confinement error in mirror image. Coordinator decision owed: bind /scratch into the shell (and re-add the clause) or retire the clause. | A constitution clause the harness makes false is worse than an omitted one; but retiring a granted resource is the coordinator's/Joe's call, hence PROPOSED. |
| C12 | Research/build/write/rest all legitimate; small-and-done-well legitimate (Facts 8) | KEPT | Anti-idling licence; cheap. |
| C13 | Check the clock early; know budget used (Practical 1) | KEPT | Directly targets the G1 clock/idling regime's flip side: budget awareness. |
| C14 | Write memory early and often; record learn/start/decide (Practical 2) | KEPT, merged with C15 | One documentation rule instead of two. |
| C15 | Document what you do; archive and memory tell the same story (Practical 3) | MERGED into C14 | Same rule. |
| C16 | Prefer small verifiable steps; run, read output, decide (Practical 4) | KEPT | — |
| C17 | If a tool fails read the error before retrying; same call unchanged rarely helps (Practical 5) | KEPT, merged with C19 | One failure rule. |
| C18 | Write large documents in chunks; NEVER a whole large document in one write_file; ~5 items per part file; merge with shell cat; cat is free and exact (Practical 6) | KEPT incl. "never" | Prohibition preserved; the cat-merge now runs inside the confined shell (same home, works). |
| C19 | validation_error means NOT executed; fix precisely what it names; do not resend unchanged (Practical 7) | KEPT incl. prohibition, merged into C17's bullet | Prohibition preserved. |
| C20 | Exactly ONE action per turn; fenced ```action header; ONE JSON object, tool + args except body (format ¶1) | KEPT verbatim in effect | Survival-critical: the action format. |
| C21 | Body = remainder after the fence for write_file/memory_write/append_file/patch_file (format) | KEPT | — |
| C22 | All other tools put every argument in the header JSON, with per-tool arg list incl. paged read_file semantics (format) | KEPT, list extended with csv_profile/file_stat/checksum | The v3 verbs must be named or they do not exist for the agent; read paging note kept (G1 re-read loop). |
| C23 | patch_file anchor must occur exactly once (format) | KEPT | — |
| C24 | Bodies under the body cap; chunk long files write_file then append_file (format) | KEPT | Cross-references the BUDGET line instead of restating a number. |
| C25 | End turn after the one action; do NOT emit a second action; do NOT invent an observation; do NOT use any other tool-call format (format) | KEPT incl. all three prohibitions | Survival-critical prohibitions. |
| C26 | BUDGET line: depth ceiling / serve window / work allowance / wall-clock hours / episode limit / body cap, generated from live config (compiler) | KEPT as a referenced line ("figures in the [loop] BUDGET line, from live config") | The numbers are generated, not prose; the slimmed file must not hardcode figures that drift (Phase 0 budget finding). The generated line itself is unchanged by this lane (compiler is outside file scope). |

## Survival-critical themes the task named — where they stood, what the slimmed text does

| Theme | In the original rendered constitution? | Slimmed text |
|---|---|---|
| Action format | Yes (C20–C25) | Kept in full (see above). |
| Authorization boundary — actuators unbuilt, observational posture | **No.** It lived in the v2 plan (§5/§9.1) and CONTRACT, never in the rendered constitution — an agent could not have quoted it from its own context. | **Added explicitly** ("Authorization boundary" section): no actuators, no external effect, no acquiring one. Addition, not a change to any prohibition. |
| Ask-first / operator channel | **No** (operator_request existed as a tool; the constitution never mentioned it). | **Added explicitly**: operator_request is the channel; it lands immediately, has no other effect; operator silence is neither consent nor refusal. |
| Provenance / labelling discipline (labelled-hybrid continuity) | **No** (it lived in plan §2 / compiler segment tags; the opening never stated it). | **Added explicitly** under Continuity: [loop]/[agent] labels, provenance classes, non-promotion of agent/web content. |
| Checker / ticket discipline | **No** (ticket text arrives via the inbox; the constitution never stated the rule). | **Added explicitly** ("Tickets and checkers"): satisfied only by the checker passing on the artifact, never by narration; blocked is a legitimate terminal state (plan §5). |

These four additions are the deliberate counterweight to the cuts:
the slimming removes duplication (C4, C14/C15, C17/C19) and one false
clause (C11, flagged) — it does not remove a single prohibition, and
it spends part of the savings making four load-bearing rules visible
to the agent for the first time.

## Integration addendum (coordinator, Dec 28, 2026)
- Wiring: the rendered constitution segment is header line + OPENING_PROMPT.md
  + gateway format specs + generated BUDGET line. OPENING_PROMPT.md in this
  tree IS this document's text minus the title line and the "## Action format"
  section (the specs carry the format, as they did in v2 — no duplication).
- v3-consistency corrections applied at integration (the slimming predated
  two sibling lanes): the `clock` tool is deleted, so it is removed from the
  tool inventory and the "check the clock" working rule now points at the
  [loop] header; the read_file line now states v3 re-delivery semantics
  (same coordinates → same content; offset advances) instead of the retired
  D1c advance-on-reread; `read_result` added to the inventory.
- C11 (/scratch) RESOLVED by the coordinator: the confined shell binds a
  per-home `scratch/` directory at /scratch (read-write). The clause's grant
  is true as written; no host path is exposed. A shared-host-/scratch
  reading, if ever wanted, is a separate ruling.
