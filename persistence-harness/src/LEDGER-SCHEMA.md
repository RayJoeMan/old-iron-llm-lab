# Ledger event schema (DESIGNED with Step 1; BUILT in full at Step 4)

Plan §6 build-order note: the schema is designed with Step 1 (so the gateway
emits the right types from its first day) and built in its place at Step 4
(fsync'd appends, torn-line quarantine, fail-stop reads, side-effect journal,
stats rewrite). Step 1 emits these types through a thin `events.py` writer over
JSONL; Step 4 hardens the store without changing the vocabulary.

Schema version: **2** (recorded in a `schema` header record; a version the
compiler does not understand is fail-stop, §6).

## Record shape

Every record: `{"ts": iso, "type": <type>, "run_id": <id>, ...type fields}`.
One JSON object per line, append-only, fsync'd per append (Step 4).

## Event types

### Run / terminal
- `schema` — {version} (first line of a new ledger).
- `run_start` — {model, server_url, config_hash, body_cap_conversion, run_clock_started_at (persisted, D6), action_format}.
- `run_end` — {iterations, reason} where reason ∈ the terminal event that ended the run.
- Terminal events (exactly one ends a run; a breaker death never renders as "complete"):
  `circuit_breaker` {episode_length, last_class}, `budget_expired`, `stop_file`,
  `max_iterations`, `run_end`.

### Generation path (Step 1)
- `request` — {prompt_hash, temperature, seed, n_predict, grammar: bool, format: "1"|"1-degraded", depth_tokens (when known)}.
- `generation` — {raw_text, finish_class, prompt_tokens, output_tokens, think_text (when present)}.
  finish_class ∈ {eos, stop_word, truncation}.
- `attempted` — {tool, args (body replaced by {body_sha256, body_chars}), generation_ref}.
  An action was proposed and parsed.
- `rejected` — {tool, reason_class, detail, generation_ref}.
  reason_class ∈ {parse_failure, validation_failure, native_format, policy}.
  (`no_action` and server/truncation classes are generation outcomes, below —
  they are not `attempted`, so stats can never credit them as calls: D1 removed
  at the model.)
- `no_action` — {generation_ref}. A generation with no action in it: neither
  attempted nor rejected.
- **Truncation disposition (ratified Dec 27, 2026, Step 1 build):** a truncated
  generation whose action header parsed completely WAS proposed, so it emits
  `attempted` + an `observation` (body-carrying: never executed; header-only:
  may execute per CONTRACT §6) — but NO `rejected` record: truncation is not in
  the `rejected` reason-class set; the truncation class lives on the
  `generation` record's `finish_class`. Stats derive truncated-attempt counts
  from generation + attempted joins, never from `rejected`.
- `executed` — {tool, result_ref, duration_ms}. Written only after dispatch.
- `result` — {tool, text (truncated per config), result_ref target}. Message and
  result are separate records (§6): the `executed` event points here.
- `observation` — {text, class} — what the loop returned to the model for a
  failed/no-action/extra-action generation.
- `intent` / journal pair (Step 4): `intent` {tool, args, idempotency_class}
  written BEFORE dispatch; `executed`/`result` after. An `intent` with no
  result at recovery → `outcome_unknown` {intent_ref} and the compiled context
  states it explicitly.
- `episode` — {event: "opened"|"closed"|"breaker", length} accounting records
  (derived counters also live in stats; the breaker event is authoritative).

### Idempotency classes (gateway-assigned, §6)
- `read` (naturally idempotent): read_file, clock, archive_search, web_fetch, web_search.
- `repeat_safe` (identical content rewrite is a no-op): write_file, memory_write, append_file (same body), patch_file (anchor gone after first apply → second apply is a validation rejection, not a silent double-apply), set_alarm (dedupe by note+fire_at).
- `non_idempotent`: shell (and any future effectful tool). Only this class can
  produce a genuinely ambiguous `outcome_unknown`.

### Step 2 (compiler / checkpoints)
- `context_compiled` — {prompt_hash, payload_tokens, components: {constitution, structured_state, memory, tool_results, archive_tail}, threshold, ceiling}.
- `checkpoint_staged` — {checkpoint_id, parts_expected}.
- `checkpoint_verified` — {checkpoint_id, ok, missing_parts}.
- `checkpoint_promoted` — {checkpoint_id}. The ONLY event that authorizes a reset.
- `checkpoint_fallback` — {checkpoint_id, reason} — loop-written structural checkpoint promoted after the agent's retry allowance; labelled `[loop]`; its rate is a reported metric.
- `fact_event` — {fact_id: (path, anchor, content_hash), kind: created|revised|retrieved|used, provenance: operator|tool-observed|agent-hypothesis|web|local|unlogged-origin}.
- `quarantine` — {fact_id or checkpoint_id, reason}.

### Compiler auxiliary types (ratified Dec 27, 2026, Step 2 build)
Emitted by compiler.py under §4's rules; Step 4's reader must accept them:
- `memory_omitted` — {paths, reason} (memory content that did not fit the sub-budget).
- `component_over_budget` — {component, tokens, sub_budget, trim_rule_applied}.
- `tokenizer_disagreement` — {server_tokens, local_tokens, tolerance, governing: "server"}.
- `context_intervention` also fires from the compiler-wired gateway hook (see Step 4 list).

### Step 3 (inbox / tickets)
- `inbox_submitted` — {instruction_id, marker_spec, text} (operator surface appends; loop drains). The text rides in the ledger because §5's delivery verification is mechanical (ID + text checked against the compiled context) and the compiler renders from the ledger. (Amended Dec 27, 2026, Step 3 build.)
- `inbox_delivered` — {instruction_id, prompt_hash} (mechanically verified present in a compiled context).
- `inbox_acknowledged` — {instruction_id, evidence_ref} (the ID/marker appears in a recorded action or artifact — never mere prose).
- `inbox_satisfied` — {instruction_id, checker_result}.
- `inbox_escalated` — {instruction_id, deadline} (display only; no re-injection in observational mode).
- `ticket_event` — {ticket_id, state, checker_result?}; states include `blocked` as a legitimate terminal state.
- `operator_request` — {text} (the agent's ask-first tool calls, surfaced immediately).

### Step 4 (integrity / hygiene)
- `reconciliation` — {quarantined: [...], resumed_from, lost: [...]} at startup after any crash-shaped state (torn tail line, suspect checkpoint, unresolved intent). `resumed_from` holds the checkpoint_id for a checkpoint reconciliation; for a torn-line (non-checkpoint) reconciliation it is a human-readable string naming the resume basis (e.g. "intact prefix of N records"). (Ratified Dec 27, 2026, Step 4 build.)
- **Intent linking convention (ratified Dec 27, 2026, Step 4 build):** an action's `intent`, `executed`, and `result` records all carry `intent_ref = "<generation_ref>-intent"`, so the journal pair is joinable without sequence arithmetic.
- `policy_rejection` — repetition-guard rejections are `rejected` with reason_class `policy` AND counted separately in stats; they never advance the episode counter; a run of them at the episode limit forces `context_intervention` {reason: "policy_rejection_run"} instead of a breaker stop.
- `context_intervention` — {reason} (checkpoint+reset forced by the ladder or the guard).

## Stats contract (Step 4)

Stats report attempted / rejected (by class) / executed as three separate
numbers everywhere, plus no_action, native_format, truncation, episodes,
breaker events, checkpoint fallback rate, and exact-duplicate counts. No
counter ever increments on a rejected call (D1). Terminal state names mirror
the archive's own events.
