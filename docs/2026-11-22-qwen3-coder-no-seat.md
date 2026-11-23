# Qwen3-Coder-30B-A3B: production pace, no seat — and a repair loop that hands its own answer back

- **Date:** 2026-11-22 (measured)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  all scored runs on a pinned per-socket CPU cell (numactl
  node 1, 20 threads, the cell rule), fleet-stock llama.cpp
  build 2c19244, under live production load (disclosed below)
- **Source record:** Qwen3-Coder tryout report + repair-loop
  retest report, 2026-11-22 (`qwen3-coder-tryout-2026-11-22.md`,
  `qwen3-coder-repair-retest-2026-11-22.md`). Filed in `docs/` as a completed test record (no F-number), per the placement recommendation in the round's cover memo, certified with the round.

## Question

The fleet's local coder seat is empty. Does
Qwen3-Coder-30B-A3B-Instruct (Q4_K_M GGUF, 18.56 GB,
30.5B total / ~3.3B active, non-thinking) earn it — first
single-shot under the fleet tryout protocol, then, because
its speed argues for iteration, in a test-feedback repair
loop?

## Method

Identical protocol for comparability: chat path, temp 0.3,
seed 42, uncached; the fleet's 6-task coding battery with
hidden tests, scored by execution (harness validated first:
reference answers score 6/6; the previous challenger's
surviving answers reproduce its score exactly). Pre-stated
bars, single-shot: complete 6/6, pass ≥5/6 (frontier
reference 6/6), finish the long-form instrument with no
decode collapse. Repair retest: round 0 fresh under the
same protocol; up to 3 repair rounds per failing task, each
fed the task + the runner's printed output + the model's
own previous attempt (hidden test sources never shown);
bar ≥5/6 after repairs. One disclosed mid-run amendment:
repair-round seeds varied (42+round) after the fixed-seed
run provably reached a fixed point — the amendment changed
no outcome and both runs are preserved.

## Measured result

**Single-shot.** 6/6 completed in a combined ~3.0 minutes —
the completion problem that killed the previous challenger
(a long-reasoning model that collapsed past ~1,500 tokens)
is simply absent: the long-form instrument finished in
65 s, and an engineered 5,174-token generation showed **no
monotonic decay** (windowed rates oscillate with box
contention; the window inside the predecessor's collapse
zone was the fastest of the run). But hidden-test passes:
**2/6** (the honest range is 2–3 of 6 — one task flipped
FAIL → PASS between the two runs' round 0s under identical
prompt/temp/seed; sampling at temp 0.3 on this stack is not
perfectly reproducible under production contention). The
failures are edge-case semantics, verified by reading the
raw outputs: a locale-string date round-trip that breaks
the DST cases, a parser that omits missing keys the spec
wants present as `None`, a SQL fan-out that inflates
aggregates. On the fleet classification instrument the same
model scored **30/30 exact**, tying the predecessor and
ahead of qwen3:8b's 24/30 — it is not a weak model; it is a
fast, fluent one that is wrong on exactly the details
hidden tests exist to catch.

**Repair loop.** 15 generations + 16 suite runs in 309 s
total — iteration is nearly free. Conversions: **0 of 3**
failing tasks in 9 repair rounds. Final score 3/6 (all
passes at round 0). The mechanism is the result: given its
previous attempt plus the runner output, the model
predominantly **hands its previous attempt back** — one
task returned a byte-identical file in all 4 generations
(identical 14 failures every round); a second made one
genuine revision (failures 3 → 1) and then re-emitted that
revision unchanged twice; the third oscillated A/B/A/B
between two half-fixes, each repairing one fan-out and
leaving the other. No revision contained hardcoded test
inputs or expected values — every attempt was honest
logic; it just wasn't *new* logic.

**Placement notes.** The Mint leg of the single-shot
tryout is recorded as a box-state result, not a model
signal: the GGUF was placed on the Mint's spinning Vault
drive (a coordinator placement choice), prompt processing
crawled at ~0.3 tok/s on mmap page faults, and the leg was
closed unmeasured. The stock fleet llama.cpp build loads
the model natively (`qwen3moe` in the Nov 5 build) — no
fork, no vendor prebuilt. Fortress GPU placement was not
run: all four cards carried production serves at every
check, and the leg was declined rather than forced.

## Verdict

**NO SEAT — in either configuration.** Single-shot
correctness is not at the bar, and the repair loop's
premise — that feedback produces revisions — fails on this
battery: 0 conversions in 9 rounds, re-emission in 7 of
them. What the model *is*: the first local candidate that
runs the coder workload at production pace (roughly
30–60× faster per task than the previous challenger, on
the stock runtime, with perfect completion). If the seat
is pursued further, the evidence points away from
same-model self-repair and toward pairing its draft speed
with a *different* model's feedback — a configuration this
battery did not test, and which the record names as such.
