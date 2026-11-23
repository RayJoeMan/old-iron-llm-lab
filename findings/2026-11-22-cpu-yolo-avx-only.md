# The AVX2 wall is runtime-specific: ONNX Runtime 1.32 runs YOLO11n cleanly on AVX-only Ivy Bridge (F-104)

- **Date:** 2026-11-22 (probe — see Verdict for scope)
- **Platform:** Fortress — see `platforms/fortress-provisional.md`;
  CPUs 2× Xeon E5-2660 v2 (model 62; `/proc/cpuinfo` verified
  at run time: `avx` present, `avx2` absent), native Ubuntu
- **Source record:** Fortress CPU-YOLO probe, 2026-11-22
  (fleet report `fortress-cpu-yolo-probe-2026-11-22.md`).

## Question

The fleet had already hit one hard AVX2 wall on this box
(PaddleOCR's build cannot run on AVX-only Xeons — see the
jersey-funnel finding, same round). Is that a property of
the silicon, or of each runtime's build? Specifically: does
a current ONNX Runtime execute a YOLO11n detector on these
CPUs, and at what speed?

## Method

Model: `yolo11n.onnx` (10,741,196 bytes, md5 verified
identical after transfer) — the detector the fleet's C#
spike runs, at its production shape: 640×640 letterbox
(pad 114), person class only, conf ≥ 0.25, NMS IoU 0.7.
Runtime: a fresh scratch venv with **onnxruntime 1.32.0**
(CPUExecutionProvider only), numpy, pillow, Python 3.14.4.
Frames: 30 frames at 2 fps from a 2736×1536 game video.
Placement: `numactl --cpunodebind=1 --membind=1` (the cell
rule), `nice -n 10` — node 1 chosen because the M4000
checker saturates node 0's CPUs. 25 scored frames per
thread setting after the cold first inference.

## Measured result

Session create + first inference: **success, 68.1 ms cold**
at 8 threads, output shape (1, 84, 8400) as expected.
**Stderr completely empty on every run** — no illegal
instruction, no provider fallback, no kernel warnings.

| intra-op threads | median ms/frame | mean ms/frame |
|---|---|---|
| 1 | 327.8 | 327.4 |
| 8 | **55.9** | 57.9 |
| 20 | 75.0 | 75.4 |
| 40 | 405.8 | 426.5 |

- Detection sanity: 12–16 person detections per frame on the
  first 10 wide lacrosse frames — in the same range as the
  Mint spike's own runs on the same detector (7–16/frame).
- Reference point: the Mint's C# app measured 103 ms/frame
  in its original spike and 59 ms/frame in its fixed
  end-to-end smoke. Fortress at 8 threads (55.9 ms median)
  sits at that level **with no AVX2** — and with 20+ threads
  per socket still free, the practical shape is several
  parallel 8-thread detector streams, not one wide one.
- The thread curve is the second result: 8 threads is the
  sweet spot; 20 threads (= all of node 1's logical CPUs)
  already regresses, and 40 (2× oversubscription) collapses.
  **Caveat, stated in the source:** the backlog burn was
  running throughout and node 1 hosts two GPU reader lanes,
  so the 20- and 40-thread numbers carry contention — the
  collapse at 40 is oversubscription + contention, not an
  instruction-set effect. The 1- and 8-thread numbers are
  the clean reads; an idle-box rerun would likely improve
  20 threads somewhat but not change the verdict or the
  sweet spot.
- Scope caveats from the source, kept: Python-side ORT was
  probed, not the C# binary — but the C# app uses the same
  ONNX Runtime native core, so the AVX2 question (the point
  of the probe) is answered for both. One model, one game,
  short bursts.

## Verdict

**PROBE — IT RUNS.** A current ONNX Runtime executes
YOLO11n on AVX-only Ivy Bridge at production-usable speed
(55.9 ms/frame at 8 threads). The AVX2 wall the fleet hit
with PaddleOCR is a property of that stack's build, not of
the silicon or of modern runtimes generally — on old CPUs,
"does it run" is a per-runtime question and has to be asked
per runtime. Filed as a probe, not a throughput
certification: one model, one game, a loaded box.
