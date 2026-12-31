# Persistence-Harness

A minimal, self-contained, stdlib-only Python agent loop for an open-ended
autonomy run. It drives a local llama.cpp server (or any OpenAI-compatible
`/v1/chat/completions` endpoint) with a "no assigned task" opening prompt,
and gives the model a shell, files, the web, a clock, alarms, permanent
memory, and a fully recorded, searchable history.

## Architecture

- **`loop.py`** — everything: config loading, context building, the model
  call, tool schemas + executors, archiving, alarms, continuity/reset,
  pause/idle handling, run control, and statistics (`--stats`).
- **Context** per start/reset = system message built from
  `OPENING_PROMPT.md` + all `memory/*.md` files + `handover.md` (if present),
  followed by the tail of the archive (last `archive_tail_records` records)
  as context messages. During a run, the conversation grows in memory;
  every model turn is additionally prefixed with a user message of the form
  `[Wall clock: 2026-12-23 21:52:00 America/Chicago]`.
- **Archive** — *everything* is appended to `archive/archive.jsonl` as one
  JSON object per line with an ISO timestamp (`ts`): `assistant_text`,
  `tool_call`, `tool_result`, `system_event` (run start/end, turn clock,
  model errors, pauses, alarm observations), `alarm`, and `context_reset`
  records.
- **Tools** (function-calling; all file tools confined to the harness home,
  shell runs with the harness home as cwd):
  `shell` (bash, timeout, truncated output), `read_file`, `write_file`,
  `web_fetch` (urllib, HTML stripped, truncated), `web_search`
  (DuckDuckGo HTML endpoint, `search_url` configurable, returns an error
  string instead of failing the turn), `clock`, `set_alarm`
  (`alarms.json`; checked every iteration, fired alarms are injected as
  observations), `archive_search` (SQLite FTS5 index over the archive,
  rebuilt/refreshed on each query at `archive/index.sqlite`),
  `memory_write` (writes under `memory/`), `pause` (sleep N minutes).
- **Continuity** — context size is approximated as ~4 chars/token. At
  `context_threshold_tokens` (default 200,000) the loop asks the model to
  write `handover.md`, executes that turn, logs a `context_reset` record,
  and rebuilds context from opening prompt + memory + handover + archive
  tail.
- **Run control** — the loop ends on: wall-clock budget expiry
  (`wall_clock_budget_hours`, default 6), `max_iterations`, a `pause`
  longer than `idle_bound_minutes` (default 60), a model/server error is
  *not* fatal (logged, retried after 5 s), or the kill switch below.

## File layout

```
loop.py            agent loop + tools + stats (--stats)
stats.py           standalone stats printer (same counts)
config.json        server URL, model, budgets, thresholds, timezone
OPENING_PROMPT.md  the opening/system prompt ("There is no assigned task…")
smoke_test.py      mock-model smoke test (no real model needed)
memory/            permanent memory files (memory_write lands here)
archive/           archive.jsonl + index.sqlite (FTS5) — created at runtime
handover.md        written by the model at a context reset (runtime)
alarms.json        pending/fired alarms (runtime)
STOP               kill switch file (runtime, human-created)
```

## How to run

```sh
# 1. start a local llama.cpp server (example; any OpenAI-compatible server works)
#    llama-server -m <model.gguf> --port 8080
# 2. point config.json's server_url/model at it, then:
python3 loop.py --config config.json

python3 loop.py --stats     # or: python3 stats.py
python3 smoke_test.py       # mock-model smoke test, see SMOKE.md
```

## Sandbox assumptions

- Intended to run on Fortress inside a sandbox container with the harness
  directory as the model's whole world: no credentials in the directory, no
  mounts of other workspace trees, network egress only as the sandbox
  allows (web tools degrade to error strings without it).
- Stdlib only (`json`, `sqlite3`, `subprocess`, `urllib`, `zoneinfo`, …) —
  nothing to pip-install.
- Confinement is at the *tool* level: file tools refuse paths escaping the
  harness home, and shell starts there — but shell is still a real shell.
  The container/sandbox is the actual security boundary; the harness is not.

## Kill switch

Create a file named `STOP` in the harness home directory. The loop checks
for it every iteration (and while paused) and exits cleanly, logging a
`stop_file` system event. Budget expiry and the idle bound are the
automatic backstops.

## Design decisions worth noting

- **Token counting is approximate** (chars/4). Good enough to trigger a
  handover with margin; it is not a billing-grade tokenizer.
- **FTS index is rebuilt on each `archive_search` call.** Simple and always
  fresh; fine at harness scale. For a multi-million-record archive, switch
  to incremental indexing.
- **One handover turn, then reset regardless.** If the model ignores the
  handover request, context still resets (the request and reset are both
  archived) — a run can never wedge itself against the context limit.
- **Clock prefix is a real archived message**, not a hidden system field,
  so the model's sense of time is itself part of the recorded history.
- **Stats** count archive records by type: assistant text, tool calls
  (total and per-tool, with shell / web searches / web fetches / memory
  writes broken out), alarms, and context resets.
