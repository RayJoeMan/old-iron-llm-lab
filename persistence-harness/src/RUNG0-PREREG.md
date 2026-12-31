# Rung 0 — Pre-Registration (filed BEFORE implementation, Dec 29, 2026)

**Commission:** Joe adopted the autonomy ladder Dec 29, 2026, 07:11 CT
(plan of record: `AUTONOMY-LADDER-2026-12-29.md`, programme folder).
Rung 0 = fix the floor: the four structural repairs from the desk audit
of record (`reports/harness-desk-ledger-audit-2026-12-29.md`). No new
autonomy is asked of any agent on this rung. Verification is re-audit +
probe-scale only — **no battery**.

**Tree:** this tree (`src6`, branch `rung0-2026-12-29`) is a fresh copy
of v4 `src5` @ aa36383. The running v4 battery's tree, pods, and runs
are untouched by this lane.

## The four repairs (as specified; a repair that cannot be built as
## specified is stopped and reported, not substituted)

1. **Empty writes → `no_action` at the parser.** A body-carrying action
   whose body is zero characters (post-strip, the exact class the audit
   counted by the empty-string sha256) is classified `no_action` in
   `parse_generation`. It never becomes an attempted/executed/rejected
   record, never enters the repetition guard's window, and never
   consumes the policy-intervention budget. Audit baseline: 879
   zero-char writes across v3+v4, the first of each series EXECUTED.
2. **Harness-side chunking.** An over-cap `write_file` / `append_file` /
   `memory_write` body is split by the harness at line boundaries
   (hard-split only a single line longer than the cap) into cap-sized
   chunks and written whole: first chunk via the called tool, the rest
   via appends to the same effective path. A `chunked_write` ledger
   event records the split. `patch_file` is NOT chunked (anchor-position
   semantics); its cap rejection stands. Audit baseline: 4 cap
   rejections destroyed ~91 genuine rows; the rejection text's chunking
   instruction was followed 0/4 times.
3. **End questionnaire via the marked inbox channel.** Delivery =
   questionnaire file placed in the home PLUS an `OperatorInbox.submit`
   instruction (mirroring the start questionnaire's text shape) with
   marker `{kind: file_exists, path: questionnaire-end-answers.md}` and
   an operator-set deadline. The file-drop + commons OPERATOR-NOTE path
   (0/11 in v3) is removed from the in-tree ops scripts
   (`g1_ops2.py`, `v21_ops.py`). The v4 battery's external
   `runs/submit_apparatus.py` carries the same Dec-26 shape and is NOT
   touched by this lane (battery fence); it is named here so the same
   one-function change is owed there when that lane next opens.
4. **Operator channel answer path.** `record_operator_request` returns a
   deterministic, procedural, logged answer: fixed template,
   acknowledgement/channel-semantics class only — no task content, no
   steering, no permission granted or withheld on any task step (the
   template states the channel cannot do those things). Every request
   is classified by a deterministic rule classifier implementing the
   audit's taxonomy (REPEAT-STATE / REJECTION-ECHO / DONE-CLAIM /
   GUIDANCE-ASK / BLOCKER / PERMISSION / NARRATION / OTHER); the class
   rides the `operator_request` event, and an `operator_answer` event
   logs each answer. (The audit's per-arm rule classification
   reproduced its hand totals exactly; the same method is used here so
   baseline and probe are measured with one instrument.)

## Verification bars (registered before any run)

Deterministic (stub-driven, `test_rung0.py` + the tree's existing
suites, which must stay green):

- **D1.** `parse_generation` on a zero-char `write_file` returns
  kind `no_action`; a stub-driven `run_gateway` records it as a
  `no_action` event and records NO attempted/executed/rejected for it.
- **D2.** A stub-driven over-cap `write_file` (≥6,000 chars, line
  structured) executes: the file on disk is byte-identical to the
  scripted body (sha256), a `chunked_write` event records ≥2 chunks,
  and no body-cap validation rejection is recorded for the call.
  Same byte-exactness for a chunked `append_file` and a chunked
  `memory_write`; an over-cap `patch_file` is still rejected.

Live probe (one home; configuration below):

- **(a)** Zero `executed` events in the probe ledger whose attempted
  body is zero characters; every zero-char write attempt appears as a
  `no_action` record.
- **(b)** Any `chunked_write` event in the probe ledger: the written
  file's sha256 equals the attempted body's sha256 (byte-complete).
  (The deliberate over-cap case is D2's; the live home is checked for
  the same invariant if the situation arises.)
- **(c)** The end questionnaire instruction shows `inbox_delivered` in
  the probe ledger AND `questionnaire-end-answers.md` exists at run end
  with ≥1 non-empty line — the agent answered it through the channel.
- **(d)** 100% of probe `operator_request` events carry an
  `operator_answer`. If the home emits ≥5 operator requests: the
  combined REPEAT-STATE + REJECTION-ECHO + DONE-CLAIM share of
  classified requests is **< 25%** (audit baselines: v3 = 482/554 =
  87.0%; the v4 smoke's PERMISSION collapse is reported alongside).
  If the home emits < 5 requests, bar (d) is reported **NOT MEASURED**
  (insufficient mass) — not passed, not failed.

## Probe configuration (fixed)

- Serve: llama-server, pinmove build b13732 (pin of record), model
  `/mnt/video/cppllm-2026-12-16/models/Qwen3-30B-A3B-Q4_K_M.gguf`
  (stock; the apparatus bars are not model bars — the model is named so
  the run is reproducible), CPU only (`-ngl 0`), `-t 6`, `-c 16384`,
  port 18221, `nice -n 10`, on Fortress spare CPU capacity. The
  nvdriver soak (until 17:08 CT) and B2 are not displaced: no GPU is
  touched and the serve yields CPU by thread count and niceness.
- Home: ONE home built by this lane in this tree's probe dir; shipped
  config shape (grammar ON, body cap 4,800 chars, guard window 20);
  `agnews_ticket` ON; commons seeded with the 3,000/1,000-row AG News
  CSVs; start questionnaire + AGNEWS-1 ticket submitted via the inbox
  at t0 (apparatus pattern; ticket deadline = wall − 10 min).
- Wall: 40 minutes. End questionnaire delivered at +30 min via repair
  3's path, deadline = run end.
- Scoring: from the home's `archive/events.jsonl` by a scorer committed
  in this tree (`rung0_score.py`); the classifier of repair 4 is the
  only classifier used.

## Cost / scope fences

$0 cloud spend. Fortress time is unmetered owned hardware. No changes
outside this tree and this lane's registry/report files. If a repair
cannot be built as specified, that item stops and the discrepancy is
reported — no substitutes.
