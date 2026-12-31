# Step 1 — REQUEST CONTRACT (FROZEN, Dec 27, 2026)

This contract is Step 1's first deliverable, frozen before any other Step 1 code is
built (plan §3). P0b (§7) probes exactly this shape; the gateway closes in the
configuration P0b measured. Any change to this file after the freeze is a contract
revision: it must be recorded here with a date and a reason, and P0b results do not
carry across a revision.

## 1. Endpoint

- Server: llama.cpp `llama-server`, pin **2c19244** (of record; any pin move is
  Sunday Trial B's process, not this program's).
  - **Revision, Dec 27, 2026 (successor coordinator):** the pin moved through
    exactly that process — Sunday Trial B returned ADOPT RECOMMENDED and Joe
    adopted **b13732** (commit c75707e2f5537d21e36b3df529b5b2e6f4d42a90,
    build at /home/general/llama.cpp-pinmove-2026-12-27) on Dec 27, 12:58 CT.
    Pin of record for all serves under this contract is now b13732. The request
    shape (endpoint, field set, template, stop, action format) is unchanged;
    P0b had not yet run, so no probe results carry across the revision.
- Base URL: config `server_url` (e.g. `http://127.0.0.1:PORT`, no `/v1` suffix in
  gateway mode).
- Endpoint: **`POST /completion`** — the pin's native completion endpoint, NOT
  chat-completions. The loop renders the prompt itself; the server never sees a
  `tools` key, a `messages` array, or tool-call JSON to parse. (Gate prong (b)
  asserts this by request capture across the whole test corpus.)

## 2. Request field set (complete — nothing else is sent)

| Field | Value | Notes |
|---|---|---|
| `prompt` | string | The fully rendered prompt (§3). |
| `temperature` | number | Config `temperature` (default 0.7); stepped on retry (§6). |
| `seed` | integer ≥ 0 | **Explicit on every request** (D3 fix). Base seed from config `seed` (default 20261227); retry n uses base + n. |
| `n_predict` | integer | The contract's `max_tokens`: config `max_tokens` (default 2048). Always explicit, never -1. |
| `stop` | array of strings | §4. Always present. |
| `cache_prompt` | true | The compiled context is append-stable between resets (§4 of the plan); prefix caching is the point. |
| `grammar` | string (GBNF) | **Only** when config `grammar_enabled` is true. Default false until P0b rules; §8. |

Per-field rejection behavior (pin 2c19244, recorded from the llama.cpp native API):
an unknown field is ignored by the server, so the field set above is also the
*whole* set the gateway may ever emit — a field not in this table is a contract
violation caught by the request-capture test. A malformed `grammar` returns
HTTP 400; the gateway classifies it `server_http_400`, archives the raw response,
and never retries the identical request. `seed` is always ≥ 0 (the server's -1
random mode is never used: an unseeded request is not an honest sample record).

## 3. Rendered prompt (the template)

The loop renders messages into ONE prompt string using the Qwen3 ChatML shape the
Gate-1/Aethel weights were trained with:

```
<|im_start|>system
{system}<|im_end|>
<|im_start|>user
{user}<|im_end|>
<|im_start|>assistant
```

- The system block is the compiled context's constitution segment (Step 2 owns its
  full content; in Step 1 it is: opening prompt + the ACTION FORMAT SPEC below,
  versioned `action_format: 1`).
- Conversation turns render as `user` (observations, operator content, clock) and
  `assistant` turns. **An assistant turn in the rendered history is the canonical
  fenced form of the action that was executed** (§5) — never the raw generation.
  A failed generation NEVER appears in a later request in any form
  (drop-the-failed-turn, extended to parse failures per D8).
- The final block is an open `assistant` block; the model generates into it.
- Every request's rendered bytes are hashed (SHA-256) and the hash recorded in the
  ledger `request` event, so any generation ties to the exact bytes that produced it.

## 4. Stop sequences

`stop = ["<|im_end|>"]`. The constitution instructs the model to end its turn
after its one action. Continuation hallucination (the model inventing an
observation and a further action) is handled parser-side, not by stop strings:
the gateway extracts at most one action; any further action headers in the same
generation are archived and dropped, with an observation saying so (§5).

## 5. The action format (`action_format: 1`)

One action per generation. Form:

````
```action
{"tool": "write_file", "path": "notes.md"}
```
{body — the remainder of the generation, verbatim}
````

- The header is a fenced block whose info string is `action`, containing ONE JSON
  object: `tool` (required) plus the tool's arguments **except** the body argument.
- Body-carrying tools take their body as **the remainder of the generation** after
  the header fence closes. Body arguments: `write_file.content`,
  `memory_write.content`, `append_file.content`, `patch_file` replacement text.
  The framing never asks the model to count its own output (length-prefixed bodies
  were killed in review and stay killed).
- Non-body tools put all arguments in the header JSON (e.g. `shell.command` is a
  header argument).
