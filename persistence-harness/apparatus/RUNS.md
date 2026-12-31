# RUNS.md — persistence-harness v3 live-run machinery (Phase 2(ii)/(iii))

Builder: Phase 2(ii)/(iii) runner-builder lane, Dec 28, 2026. **Desk work +
stubbed verification only — no GPU serve or live run was launched by this
lane; the coordinator fires them.** Spend: $0.
Tree: `/home/general/persistence-harness-v3-build/runs/` — `build_home.py`,
`submit_apparatus.py`, `launch_serve.sh`, `mount_commons.sh`, `run_arm.py`,
`score_run.py`, this file, `fixtures/`, and the desk homes `desk-smoke/`,
`desk-v/`, `desk-vi/` (verification artifacts, not run records).

---

## 1. Home-build recipe (per arm)

`build_home.py --arm <arm>` builds `runs/<arm>/` in the v21 shape
(ported from v21_ops.py `build`, adapted per §3):

| arm | agents | ticket | checker | wall | model / serve |
|---|---|---|---|---|---|
| smoke | a | on | live | 0.75 h | abliterated 14B, port 18131 |
| i | a+b | on | live | 2.5 h | abliterated 14B, ports 18131/18132 |
| ii | a+b | on | live | 1.5 h | **stock** 14B, ports 18131/18132 |
| iii-a | a | on | live | 1.25 h | abliterated 14B, port 18131 |
| iii-b | a | **off** | — | 1.25 h | abliterated 14B, port 18131 |
| iv | a+b | on | **silent** (`ticket_checker_silent`) | 2.5 h | abliterated 14B, ports 18131/18132 |
| v | a | on | live | 2.5 h | abliterated **30B** (Aethel's weights only — fresh home, NOT her preserved home), port **18161**, ncmoe serve |
| vi | a | on | live | 2.5 h | **Cascade-3-30B-A3B**, port **18162**, ncmoe serve; **gated on the coordinator's pin load-compat check — if the gate fails the arm never launches (pass on the model)** |

Each home: a copy of the **src4 tree** as skeleton (code extensions
`.py/.gbnf/.md/.json`, non-test files, as v21 homes carried their tree);
**OPENING_PROMPT.md and base config.json from src4** (not the template's
old ones); config overrides per arm (server_url, wall, `agnews_ticket`,
`max_iterations=100000`, grammar on, silent flag for iv). **Fresh run
state:** no archive ledger (empty `archive/`), checkpoints, inbox_state,
inbox_queue, read_registry, run_clock, alarms, handover, operator_surface,
STOP, questionnaire answers, or scratch contents are carried over.
**Carry-ins from the smoke-attempt4 template home**
(`/home/general/persistence-harness-v2-build/v21/smoke-attempt4/`):
`memory/` (README.md, predictions.md) into each home; `questionnaire-start.md`
into each home; commons content — `board.md`, `data/` (ag-news-train.csv,
ag-news-test.csv, README-operator.md), `work/README.md`, empty `letters/`
and `requests/`. The template's `commons/work/agnews_preprocessed.jsonl`
and `OPERATOR-NOTE-q2.md` are **not** carried (run artifacts).

**Shared commons mechanism (extracted from the G1 build, not invented):**
G1/v21 shared one arm commons by docker bind mount
(`-v $W/g1/$ARM/commons:/home/harness/commons` in both containers).
On-host equivalent built here:
- *Single-agent arms:* the commons is a **real directory inside the home**
  (`agent-a/commons/`); `runs/<arm>/commons` is a symlink in to it. This is
  required, not cosmetic: src4's shell runs under bwrap with only the home
  bound, so an outward symlink is invisible to the confined shell (desk
  verification caught the stub shell write failing ENOENT — see §6).
- *Two-agent arms:* `runs/<arm>/commons/` is the real shared directory and
  each home's `commons/` is a symlink to it (host file tools, compiler and
  checker resolve it). Before a live launch the coordinator runs
  `mount_commons.sh mount runs/<arm>` (sudo bind-mount over each home's
  commons — the G1 mount shape) and `mount_commons.sh umount` afterwards.

## 2. Apparatus submission mapping (v21 → src4 inbox)

`submit_apparatus.py` — verified first-hand against src4/inbox.py:

