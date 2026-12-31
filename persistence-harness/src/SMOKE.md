# Smoke test — result

**Date:** 2026-12-23 (America/Chicago) · **Command:** `python3 smoke_test.py` · **Result: PASS** (exit 0)

No real model used. `smoke_test.py` starts a mock OpenAI-compatible server
on an ephemeral port that returns (1) one scripted tool call —
`shell: echo hello-persistence` — then (2) the plain text "Smoke complete.",
runs `loop.py` against it with `max_iterations=2`, and verifies the archive.

Checks (all PASS):

- loop exited 0
- mock got 2 calls
- tool_call archived (shell)
- tool result contains `hello-persistence`
- assistant text archived ("Smoke complete.")
- wall-clock prefix archived (`[Wall clock: …]`)
- `run_end` archived

Stats block printed by that run:

```
=== Run statistics ===
total_records      8
assistant_text     1
tool_calls         1
shell              1
web_searches       0
web_fetches        0
memory_writes      0
alarms             0
context_resets     0
by tool            {"shell": 1}
```

## Additional check: continuity / context reset

A second ad-hoc run with `context_threshold_tokens=1` (same mock server)
verified the reset path: the archive contained a `handover_requested`
system event followed by a `context_reset` record — **PASS**.

Note: both test runs appended their (clearly mock-labelled) records to
`archive/archive.jsonl`; the archive was reset to empty after verification
so the harness ships clean.