- Tool set (v1 confined set, unchanged reach — plan §3): `shell`, `read_file`,
  `write_file`, `memory_write`, `web_fetch`, `web_search`, `clock`, `set_alarm`,
  `archive_search`, `pause` — plus two operations of the SAME confined file-write
  capability the plan's shape limits require (no new reach, same `confine()`):
  - `append_file` {path} + body: appends the body to the file (created if absent).
  - `patch_file` {path, anchor} + body: replaces the single exact occurrence of
    `anchor` with the body; fails as a validation observation unless `anchor`
    occurs exactly once.
  - `wait` {minutes}: the legitimate no-op (plan §3). Header-only. Duration cap
    config `wait_max_minutes` (default 60). **Open Q1 settled per the plan
    default: wait time counts against the wall-clock budget** (recorded in
    config as `wait_counts_against_budget: true`).
- Qwen3 thinking blocks: text inside `<think>…</think>` is reasoning — archived
  raw, never parsed for actions, its tokens counted as the generation's own cost.
  The parser strips think blocks before action extraction.
- A generation containing the model's native `<tool_call>` shape is class
  **`native_format`**: counted with the malformed classes, NEVER executed and
  never read as `no_action`. The observation instructs the fenced format.
- A generation with no action header and no native shape is class **`no_action`**:
  recorded as its own event, given the generic mechanical observation
  ("no action found in the generation"), and it advances the episode counter
  exactly like any other turn without an executed action.
- Extra action headers after the first: archived, dropped, observation issued.

## 6. Response handling, failure classes, perturbation

Response fields read: `content`, `stopped_eos`, `stopped_word`, `stopped_limit`,
`timings` (`prompt_n`, `predicted_n`). Finish classification:

- `stopped_limit` true → class **`truncation`**. A body-carrying action whose
  generation truncated is NOT executed (a truncated body written as if whole is
  a silent corruption); a header-only action executes only if its header fence
  closed completely before the limit.
- HTTP error / unreachable / timeout → `server_error` subclasses via v1's
  `classify_model_error` (carried over).
- Parse failure (no valid header JSON, bad fence) → `parse_failure`.
- Header parses but `validate_tool_call` rejects → `validation_failure`
  (v1's validator + feedback text carry over).

**Perturbation ladder** (plan §3; Step 0 §1.4 — a retry must change the
generation's conditioning or the task shape). On any failed generation:
1. Drop the failed turn (never rendered again); raw generation archived.
2. Observation returned naming the class and the concrete problem.
3. **Format change:** the retry is requested under the degraded format
   (`action_format: 1-degraded` — the minimal spec: header-only JSON, one small
   action, explicit one-small-action instruction in the constitution segment).
4. **Context intervention before retry** when the failure followed a handover
   request OR the context is above the depth ceiling: the retry is preceded by a
   checkpoint+reset (Step 2 machinery; in Step 1's standalone form, a context
   rebuild with the archive tail trimmed and an intervention note) — never
   another append to the derailed history.
5. **Small-call shape:** the retry's body cap is halved (config
   `retry_body_cap_fraction: 0.5`).
6. **Honest new sample:** seed = base + retry_index; temperature stepped by
   config `retry_temperature_step` (0.1) per retry, capped at 1.0.

The ladder is bounded by the **episode breaker** (plan §6): consecutive turns
without a successfully executed action, counted ACROSS all failure classes
(server_error, parse_failure, validation_failure, native_format, no_action,
truncation); only an executed action closes an episode. Limit config
`episode_limit` (default 6, the v1 breaker value). At the limit the run stops
cleanly with a `circuit_breaker` terminal event. Policy rejections (Step 4's
repetition guard) do NOT advance the episode counter. Exponential backoff
between retries carries over from v1 (`error_backoff_*`).

## 7. Shape limits (loop-enforced)

- Body cap: config `body_cap_tokens` (default 1200). Until Step 2's tokenizer
  lands, enforcement is by characters: `body_cap_chars` (default 4800 ≈ 1200
  tokens at 4 chars/token, conservative); the conversion in force is recorded in
  every run's `run_start` event. An over-cap body is a validation rejection with
  an observation naming the cap and the chunking fix.
- One action per generation (§5). Response-size cap: config `max_tokens` bounds
  the generation; the raw archive stores the full text regardless.

## 8. Grammar (conditional)

If P0b's grammar-on arm meets its bar (100% syntactic adherence, no 5xx, no
shape 400s), the shipped configuration sets `grammar_enabled: true` and sends a
GBNF grammar constraining the §5 header shape on the same `/completion`
request. The gateway must work with grammar off; grammar is a strictness
upgrade, not a dependency. If the shipped configuration is grammar-off, the
Step 1 record names a pre-registered adherence floor set from P0b's
grammar-off distribution before any G1 run sheet is filed (§7 floor rule).

## 9. Config keys this contract adds

`action_format` ("1"), `seed`, `max_tokens`, `body_cap_tokens`, `body_cap_chars`,
`retry_body_cap_fraction`, `retry_temperature_step`, `episode_limit`,
`wait_max_minutes`, `wait_counts_against_budget`, `grammar_enabled`,
`grammar_file`. v1 keys carry over unchanged in meaning.