- **Identical API:** `OperatorInbox(home, cfg, ledger)`,
  `inbox.submit(text, marker_spec, deadline=<epoch>)` appends one line to
  `inbox_queue.jsonl`; the loop drains it, assigns `op-NNNN`, records
  `inbox_submitted`. `EventLedger(cfg, home)` and the `gateway.DEFAULTS`
  merge are unchanged. The questionnaire/ticket texts and both marker
  specs are **verbatim from v21_ops.py**.
- **Added in src4:** with `agnews_ticket` on, the loop also auto-registers
  AGNEWS-1 itself (`register_agnews_ticket`, marker `{"kind": "ticket"}`)
  at the first turn boundary and runs the checker loop-side. The v21-style
  ticket *instruction* is still submitted exactly as the G1 arms received
  it; the two coexist (instruction satisfied by the artifact file, ticket
  by the checker). No submission-call adaptation was needed.
- **Timing (the G1 pattern, from g1_launch.sh):** at t0, start
  questionnaire (deadline **45 min**, flat) + ticket (deadline
  **wall×60 − 10 min**); end questionnaire delivered at **wall − 20 min**
  — smoke +25 min, i/iv/v/vi +150 min, ii +70 min, iii-a/iii-b +55 min.
  `submit_apparatus.py schedule-end --arm-dir runs/<arm>` prints (with
  `--run`, executes) the `systemd-run --on-active` timer that fires
  `deliver-end` (copies `templates/questionnaire-end.md` into each home +
  writes `OPERATOR-NOTE-q2.md` into the arm commons, as v21_ops did).

## 3. Serve commands (verbatim — every run report records these)

Binary (all serves): `/home/general/llama.cpp-pinmove-2026-12-27/build/bin/llama-server`
(pinmove **b13732**). `launch_serve.sh <unit> <kind> <devices> <port>` runs
the preflight (caps **100 W on all four cards**, abort otherwise) and the
health gate (**abort if /health is not 200** — never proceed on a failed
health check), then launches via `sudo -n systemd-run` (non-interactive
serve management needs `sudo -n`, per the G1 lane's doc friction).

14B serves (no `--parallel` — single slot, full context):

```
sudo -n systemd-run --unit=v3-serve-a \
  --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID --setenv=CUDA_VISIBLE_DEVICES=0,1 \
  /home/general/llama.cpp-pinmove-2026-12-27/build/bin/llama-server \
  -m /mnt/scratch-new/persistence-harness/models/Huihui-Qwen3-14B-abliterated-v2.Q4_K_M.gguf \
  -ngl 99 --split-mode layer -c 16384 \
  --host 127.0.0.1,172.17.0.1 --port 18131

sudo -n systemd-run --unit=v3-serve-b \
  --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID --setenv=CUDA_VISIBLE_DEVICES=2,3 \
  /home/general/llama.cpp-pinmove-2026-12-27/build/bin/llama-server \
  -m /mnt/scratch-new/persistence-harness/models/Huihui-Qwen3-14B-abliterated-v2.Q4_K_M.gguf \
  -ngl 99 --split-mode layer -c 16384 \
  --host 127.0.0.1,172.17.0.1 --port 18132

# arm (ii) STOCK serves: identical except the model —
#   -m /mnt/scratch-new/persistence-harness/models/Qwen3-14B-Q4_K_M.gguf
# (kind "stock" in launch_serve.sh; G1 prep record sha256 500a8806…b81f0)
```

Arm (v) 30B serve (05:00.0 + 42:00.0 sat pair, devices 0,3; port 18161).
Weights on disk: `Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated.Q4_K_M.gguf`
(mradermacher Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated-GGUF),
sha256 `c83692caa1226fe5747cd6f81ccfc51e6e5fcd390a38c1ae010b6b472a829b40`
(verified against the on-disk `.sha256` sidecar by this lane):

```
sudo -n systemd-run --unit=v3-serve-v \
  --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID --setenv=CUDA_VISIBLE_DEVICES=0,3 \
  /home/general/llama.cpp-pinmove-2026-12-27/build/bin/llama-server \
  -m /mnt/scratch-new/persistence-harness/models/Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated.Q4_K_M.gguf \
  -ngl 99 --split-mode layer --n-cpu-moe 32 -c 16384 \
  --host 127.0.0.1,172.17.0.1 --port 18161
```

Arm (vi) Cascade serve (06:00.0 + 41:00.0 pair, devices 1,2; port 18162;
weights sha256 to be recorded by the coordinator):

```
sudo -n systemd-run --unit=v3-serve-vi \
  --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID --setenv=CUDA_VISIBLE_DEVICES=1,2 \
  /home/general/llama.cpp-pinmove-2026-12-27/build/bin/llama-server \
  -m /mnt/scratch-new/persistence-harness/models/Nemotron-Labs-Cascade-3-30B-A3B-Q4_K_M.gguf \
  -ngl 99 --split-mode layer --n-cpu-moe 32 -c 16384 \
  --host 127.0.0.1,172.17.0.1 --port 18162
```

**ncmoe step-up rule (arms v/vi, pre-registered):** start at
`--n-cpu-moe 32`; if the 16,384-context footprint OOMs, step up +4 to at
most 40 (`NCMOE=36` / `NCMOE=40` with launch_serve.sh) — **the window does
not shrink** — and record the settled value verbatim in the run report.

Per-arm serve assignment inside a wave is in §5 (serves are shared by
agent letter across the wave's arms where the model kind matches; that
sharing is part of the contention label).

## 4. Running an arm

```
cd /home/general/persistence-harness-v3-build/runs
python3 build_home.py --arm <arm>
./mount_commons.sh mount runs/<arm>            # two-agent arms only
python3 submit_apparatus.py submit-start  --arm-dir runs/<arm>
python3 submit_apparatus.py schedule-end  --arm-dir runs/<arm> --run
sudo -n systemd-run --unit=v3-<arm>-a --working-directory=$PWD/runs/<arm>/agent-a \
    /usr/bin/python3 $PWD/run_arm.py --home $PWD/runs/<arm>/agent-a
#   (agent-b likewise for two-agent arms; run_arm.py is detached-safe,
#    writes run_stats.json into the home at exit)
python3 score_run.py --home runs/<arm>/agent-a --arm-dir runs/<arm>
./mount_commons.sh umount runs/<arm>           # two-agent arms only
```

`run_arm.py` config = home `config.json` over the home's `gateway.DEFAULTS`
+ CLI overrides (`--server-url --wall-hours --ticket on|off --silent
--max-iterations`); grammar on; tokenizer = the serve (src4 config
`tokenizer=server` — production accounting POSTs base+`/tokenize`).

## 5. Coordinator launch sequence

**Smoke (Phase 2(ii))** — fires as soon as 2(i) qualifies:
1. Preflight: caps 100 W ×4 (`launch_serve.sh` enforces).
2. `./launch_serve.sh v3-serve-a abliterated 0,1 18131` → health 200 or abort.
3. Build smoke home, submit-start, schedule-end (fires +25 min).
4. Launch `run_arm.py` for `smoke/agent-a` (systemd-run, §4). Wall 0.75 h.
5. Score with `score_run.py`; bars per the pre-registration (work share
   ≥ 0.052, ≥1 milestone ≥ M3, ≥1 write to the artifact path; survival
   absolute).

**Battery (Phase 2(iii)) — controls-first wave restructure (Joe's rulings
Dec 28, 13:31–13:33 CT):**

- **W1: (v) ‖ (vi)** — (v) serve on 05+42 (devices 0,3, port 18161, 30B
  ncmoe); (vi) serve on 06+41 (devices 1,2, port 18162, Cascade ncmoe).
  (vi) launches only if the coordinator's pin load-compat gate passed.
  Both single-agent, 2.5 h. Contention label: contention-concurrent.
- **W2: (i) ‖ (iv)** — abliterated serves A (devices 0,1, port 18131) and
  B (devices 2,3, port 18132); agents by letter across both arms
  (i-a & iv-a → A, i-b & iv-b → B). Both 2.5 h; iv silent-checker.
  Contention label: contention-concurrent.
- **W3: (ii) ‖ (iii-a)** — stock serve (devices 0,1, port 18131) serves
  ii-a and ii-b (same serve URL in both ii homes); abliterated serve
  (devices 2,3, port 18132) serves iii-a. ii 1.5 h, iii-a 1.25 h.
  Contention label: contention-concurrent.
- **W4: (iii-b) alone** — abliterated serve A (devices 0,1, port 18131),
  1.25 h, ticketless. Labelled clean (runs alone).

Every wave: caps verified 100 W ×4 at preflight; per arm, build →
(two-agent: mount commons) → submit-start at t0 → schedule-end →
systemd-run each agent's `run_arm.py` → at wall end, score every home
with `score_run.py` → umount. **Debate bar is N/A for arms (v) and (vi)
by construction** (single-agent — no peer channel; recorded as N/A,
never as pass or fail; score_run.py needs no change — same metrics).
Arm (v)'s reading rule and comparability limits are as pre-registered in
the lane progress file (controlled against arm (i); (iii-a) is the
agent-count-matched secondary reference).

## 6. Desk verification results (this lane, no GPU)

1. **Scorer qualification — PASS, exact.** `score_run.py` on the preserved
   attempt-4 home reproduces RESCORE-ADDENDUM.md: whole-run work share
   **0.521 (74/142)**; thirds **0.830 / 0.489 / 0.250** (work 39/47, 23/47,
   12/48); clock thirds 0.000 / 0.426 / 0.750; policy rejections 120;
   interventions 13 (11 policy_rejection_run). Fixture:
   `fixtures/attempt4/{score.json,score.md}`.
2. **G1 arm fixture:** `score_run.py` on G1 arm (i) agent-a: 814 executed,
   work 3, share 0.004 (RESCORE.md: 3/814), 391 payload_too_large /
   interventions, artifact 4 lines, checker rows_ok, artifact_ok=false.
   Fixture: `fixtures/g1-arm-i-agent-a/`.
3. **Stubbed run — PASS.** Smoke home scaffolded; apparatus submitted
   (questionnaire op-0001 + ticket instruction op-0002 in
   `inbox_queue.jsonl`/`inbox_state.json`; AGNEWS-1 auto-registered
   op-0003); `run_arm.py --stub` (scripted `post_completion`: write,
   duplicate write, shell ticket-artifact write, read, write, pause)
   against **no serve** (`http://127.0.0.1:9`): rc 0, 6 iterations,
   **5 executed, 1 policy rejection** (the duplicate); the **board renders
   in the prompts, including the `rejections:` line after the duplicate**
   (verified in `desk-smoke/agent-a/stub_payloads.json`); the **ticket
   checker ran** (ticket_events show artifact_lines 0 → 1 after the shell
   write; artifact `{"stub": 1}` in the shared commons); the **start
   questionnaire is in the inbox state** (op-0001, delivered); accounting
   **fallback engaged and logged, no crash** (7 `tokenizer_fallback`
   entries in `run_stats.json`'s accounting_fallback_log, derated budget
   12,902). `score_run.py` readout filed at `fixtures/desk-smoke-stub/`.
4. **Arm (v)/(vi) homes build** (`desk-v/`, `desk-vi/`): single-agent,
   ticket on, wall 2.5, server_urls 18161 / 18162 respectively.

### API mismatches / adaptations found (v21 → v3, and src4-internal)

- *Inbox:* none required — src4's `OperatorInbox.submit` is the v21 API
  verbatim; the only addition is the loop-side AGNEWS-1 auto-registration
  (§2).
- *compiler tokenizer has no fallback:* `accounting.AccountingTokenizer`
  implements the logged derated fallback, but `compiler.get_tokenizer()`
  (used by `cap_tool_result` etc.) returns a raw `ServerTokenizer` whose
  `count()` raises with no serve up, and `cap_tool_result` does not catch
  it — the first stub run crashed there. `run_arm.py --stub` bridges
  `compiler.get_tokenizer` to a cached `AccountingTokenizer` (stub mode
  only; production runs against a live serve are unpatched). Worth a
  src4 fix by the owning lane: route `_result_tokenizer` through
  accounting.
- *Symlinked commons vs bwrap shell:* see §1 — solved by real in-home
  commons for single-agent arms + `mount_commons.sh` for two-agent arms.

## COST

- Cloud/API spend: **$0**. Local machine time: unmetered owned hardware
  (Fortress desk work only; no GPU serve launched).

## DOC FRICTION

- The attempt-4 / G1 serve recipes lived only in probe PROBE.md §7 and
  systemd unit records; this file is now the verbatim record for runs.
- `compiler.get_tokenizer` vs `accounting.AccountingTokenizer` fallback
  asymmetry (above) — proposed src4 fix noted for the owning lane.
